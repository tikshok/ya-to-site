"""Модели БД (SQLAlchemy 2.0). Работает и с SQLite, и с PostgreSQL (Timeweb БД)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text,
    UniqueConstraint, create_engine, func, select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from . import config


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tg_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # Данные рождения
    birth_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    birth_date: Mapped[str | None] = mapped_column(String(10), nullable=True)   # YYYY-MM-DD
    birth_time: Mapped[str | None] = mapped_column(String(5), nullable=True)    # HH:MM
    time_known: Mapped[bool] = mapped_column(Boolean, default=True)
    birth_city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    tz_str: Mapped[str | None] = mapped_column(String(64), nullable=True)

    request_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    chart_json: Mapped[str | None] = mapped_column(Text, nullable=True)   # полная нормализованная карта
    score_json: Mapped[str | None] = mapped_column(Text, nullable=True)   # индекс A/B + разбивка
    extra_json: Mapped[str | None] = mapped_column(Text, nullable=True)   # пифагор, HD, матрица судьбы, заметки

    score_a: Mapped[int] = mapped_column(Integer, default=0)
    score_b: Mapped[int] = mapped_column(Integer, default=0)
    ones_count: Mapped[int] = mapped_column(Integer, default=0)
    zone: Mapped[str] = mapped_column(String(16), default="unknown")  # low/mid/high/bomb

    # Статус в воронке
    status: Mapped[str] = mapped_column(String(16), default="new")  # new/scan_done/waitlist/member/rejected/left
    premium: Mapped[bool] = mapped_column(Boolean, default=False)
    premium_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    premium_source: Mapped[str | None] = mapped_column(String(16), nullable=True)  # stars/manual
    tag: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    joined_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    msg_count: Mapped[int] = mapped_column(Integer, default=0)
    join_requested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    def extra(self) -> dict:
        return json.loads(self.extra_json) if self.extra_json else {}

    def set_extra(self, data: dict) -> None:
        self.extra_json = json.dumps(data, ensure_ascii=False)

    def score(self) -> dict:
        return json.loads(self.score_json) if self.score_json else {}

    def chart(self) -> dict:
        return json.loads(self.chart_json) if self.chart_json else {}


class Scan(Base):
    __tablename__ = "scans"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(24))         # natal_site / natal_bot / transit / synastry
    prompt_key: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(64))
    payload_json: Mapped[str | None] = mapped_column(Text)
    result_text: Mapped[str | None] = mapped_column(Text)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_rub: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ActivityEvent(Base):
    __tablename__ = "activity"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    tg_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    kind: Mapped[str] = mapped_column(String(24))  # message / join / leave / bot_start / payment
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class DailyStat(Base):
    __tablename__ = "daily_stats"
    __table_args__ = (UniqueConstraint("day", "chat_id", name="uq_day_chat"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[str] = mapped_column(String(10), index=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    messages: Mapped[int] = mapped_column(Integer, default=0)
    active_users: Mapped[int] = mapped_column(Integer, default=0)
    new_members: Mapped[int] = mapped_column(Integer, default=0)
    bot_starts: Mapped[int] = mapped_column(Integer, default=0)
    scans: Mapped[int] = mapped_column(Integer, default=0)


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))      # subscription / audit
    provider: Mapped[str] = mapped_column(String(16))  # stars / crypto / manual
    amount: Mapped[int] = mapped_column(Integer, default=0)  # в Stars (копейках/единицах)
    currency: Mapped[str] = mapped_column(String(8), default="XTR")
    status: Mapped[str] = mapped_column(String(16), default="paid")
    payload: Mapped[str | None] = mapped_column(String(128), nullable=True)
    charge_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BotSession(Base):
    __tablename__ = "bot_sessions"
    tg_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    state: Mapped[str | None] = mapped_column(String(32), nullable=True)
    data_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AdminLog(Base):
    __tablename__ = "admin_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admin: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


def _normalize_url(url: str) -> str:
    """postgres:// -> postgresql://, mysql:// -> mysql+pymysql:// (драйвер pymysql)."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("mysql://"):
        url = "mysql+pymysql://" + url[len("mysql://"):]
    if url.startswith("mysql+pymysql://") and "charset=" not in url:
        url += ("&" if "?" in url else "?") + "charset=utf8mb4"
    return url


def _prefer_ipv4(url: str) -> str:
    """Если в URL имя хоста — заменяем на его IPv4-адрес.
    Нужно для площадок без IPv6 (иначе pymysql: [Errno 99] Cannot assign requested address)."""
    import socket
    from urllib.parse import urlsplit, urlunsplit
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if not host or host in ("localhost", "127.0.0.1"):
            return url
        # если уже IP — не трогаем
        try:
            socket.inet_aton(host)
            return url
        except OSError:
            pass
        infos = socket.getaddrinfo(host, parts.port or 3306, socket.AF_INET, socket.SOCK_STREAM)
        ip = infos[0][4][0]
        netloc = ip + (f":{parts.port}" if parts.port else "")
        if parts.username:
            cred = parts.username + (f":{parts.password}" if parts.password else "")
            netloc = f"{cred}@{netloc}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    except Exception:  # noqa: BLE001
        return url


DATABASE_URL = _prefer_ipv4(
    _normalize_url("mysql://cp938043_yato:NFD2eCW7@72.56.72.223:3306/cp938043_yato")
)
_is_pg = DATABASE_URL.startswith("postgres")
_is_mysql = DATABASE_URL.startswith("mysql")

_engine_kwargs = {"pool_pre_ping": True}
if _is_pg or _is_mysql:
    _engine_kwargs["pool_recycle"] = 1800
else:
    _engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)


def get_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def bump_daily(db, chat_id: int, field: str, amount: int = 1, day: str | None = None) -> None:
    day = day or utcnow().strftime("%Y-%m-%d")
    row = db.execute(
        select(DailyStat).where(DailyStat.day == day, DailyStat.chat_id == chat_id)
    ).scalar_one_or_none()
    if row is None:
        row = DailyStat(day=day, chat_id=chat_id)
        db.add(row)
    setattr(row, field, (getattr(row, field) or 0) + amount)
    db.commit()
