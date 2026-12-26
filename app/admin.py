"""Админка: авторизация по паролю + API для управления участниками, настройками, статистикой."""
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Cookie, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from . import astro, config, humandesign, llm, scoring
from .db import (
    ActivityEvent, DailyStat, Payment, Scan, SessionLocal, Setting, User, utcnow,
)
from .settings_defaults import DEFAULTS
from .settings_service import get_settings, invalidate, set_section

router = APIRouter(prefix="/admin", tags=["admin"])
ADMIN_HTML = config.BASE_DIR / "static" / "admin.html"


# --------------------------------------------------------------------------- авторизация

def _token() -> str:
    return hmac.new(config.ADMIN_PASSWORD.encode(), b"yato-admin-v1", hashlib.sha256).hexdigest()


def _check(auth: str | None):
    if not auth or not config.ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Нужен вход")
    if not hmac.compare_digest(auth, _token()):
        raise HTTPException(status_code=401, detail="Сессия устарела")


class LoginIn(BaseModel):
    password: str


@router.get("")
def admin_page():
    if not ADMIN_HTML.is_file():
        return JSONResponse(status_code=500, content={"detail": "admin.html не найден"})
    return FileResponse(ADMIN_HTML)


@router.post("/api/login")
def login(data: LoginIn, response: Response):
    if not config.ADMIN_PASSWORD or not hmac.compare_digest(data.password, config.ADMIN_PASSWORD):
        raise HTTPException(status_code=403, detail="Неверный пароль")
    response.set_cookie(config.ADMIN_COOKIE_NAME, _token(), max_age=config.ADMIN_COOKIE_MAX_AGE,
                        httponly=True, samesite="lax", secure=False)
    return {"ok": True}


@router.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(config.ADMIN_COOKIE_NAME)
    return {"ok": True}


@router.get("/api/me")
def me(yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    return {"ok": True}


# --------------------------------------------------------------------------- обзор

@router.get("/api/overview")
def overview(yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    db = SessionLocal()
    try:
        total = db.query(User).count()
        with_scan = db.query(User).filter(User.birth_date.isnot(None)).count()
        members = db.query(User).filter(User.status == "member").count()
        premium = db.query(User).filter(User.premium.is_(True)).count()
        waitlist = db.query(User).filter(User.status.in_(["waitlist", "pending_request"])).count()
        today = utcnow().strftime("%Y-%m-%d")
        act_today = db.query(ActivityEvent).filter(ActivityEvent.created_at >= today).count()
        scans_today = db.query(Scan).filter(Scan.created_at >= today).count()
        zones = {}
        for u in db.query(User).filter(User.birth_date.isnot(None)):
            zones[u.zone] = zones.get(u.zone, 0) + 1
        usage = db.query(Scan.prompt_tokens, Scan.completion_tokens, Scan.cost_rub).all()
        tokens = sum((x[0] or 0) + (x[1] or 0) for x in usage)
        cost = round(sum(x[2] or 0 for x in usage), 2)
        paid = db.query(Payment).filter(Payment.status == "paid").all()
        revenue_stars = sum(p.amount for p in paid if p.currency == "XTR")
        return {
            "total": total, "with_scan": with_scan, "members": members, "premium": premium,
            "waitlist": waitlist, "activity_today": act_today, "scans_today": scans_today,
            "zones": zones, "tokens_total": tokens, "cost_total_rub": cost,
            "revenue_stars": revenue_stars,
            "pending": db.query(User).filter(User.status == "pending_request").count(),
        }
    finally:
        db.close()


# --------------------------------------------------------------------------- участники

def _user_brief(u: User) -> dict:
    return {
        "id": u.id, "tg_id": u.tg_id, "username": u.username, "first_name": u.first_name,
        "birth_name": u.birth_name, "birth_date": u.birth_date, "birth_time": u.birth_time,
        "time_known": u.time_known, "birth_city": u.birth_city,
        "score_a": u.score_a, "score_b": u.score_b, "ones": u.ones_count, "zone": u.zone,
        "status": u.status, "premium": u.premium,
        "premium_until": u.premium_until.isoformat() if u.premium_until else None,
        "tag": u.tag, "msg_count": u.msg_count,
        "last_seen": u.last_seen.isoformat() if u.last_seen else None,
        "joined_at": u.joined_at.isoformat() if u.joined_at else None,
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "request_text": u.request_text,
    }


@router.get("/api/users")
def users(q: str = "", zone: str = "", status: str = "", premium: str = "",
          limit: int = 200, offset: int = 0,
          yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    db = SessionLocal()
    try:
        qy = db.query(User)
        if q:
            like = f"%{q.strip()}%"
            qy = qy.filter((User.username.ilike(like)) | (User.first_name.ilike(like)) |
                           (User.birth_name.ilike(like)) | (User.birth_city.ilike(like)) |
                           (User.tg_id == q.strip().lstrip("-").lstrip("0") if q.strip().lstrip("-").isdigit() else False))
        if zone:
            qy = qy.filter(User.zone == zone)
        if status:
            qy = qy.filter(User.status == status)
        if premium in ("1", "0"):
            qy = qy.filter(User.premium.is_(premium == "1"))
        total = qy.count()
        rows = qy.order_by(User.created_at.desc()).offset(offset).limit(limit).all()
        return {"total": total, "items": [_user_brief(u) for u in rows]}
    finally:
        db.close()


@router.get("/api/user/{uid}")
def user_detail(uid: int, yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    db = SessionLocal()
    try:
        u = db.get(User, uid)
        if not u:
            raise HTTPException(404, "Не найден")
        scans = db.query(Scan).filter(Scan.user_id == uid).order_by(Scan.created_at.desc()).limit(30).all()
        return {
            "user": _user_brief(u),
            "chart": u.chart(),
            "score": u.score(),
            "extra": u.extra(),
            "notes": u.notes,
            "scans": [{"id": s.id, "kind": s.kind, "prompt_key": s.prompt_key, "model": s.model,
                       "tokens": (s.prompt_tokens or 0) + (s.completion_tokens or 0),
                       "cost_rub": s.cost_rub, "created_at": s.created_at.isoformat(),
                       "text": s.result_text} for s in scans],
            "payments": [{"id": p.id, "kind": p.kind, "provider": p.provider, "amount": p.amount,
                          "currency": p.currency, "created_at": p.created_at.isoformat()}
                         for p in db.query(Payment).filter(Payment.user_id == uid).all()],
        }
    finally:
        db.close()


def _tg_call(method: str, payload: dict) -> dict:
    """Прямой вызов Bot API (синхронно, для админских действий)."""
    if not config.TG_BOT_TOKEN:
        return {"ok": False, "description": "TG_BOT_TOKEN не задан"}
    import httpx
    try:
        r = httpx.post(f"https://api.telegram.org/bot{config.TG_BOT_TOKEN}/{method}",
                       json=payload, timeout=15)
        return r.json()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "description": str(e)}


class UserPatch(BaseModel):
    premium: bool | None = None
    premium_days: int | None = None
    tag: str | None = None
    notes: str | None = None
    status: str | None = None
    zone_override: str | None = None
    extra: dict | None = None


@router.post("/api/user/{uid}")
def user_patch(uid: int, data: UserPatch,
               yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    db = SessionLocal()
    try:
        u = db.get(User, uid)
        if not u:
            raise HTTPException(404, "Не найден")
        if data.premium is not None:
            u.premium = data.premium
            u.premium_source = "manual"
            if not data.premium:
                u.premium_until = None
        if data.premium_days:
            base = max(u.premium_until or utcnow(), utcnow())
            u.premium_until = base + timedelta(days=int(data.premium_days))
            u.premium = True
            u.premium_source = "manual"
        if data.tag is not None:
            u.tag = data.tag
            if s_tags := get_settings().get("tags", {}):
                if s_tags.get("enabled") and data.tag:
                    chat_id = get_settings()["chat"].get("chat_id", config.TG_CHAT_ID)
                    _tg_call("setChatMemberTag", {"chat_id": chat_id, "user_id": u.tg_id, "tag": data.tag})
        if data.notes is not None:
            u.notes = data.notes
        if data.status is not None:
            u.status = data.status
        if data.zone_override is not None:
            u.zone = data.zone_override
        if data.extra is not None:
            ex = u.extra()
            ex.update(data.extra)
            u.set_extra(ex)
        db.commit()
        return {"ok": True, "user": _user_brief(u)}
    finally:
        db.close()


@router.post("/api/user/{uid}/rescan")
def user_rescan(uid: int, yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    db = SessionLocal()
    try:
        u = db.get(User, uid)
        if not u or not u.birth_date:
            raise HTTPException(404, "Нет данных рождения")
        chart = u.chart()
        if not chart:
            res = astro.natal_chart(u.birth_name or "Гость", u.birth_date,
                                    u.birth_time if u.time_known else None, u.birth_city)
            chart = res["chart"]
            u.chart_json = json.dumps(chart, ensure_ascii=False)
        s = get_settings()
        pyth = scoring.pythagoras(u.birth_date)
        sc = scoring.compute_index(chart, pyth, s["scoring"])
        u.score_json = json.dumps(sc, ensure_ascii=False)
        u.score_a, u.score_b, u.ones_count, u.zone = sc["a"], sc["b"], pyth["ones"], sc["zone"]
        # пересобрать extra (Дизайн человека + Матрица судьбы), сохранив заметки/транзиты
        ex = u.extra()
        birth_utc = None
        try:
            from zoneinfo import ZoneInfo
            y, m, d = (int(x) for x in u.birth_date.split("-"))
            hh, mm = ((int(x) for x in u.birth_time.split(":")[:2]) if (u.time_known and u.birth_time) else (12, 0))
            birth_utc = datetime(y, m, d, hh, mm, tzinfo=ZoneInfo(u.tz_str or "UTC")).astimezone(timezone.utc)
        except Exception:  # noqa: BLE001
            pass
        fresh = humandesign.build_extra(u.birth_date, birth_utc)
        fresh["transits_now"] = ex.get("transits_now")
        ex.update(fresh)
        u.set_extra(ex)
        db.commit()
        return {"ok": True, "score": sc, "human_design": ex.get("human_design", {}).get("type"),
                "matrix_center": (ex.get("matrix_of_fate") or {}).get("summary", {}).get("center")}
    finally:
        db.close()


# --------------------------------------------------------------------------- настройки

@router.get("/api/settings")
def settings_get(yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    return {"settings": get_settings(), "defaults": DEFAULTS}


class SectionIn(BaseModel):
    data: dict


@router.put("/api/settings/{section}")
def settings_put(section: str, body: SectionIn,
                 yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    if section not in DEFAULTS:
        raise HTTPException(400, f"Неизвестная секция: {section}")
    db = SessionLocal()
    try:
        set_section(section, body.data, db)
        return {"ok": True}
    finally:
        db.close()


@router.post("/api/settings/{section}/reset")
def settings_reset(section: str, yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    db = SessionLocal()
    try:
        row = db.get(Setting, section)
        if row:
            db.delete(row)
            db.commit()
        invalidate()
        return {"ok": True, "data": get_settings().get(section)}
    finally:
        db.close()


# --------------------------------------------------------------------------- статистика

@router.get("/api/stats/daily")
def stats_daily(days: int = 30, yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    db = SessionLocal()
    try:
        rows = db.query(DailyStat).order_by(DailyStat.day.desc()).limit(days * 2).all()
        agg: dict[str, dict] = {}
        for r in rows:
            a = agg.setdefault(r.day, {"day": r.day, "messages": 0, "active_users": 0,
                                       "new_members": 0, "bot_starts": 0, "scans": 0})
            a["messages"] += r.messages or 0
            a["active_users"] += r.active_users or 0
            a["new_members"] += r.new_members or 0
            a["bot_starts"] += r.bot_starts or 0
            a["scans"] += r.scans or 0
        out = sorted(agg.values(), key=lambda x: x["day"])[-days:]
        return {"items": out}
    finally:
        db.close()


@router.get("/api/ghosts")
def ghosts(yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    s = get_settings()
    days = int(s["monitoring"].get("ghost_days", 30))
    cut = utcnow() - timedelta(days=days)
    db = SessionLocal()
    try:
        rows = (db.query(User).filter(User.status == "member")
                .filter((User.last_seen.is_(None)) | (User.last_seen < cut)).all())
        return {"days": days, "items": [_user_brief(u) for u in rows]}
    finally:
        db.close()


@router.get("/api/llm_usage")
def llm_usage(days: int = 30, yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    cut = utcnow() - timedelta(days=days)
    db = SessionLocal()
    try:
        rows = db.query(Scan).filter(Scan.created_at >= cut).all()
        by_prompt: dict[str, dict] = {}
        for r in rows:
            k = r.prompt_key or "?"
            a = by_prompt.setdefault(k, {"prompt_key": k, "calls": 0, "tokens": 0, "cost_rub": 0.0})
            a["calls"] += 1
            a["tokens"] += (r.prompt_tokens or 0) + (r.completion_tokens or 0)
            a["cost_rub"] = round(a["cost_rub"] + (r.cost_rub or 0), 4)
        return {"items": sorted(by_prompt.values(), key=lambda x: -x["calls"]),
                "total_calls": len(rows),
                "total_tokens": sum((r.prompt_tokens or 0) + (r.completion_tokens or 0) for r in rows),
                "total_cost_rub": round(sum(r.cost_rub or 0 for r in rows), 2)}
    finally:
        db.close()


# --------------------------------------------------------------------------- инструменты

class SynastryIn(BaseModel):
    user_a: int
    user_b: int


@router.post("/api/synastry")
def synastry(body: SynastryIn, yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    db = SessionLocal()
    try:
        a, b = db.get(User, body.user_a), db.get(User, body.user_b)
        if not a or not b or not a.birth_date or not b.birth_date:
            raise HTTPException(404, "Нужны данные рождения обоих")
        sa = _subject(a)
        sb = _subject(b)
        syn = astro.synastry_chart(sa, sb)
        aspects = [x for x in syn["aspects"] if x["orbit"] <= 8]
        s = get_settings()
        gen = llm.generate("synastry", {"aspects": aspects[:60]}, db=db, kind="synastry",
                           user_id=a.id, model_key="model", max_tokens_key="max_tokens_bot", settings=s)
        return {"aspects": aspects[:80], "text": gen["text"],
                "svg": astro.render_svg(syn["chart_data"], theme="classic", style="modern", grid_type="table")}
    finally:
        db.close()


class TransitIn(BaseModel):
    user_id: int
    date: str | None = None      # YYYY-MM-DD
    include_fast: bool | None = None


@router.post("/api/transits")
def transits(body: TransitIn, yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    db = SessionLocal()
    try:
        u = db.get(User, body.user_id)
        if not u or not u.chart():
            raise HTTPException(404, "Нет карты")
        when = (datetime.fromisoformat(body.date).replace(tzinfo=timezone.utc)
                if body.date else datetime.now(timezone.utc))
        tr = astro.active_transits(u.chart(), when, get_settings(), include_fast=body.include_fast)
        return tr
    finally:
        db.close()


def _subject(u: User):
    y, m, d = (int(x) for x in u.birth_date.split("-"))
    if u.time_known and u.birth_time:
        hh, mm = (int(x) for x in u.birth_time.split(":")[:2])
    else:
        hh, mm = 12, 0
    if not u.lat or not u.lng:
        lat, lng, tz = astro.resolve_location(u.birth_city or "Москва")
    else:
        lat, lng, tz = u.lat, u.lng, u.tz_str or "UTC"
    return astro.make_subject(u.birth_name or u.first_name or "User", y, m, d, hh, mm, lat, lng, tz)


class DigestIn(BaseModel):
    send_now: bool = True


@router.post("/api/digest/send")
def digest_send(yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    """Ручная отправка дайджеста транзитной погоды в тему [SENSORS]."""
    _check(yato_admin)
    import asyncio
    from . import main as main_module
    try:
        ok = asyncio.run(main_module._send_sensors_digest())
        return {"ok": bool(ok)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)}


class MessageIn(BaseModel):
    text: str


@router.post("/api/user/{uid}/message")
def user_message(uid: int, body: MessageIn,
                 yato_admin: str | None = Cookie(default=None, alias=config.ADMIN_COOKIE_NAME)):
    _check(yato_admin)
    db = SessionLocal()
    try:
        u = db.get(User, uid)
        if not u:
            raise HTTPException(404, "Не найден")
        res = _tg_call("sendMessage", {"chat_id": u.tg_id, "text": body.text[:4000]})
        return {"ok": bool(res.get("ok")), "tg": res.get("description", "ok")}
    finally:
        db.close()
