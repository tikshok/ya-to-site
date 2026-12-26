"""Точка входа: FastAPI (сайт + админка + webhook Telegram-бота)."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import admin as admin_module
from . import astro, config, llm, scoring
from .db import SessionLocal, init_db
from .settings_service import get_settings

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("yato")

app = FastAPI(title="Я-ТО — Натальная карта")
STATIC_DIR = config.BASE_DIR / "static"
if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

app.include_router(admin_module.router)


class BirthRequest(BaseModel):
    name: str = "Гость"
    city: str
    date: str
    time: str = ""
    interpret: bool = True
    mode: str = "express"      # express | full
    theme: str = "classic"     # classic | dark
    style: str = "modern"      # modern | classic
    grid: bool = False         # отдать отдельную сетку аспектов


def _birth_parts(date: str, time: str):
    try:
        year, month, day = (int(x) for x in date.split("-"))
        time_known = bool(time and time.strip())
        if time_known:
            hour, minute = (int(x) for x in time.strip().split(":")[:2])
        else:
            hour, minute = 12, 0
    except Exception:
        raise HTTPException(status_code=400, detail="Неверный формат даты или времени")
    return year, month, day, hour, minute, time_known


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/")
def index():
    f = STATIC_DIR / "index.html"
    if f.is_file():
        return FileResponse(f)
    return JSONResponse(status_code=500, content={"detail": f"Файл не найден: {f}"})


@app.post("/api/natal")
def natal(data: BirthRequest):
    """Публичный расчёт карты для сайта. Возвращает: SVG, карту (сжато), урезанный текст + CTA в бот."""
    year, month, day, hour, minute, time_known = _birth_parts(data.date, data.time)
    s = get_settings()
    try:
        res = astro.natal_chart(data.name or "Гость", data.date,
                                f"{hour:02d}:{minute:02d}" if time_known else None, data.city)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"{e}")

    chart = res["chart"]
    pyth = scoring.pythagoras(data.date)
    score = scoring.compute_index(chart, pyth, s["scoring"])

    svg = ""
    grid_svg = ""
    try:
        svg = astro.render_svg(res["chart_data"], theme=data.theme, style=data.style)
        if data.grid:
            grid_svg = astro.render_svg(res["chart_data"], theme=data.theme,
                                        style=data.style, grid_only=True)
    except Exception as e:  # noqa: BLE001
        log.exception("svg failed: %s", e)

    interpretation = "ИИ-интерпретация отключена."
    if data.interpret:
        use_full = data.mode == "full"
        prompt_key = "site_full" if use_full else "site_express"
        payload = llm.compact_natal(chart, score, with_score=False)
        db = SessionLocal()
        try:
            gen = llm.generate(prompt_key, payload, db=db, kind="natal_site",
                               model_key="model" if use_full else "model_express",
                               max_tokens_key="max_tokens_site_full" if use_full else "max_tokens_site_express",
                               settings=s)
            interpretation = gen["text"]
        finally:
            db.close()

    cta = {
        "url": f"https://t.me/{config.TG_BOT_USERNAME}?start=join",
        "bot": config.TG_BOT_USERNAME,
        "text": "Полный разбор и доступ в закрытый чат — в боте",
    }

    # карта в форме, которую рисует index.html
    site_chart = {
        "planets": [
            {"key": k, "name": astro.PLANET_RU.get(k, k), "sign": v["sign"],
             "sign_ru": astro.SIGN_RU.get(v["sign"], ""), "degree": v["degree"],
             "house": v.get("house"), "retrograde": v.get("retrograde", False)}
            for k, v in chart["planets"].items()
            if k not in ("chiron", "mean_node", "true_node", "lilith")
        ],
        "houses": [{"number": h["number"], "sign": h["sign"], "sign_ru": astro.SIGN_RU.get(h["sign"], ""),
                    "degree": h["degree"]} for h in chart.get("houses", [])],
        "aspects": [a for a in chart.get("aspects", [])
                    if a["aspect"] in ("conjunction", "opposition", "square", "trine", "sextile", "quincunx")],
        "asc": chart.get("asc"), "mc": chart.get("mc"),
        "time_known": chart.get("time_known", True),
    }
    return {
        "svg": svg,
        "grid_svg": grid_svg,
        "chart": site_chart,
        "interpretation": interpretation,
        "cta": cta,
        "location": {"lat": round(res["location"]["lat"], 4),
                     "lng": round(res["location"]["lng"], 4),
                     "tz": res["location"]["tz"]},
        "theme": data.theme, "style": data.style, "mode": data.mode,
    }


# --------------------------------------------------------------------------- Telegram webhook

@app.post("/tg/webhook")
async def tg_webhook(request: Request):
    if not config.TG_BOT_TOKEN:
        return {"ok": False, "detail": "TG_BOT_TOKEN не задан"}
    secret = request.headers.get("x-telegram-bot-api-secret-token")
    if config.TG_WEBHOOK_SECRET and secret and secret != config.TG_WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="Bad secret")
    data = await request.json()
    from . import tg as tg_module

    try:
        from aiogram.types import Update
        bot = tg_module._bot()
        update = Update.model_validate(data, context={"bot": bot})
        await tg_module.dispatcher.feed_update(bot, update)
    except Exception:  # noqa: BLE001
        log.exception("webhook error")
    return {"ok": True}


# --------------------------------------------------------------------------- фоновые задачи

async def _send_sensors_digest() -> bool:
    from . import tg as tg_module
    s = get_settings()
    chat = s.get("chat", {})
    chat_id = chat.get("chat_id") or config.TG_CHAT_ID
    weather = astro.sky_weather()
    lines = ["🌤 Транзитная погода (медленные планеты):"]
    for w in weather:
        r = " ℞" if w["retrograde"] else ""
        lines.append(f"• {w['planet_ru']} — {w['sign_ru']} {w['degree']}°{r}")
    lines.append("\nНажми кнопку — покажу, что это задевает именно в твоей карте.")
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Проверить на моей карте",
                             url=f"https://t.me/{config.TG_BOT_USERNAME}?start=transit")
    ]])
    try:
        await tg_module._bot().send_message(
            chat_id, "\n".join(lines), reply_markup=kb,
            message_thread_id=chat.get("topic_sensors") or None,
        )
        return True
    except Exception:  # noqa: BLE001
        log.exception("digest failed")
        return False


_last_digest_day: str | None = None


async def _scheduler_loop():
    global _last_digest_day
    while True:
        try:
            s = get_settings()
            chat = s.get("chat", {})
            if chat.get("send_transit_digest"):
                now = datetime.now(timezone.utc) + timedelta(hours=3)
                today = now.strftime("%Y-%m-%d")
                if now.hour == int(chat.get("digest_hour", 10)) and _last_digest_day != today:
                    if await _send_sensors_digest():
                        _last_digest_day = today
        except Exception:  # noqa: BLE001
            log.exception("scheduler")
        await asyncio.sleep(300)


@app.on_event("startup")
async def on_startup():
    init_db()
    if config.TG_BOT_TOKEN:
        try:
            from . import tg as tg_module
            bot = tg_module._bot()
            types = tg_module.dispatcher.resolve_used_update_types()
            await bot.set_webhook(
                url=f"{config.PUBLIC_BASE_URL}/tg/webhook",
                secret_token=config.TG_WEBHOOK_SECRET,
                allowed_updates=sorted(set(types) | {"message", "callback_query", "chat_join_request", "pre_checkout_query"}),
                drop_pending_updates=False,
            )
            log.info("webhook set, updates=%s", types)
            asyncio.create_task(_scheduler_loop())
        except Exception:  # noqa: BLE001
            log.exception("webhook setup failed")
