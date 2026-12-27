"""Telegram-бот VOS (aiogram v3, webhook). Онбординг -> raw-скан -> доступ в чат."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus, ChatType, ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery, ChatJoinRequest, LabeledPrice, Message,
)

from . import astro, config, humandesign, llm, scoring
from .db import (
    ActivityEvent, DailyStat, Payment, SessionLocal, User, bump_daily, utcnow,
)

log = logging.getLogger("yato.tg")

router = Router(name="main")
chat_router = Router(name="chat")


class Onboard(StatesGroup):
    name = State()
    date = State()
    time = State()
    city = State()
    request = State()


# --------------------------------------------------------------------------- утилиты БД

def _get_user(db, tg_id: int, tg_user=None) -> User:
    u = db.query(User).filter(User.tg_id == tg_id).first()
    if u is None:
        u = User(tg_id=tg_id)
        db.add(u)
    if tg_user is not None:
        u.username = tg_user.username
        u.first_name = tg_user.first_name
    return u


def _settings():
    from .settings_service import get_settings
    return get_settings()


def _is_admin(tg_id: int) -> bool:
    return tg_id in config.TG_ADMIN_IDS


def _reset_onboard(state: FSMContext):
    return state.set_state(Onboard.name)


# --------------------------------------------------------------------------- обработчики

def build_dispatcher() -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    dp.include_router(chat_router)
    return dp


@router.message(CommandStart(), F.chat.type == "private")
async def cmd_start(message: Message, state: FSMContext):
    payload = (message.text or "").split(maxsplit=1)
    arg = payload[1].strip() if len(payload) > 1 else ""
    s = _settings()
    texts = s.get("texts", {})

    db = SessionLocal()
    try:
        u = _get_user(db, message.from_user.id, message.from_user)
        db.commit()
        bump_daily(db, s["chat"].get("chat_id", config.TG_CHAT_ID), "bot_starts")
        has_profile = bool(u.birth_date)

        if arg.startswith("transit") and has_profile:
            await _send_transit_report(message.chat.id, u, message.from_user.id, premium=u.premium)
            return
    finally:
        db.close()

    if has_profile:
        await message.answer(
            "Твоя карта уже в системе. Доступ в чат — кнопкой ниже.",
            reply_markup=_main_kb(s),
        )
        await _maybe_send_invite(message.chat.id, message.from_user.id, s)
        return

    await state.clear()
    await message.answer(texts.get("start", "Привет!"))
    await message.answer(texts.get("ask_name", "Как тебя зовут?"))
    await state.set_state(Onboard.name)


@router.message(Onboard.name, F.chat.type == "private")
async def on_name(message: Message, state: FSMContext):
    s = _settings()
    await state.update_data(birth_name=(message.text or "").strip()[:64])
    await message.answer(s["texts"].get("ask_date", "Дата рождения ДД.ММ.ГГГГ"))
    await state.set_state(Onboard.date)


@router.message(Onboard.date, F.chat.type == "private")
async def on_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    try:
        d, m, y = [int(x) for x in raw.replace("/", ".").replace("-", ".").split(".")]
        dt = datetime(y, m, d)
        if not (1900 <= y <= datetime.now().year):
            raise ValueError
    except Exception:
        await message.answer("Не понял дату. Формат: ДД.ММ.ГГГГ, например 15.07.1990")
        return
    await state.update_data(birth_date=dt.strftime("%Y-%m-%d"))
    await message.answer(_settings()["texts"].get("ask_time", "Время рождения ЧЧ:ММ"))
    await state.set_state(Onboard.time)


@router.message(Onboard.time, F.chat.type == "private")
async def on_time(message: Message, state: FSMContext):
    raw = (message.text or "").strip().lower()
    s = _settings()
    if raw in ("не знаю", "незнаю", "нет", "-", "skip", "пропустить", "0"):
        await state.update_data(birth_time=None, time_known=False)
    else:
        try:
            hh, mm = [int(x) for x in raw.replace(".", ":").split(":")[:2]]
            if not (0 <= hh < 24 and 0 <= mm < 60):
                raise ValueError
            await state.update_data(birth_time=f"{hh:02d}:{mm:02d}", time_known=True)
        except Exception:
            await message.answer("Не понял время. Формат ЧЧ:ММ или «не знаю».")
            return
    await message.answer(s["texts"].get("ask_city", "Город рождения"))
    await state.set_state(Onboard.city)


@router.message(Onboard.city, F.chat.type == "private")
async def on_city(message: Message, state: FSMContext):
    city = (message.text or "").strip()[:80]
    if len(city) < 2:
        await message.answer("Напиши город полностью, например: Москва")
        return
    await state.update_data(birth_city=city)
    await message.answer(_settings()["texts"].get("ask_request", "Коротко: с каким запросом пришёл?"))
    await state.set_state(Onboard.request)


@router.message(Onboard.request, F.chat.type == "private")
async def on_request(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    if text.lower() in ("пропустить", "skip", "-", "нет"):
        text = ""
    await state.update_data(request_text=text[:500])
    await state.set_state(None)
    data = await state.get_data()
    s = _settings()
    await message.answer(s["texts"].get("computing", "Считаю карту…"))

    user_id = message.from_user.id
    res = await asyncio.to_thread(_process_scan, user_id, message.from_user, data, s)
    if res.get("error"):
        await message.answer("Не получилось рассчитать карту: " + res["error"][:200] +
                             "\nПроверь город и дату, попробуй ещё раз /start")
        return

    await _send_scan_report(message.chat.id, res, s)
    await _after_scan_access(message.chat.id, user_id, s)


@router.callback_query(F.data == "join_chat")
async def cb_join_chat(call: CallbackQuery):
    s = _settings()
    await call.answer("Проверяю доступ…")
    await _maybe_send_invite(call.message.chat.id, call.from_user.id, s, force=True)


@router.callback_query(F.data == "transit_now")
async def cb_transit(call: CallbackQuery):
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.tg_id == call.from_user.id).first()
        if not u or not u.birth_date:
            await call.answer("Сначала заполни карту: /start", show_alert=True)
            return
        await call.message.edit_reply_markup(reply_markup=None)
        await _send_transit_report(call.message.chat.id, u, call.from_user.id, premium=u.premium)
    finally:
        db.close()


@router.callback_query(F.data == "buy_premium")
async def cb_buy(call: CallbackQuery, bot: Bot):
    s = _settings()
    price = int(s["pricing"].get("stars_subscription", 0))
    if price <= 0:
        await call.answer("Подписка пока недоступна.", show_alert=True)
        return
    await bot.send_invoice(
        chat_id=call.message.chat.id,
        title="VOS Премиум",
        description=s["pricing"].get("premium_features", "Премиум-доступ"),
        payload="premium_30d",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label="VOS Премиум (30 дней)", amount=price)],
    )
    await call.answer()


@router.message(F.successful_payment)
async def on_paid(message: Message):
    s = _settings()
    db = SessionLocal()
    try:
        u = _get_user(db, message.from_user.id, message.from_user)
        days = int(s["pricing"].get("subscription_days", 30))
        base = max(u.premium_until or utcnow(), utcnow())
        u.premium = True
        u.premium_until = base + timedelta(days=days)
        u.premium_source = "stars"
        db.add(Payment(user_id=u.id, kind="subscription", provider="stars",
                       amount=message.successful_payment.total_amount, currency="XTR",
                       payload="premium_30d",
                       charge_id=message.successful_payment.telegram_payment_charge_id))
        db.add(ActivityEvent(user_id=u.id, tg_id=u.tg_id, kind="payment"))
        db.commit()
    finally:
        db.close()
    await message.answer("Премиум активирован. Нажми «Транзиты сейчас», чтобы увидеть полный разбор.")
    await _notify_admins(f"💳 Оплата Stars: {message.from_user.id} (@{message.from_user.username})")


# --------------------------------------------------------------------------- заявки в чат

@router.chat_join_request()
async def on_join_request(req: ChatJoinRequest, bot: Bot):
    s = _settings()
    db = SessionLocal()
    try:
        u = _get_user(db, req.from_user.id, req.from_user)
        u.join_requested_at = utcnow()
        if s["access"].get("mode") == "paused":
            db.commit()
            await bot.send_message(req.from_user.id, s["access"].get("paused_text", "Набор приостановлен"))
            return
        has_profile = bool(u.birth_date)
        if s["access"].get("require_scan", True) and not has_profile:
            has_profile = False
        db.commit()
        if has_profile and s["access"].get("auto_approve", True):
            try:
                await bot.approve_chat_join_request(req.chat.id, req.from_user.id)
                u.status = "member"
                u.joined_at = utcnow()
                db.commit()
                if s["tags"].get("apply_on_join"):
                    await asyncio.to_thread(apply_tag_sync, req.from_user.id, u, s)
                await bot.send_message(req.from_user.id, s["access"].get("welcome_text", "Добро пожаловать!"))
                await _notify_admins(f"✅ Авто-одобрен: {req.from_user.id} (@{req.from_user.username})")
            except Exception as e:  # noqa: BLE001
                await _notify_admins(f"⚠️ Не смог одобрить {req.from_user.id}: {e}")
        elif has_profile:
            u.status = "waitlist"
            db.commit()
            await bot.send_message(req.from_user.id, "Заявка получена. Ждём подтверждения администратора.")
            await _notify_admins(f"🕐 Заявка на ручное одобрение: {req.from_user.id} (@{req.from_user.username})")
        else:
            u.status = "pending_request"
            db.commit()
            await bot.send_message(
                req.from_user.id,
                "Заявка принята. Чтобы тебя пустили, заполни данные рождения в боте.",
                reply_markup=_start_kb(s),
            )
    finally:
        db.close()


# --------------------------------------------------------------------------- активность в чате

@router.message(Command("topicid"))
async def cmd_topicid(message: Message):
    """В группе: /topicid внутри темы -> ответит ID темы (для настройки [SENSORS])."""
    if message.chat.type == ChatType.PRIVATE:
        await message.answer("Эту команду отправь внутри нужной темы в группе.")
        return
    await message.answer(
        f"chat_id: {message.chat.id}\nthread_id (ID темы): {message.message_thread_id or 0}\n"
        f"Впиши thread_id в админке: Настройки → Чат и топики → topic_sensors"
    )


@router.pre_checkout_query()
async def on_pre_checkout(query):
    await query.answer(ok=True)


@chat_router.message(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
async def on_group_message(message: Message):
    if not message.from_user or message.from_user.is_bot:
        return
    db = SessionLocal()
    try:
        u = _get_user(db, message.from_user.id, message.from_user)
        u.last_seen = utcnow()
        u.msg_count = (u.msg_count or 0) + 1
        db.add(ActivityEvent(user_id=u.id, tg_id=u.tg_id, chat_id=message.chat.id, kind="message"))
        db.commit()
        bump_daily(db, message.chat.id, "messages")
    finally:
        db.close()


@chat_router.message(F.new_chat_members)
async def on_new_members(message: Message):
    s = _settings()
    db = SessionLocal()
    try:
        for m in message.new_chat_members or []:
            if m.is_bot:
                continue
            u = _get_user(db, m.id, m)
            u.status = "member"
            u.joined_at = u.joined_at or utcnow()
            db.add(ActivityEvent(user_id=u.id, tg_id=m.id, chat_id=message.chat.id, kind="join"))
            bump_daily(db, message.chat.id, "new_members")
            if s["tags"].get("apply_on_join") and u.birth_date:
                await asyncio.to_thread(apply_tag_sync, m.id, u, s)
        db.commit()
    finally:
        db.close()


# --------------------------------------------------------------------------- сканирование

def _process_scan(tg_id: int, tg_user, data: dict, s: dict) -> dict:
    """Считает карту, индекс, транзиты, вызывает LLM. Синхронно (вызывается в потоке)."""
    db = SessionLocal()
    try:
        u = _get_user(db, tg_id, tg_user)
        u.birth_name = data.get("birth_name") or u.birth_name
        u.birth_date = data.get("birth_date")
        u.birth_time = data.get("birth_time")
        u.time_known = bool(data.get("time_known", True))
        u.birth_city = data.get("birth_city")
        u.request_text = data.get("request_text") or None
        db.commit()
        try:
            res = astro.natal_chart(u.birth_name or u.first_name or "Гость", u.birth_date,
                                    u.birth_time if u.time_known else None, u.birth_city)
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}
        chart = res["chart"]
        lat, lng, tz = res["location"]["lat"], res["location"]["lng"], res["location"]["tz"]
        u.lat, u.lng, u.tz_str = lat, lng, tz

        pyth = scoring.pythagoras(u.birth_date)
        score = scoring.compute_index(chart, pyth, s["scoring"])
        transits = astro.active_transits(chart, datetime.now(timezone.utc), s)

        u.chart_json = json.dumps(chart, ensure_ascii=False)
        u.score_json = json.dumps(score, ensure_ascii=False)
        extra = humandesign.build_extra(u.birth_date, _birth_utc(u))
        extra["transits_now"] = {
            "when": transits["when"], "hard_count": transits["hard_count"],
            "items": transits["items"][:20]}
        u.set_extra(extra)
        u.score_a, u.score_b = score["a"], score["b"]
        u.ones_count = pyth["ones"]
        u.zone = score["zone"]
        u.status = "scan_done"
        db.commit()

        payload = llm.compact_natal(chart, score, {"pythagoras": pyth}, with_score=True)
        prompt_key = "bot_scan_premium" if u.premium else "bot_scan_short"
        gen = llm.generate(prompt_key, payload, db=db, kind="natal_bot",
                           user_id=u.id, model_key="model_bot", max_tokens_key="max_tokens_bot", settings=s)
        bump_daily(db, s["chat"].get("chat_id", config.TG_CHAT_ID), "scans")
        return {"user_id": u.id, "score": score, "text": gen["text"], "chart": chart,
                "pyth": pyth, "transits": transits}
    except Exception as e:  # noqa: BLE001
        log.exception("scan failed")
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()


async def _send_scan_report(chat_id: int, res: dict, s: dict):
    texts = s.get("texts", {})
    sc = res["score"]
    chart = res["chart"]
    sun = chart["planets"]["sun"]; moon = chart["planets"]["moon"]
    asc = chart.get("asc") or {}
    header = (
        f"{texts.get('scan_header', 'Твой raw-скан')}\n\n"
        f"Солнце {astro.SIGN_RU.get(sun['sign'], sun['sign'])} · Луна {astro.SIGN_RU.get(moon['sign'], moon['sign'])}"
        + (f" · ASC {astro.SIGN_RU.get(asc.get('sign'), '')}" if asc.get("sign") else "") + "\n"
        f"{sc.get('line', '')}\n\n"
    )
    body = (res.get("text") or "").strip()
    text = header + body + "\n\n" + texts.get("disclaimer", "")
    kb = _main_kb(s)
    await _bot().send_message(chat_id, text[:4000], reply_markup=kb)


async def _send_transit_report(chat_id: int, u: User, tg_id: int, premium: bool):
    s = _settings()
    chart = u.chart()
    when = datetime.now(timezone.utc)
    tr = await asyncio.to_thread(astro.active_transits, chart, when, s)
    items = tr["items"]
    if not items:
        await _bot().send_message(chat_id, "Сейчас активных медленных транзитов к твоей карте нет.")
        return

    lines = ["Транзиты сейчас (орб %s°):" % tr["orb"]]
    for t in items[:10]:
        house = f", дом {t['target_house']}" if t.get("target_house") and t["target"] not in ("asc", "mc") else ""
        lines.append(
            f"• {t['planet_ru']} {t['aspect_ru']} {t['target_ru']}{house} "
            f"({t['orb']}°) — с {(t['start'] or '')[:10]} по {(t['end'] or '')[:10]}"
        )
    if not premium:
        lines.append("\nПолный разбор (все транзиты, дома, сферы, рекомендации) — в Премиуме.")
    await _bot().send_message(chat_id, "\n".join(lines)[:4000])

    payload = llm.compact_transits(tr, limit=12 if premium else 6)
    payload["premium"] = premium
    gen = await asyncio.to_thread(
        llm.generate, "transit_premium" if premium else "transit_short", payload,
        None, "transit", u.id, "model_bot", "max_tokens_bot", s,
    )
    await _bot().send_message(chat_id, (gen.get("text") or "")[:4000])


async def _after_scan_access(chat_id: int, tg_id: int, s: dict):
    access = s.get("access", {})
    text = ""
    if access.get("mode") == "paused":
        text = access.get("paused_text", "Набор приостановлен")
    elif access.get("mode") == "invite":
        link = await _create_invite(s)
        if link:
            text = f"Твой доступ в чат: {link}"
    else:
        text = "Нажми «Войти в чат» — заявка уйдёт, доступ откроется после проверки."
    await _bot().send_message(chat_id, text, reply_markup=_main_kb(s))


async def _maybe_send_invite(chat_id: int, tg_id: int, s: dict, force: bool = False):
    access = s.get("access", {})
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.tg_id == tg_id).first()
        if not u or (access.get("require_scan", True) and not u.birth_date):
            await _bot().send_message(chat_id, "Сначала заполни карту: /start")
            return
        if access.get("mode") == "paused":
            await _bot().send_message(chat_id, access.get("paused_text", "Набор приостановлен"))
            return
        link = await _create_invite(s)
        if link:
            await _bot().send_message(chat_id, f"Доступ в чат: {link}")
            await _notify_admins(f"🔗 Инвайт выдан: {tg_id} (@{u.username})")
    finally:
        db.close()


async def _create_invite(s: dict) -> str | None:
    access = s.get("access", {})
    fixed = (access.get("invite_link") or "").strip()
    if fixed:
        return fixed
    chat_id = s["chat"].get("chat_id", config.TG_CHAT_ID)
    ttl = int(access.get("invite_link_ttl_hours", 48))
    limit = int(access.get("invite_member_limit", 1))
    try:
        kwargs = {"chat_id": chat_id, "name": f"vos_{datetime.now().strftime('%m%d_%H%M')}"}
        if ttl > 0:
            kwargs["expire_date"] = datetime.now(timezone.utc) + timedelta(hours=ttl)
        if limit > 0:
            kwargs["member_limit"] = limit
        inv = await _bot().create_chat_invite_link(**kwargs)
        return inv.invite_link
    except Exception as e:  # noqa: BLE001
        await _notify_admins(f"⚠️ Не создал инвайт: {e}")
        return None


def _birth_utc(u) -> datetime | None:
    """Локальное время рождения -> UTC (для Дизайна человека)."""
    if not u.birth_date:
        return None
    try:
        from zoneinfo import ZoneInfo

        y, m, d = (int(x) for x in u.birth_date.split("-"))
        if u.time_known and u.birth_time:
            hh, mm = (int(x) for x in u.birth_time.split(":")[:2])
        else:
            hh, mm = 12, 0
        tz = ZoneInfo(u.tz_str or "UTC")
        return datetime(y, m, d, hh, mm, tzinfo=tz).astimezone(timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def _tag_for(u: User, s: dict) -> str | None:
    tags = s.get("tags", {})
    if tags.get("tag_by_ratio"):
        r = (u.score() or {}).get("ratio", {}).get("tag")
        if r:
            return r[:16]
    return (tags.get("mapping") or {}).get(u.zone or "", None)


def _tg_api_sync(method: str, payload: dict) -> dict:
    if not config.TG_BOT_TOKEN:
        return {"ok": False}
    import httpx
    try:
        return httpx.post(f"https://api.telegram.org/bot{config.TG_BOT_TOKEN}/{method}",
                          json=payload, timeout=10).json()
    except Exception:  # noqa: BLE001
        return {"ok": False}


def apply_tag_sync(tg_id: int, u: User, s: dict) -> None:
    """Ставит тег участнику в чате (setChatMemberTag), если включено."""
    tags = s.get("tags", {})
    if not tags.get("enabled"):
        return
    tag = _tag_for(u, s)
    if not tag:
        return
    chat_id = s.get("chat", {}).get("chat_id", config.TG_CHAT_ID)
    _tg_api_sync("setChatMemberTag", {"chat_id": chat_id, "user_id": tg_id, "tag": tag[:16]})


# --------------------------------------------------------------------------- клавиатуры/утилиты

def _main_kb(s: dict):
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    rows = []
    rows.append([InlineKeyboardButton(text=s["texts"].get("invite_button", "Войти в чат →"), callback_data="join_chat")])
    rows.append([InlineKeyboardButton(text="Транзиты сейчас", callback_data="transit_now")])
    if int(s["pricing"].get("stars_subscription", 0)) > 0:
        rows.append([InlineKeyboardButton(text="⭐ Премиум", callback_data="buy_premium")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _start_kb(s: dict):
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Заполнить данные", url=f"https://t.me/{config.TG_BOT_USERNAME}?start=join")
    ]])


def _chat_id() -> int:
    return _settings()["chat"].get("chat_id", config.TG_CHAT_ID)


def _admin_ids(s: dict | None = None) -> list[int]:
    s = s or _settings()
    ids = list(config.TG_ADMIN_IDS)
    for x in (s.get("admin", {}).get("tg_admin_ids") or []):
        try:
            xi = int(x)
            if xi not in ids:
                ids.append(xi)
        except (TypeError, ValueError):
            continue
    return ids


async def _notify_admins(text: str):
    for admin_id in _admin_ids():
        try:
            await _bot().send_message(admin_id, text[:4000])
        except Exception:
            continue


# --------------------------------------------------------------------------- синглтон бота

_bot_instance: Bot | None = None


def _bot() -> Bot:
    global _bot_instance
    if _bot_instance is None:
        _bot_instance = Bot(config.TG_BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    return _bot_instance


dispatcher = build_dispatcher()
