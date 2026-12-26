"""Слой настроек: значения по умолчанию + переопределения из БД (таблица settings)."""
from __future__ import annotations

import copy
import json

from .settings_defaults import DEFAULTS


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


_CACHE: dict | None = None


def invalidate() -> None:
    global _CACHE
    _CACHE = None


def get_settings(db=None) -> dict:
    """Возвращает полный словарь настроек (defaults + БД). Кэш — в памяти процесса."""
    global _CACHE
    if _CACHE is not None and db is None:
        return _CACHE

    from .db import SessionLocal, Setting

    own = db is None
    if own:
        db = SessionLocal()
    try:
        rows = db.query(Setting).all()
        values = {}
        for r in rows:
            try:
                values[r.key] = json.loads(r.value_json)
            except Exception:
                continue
        merged = _deep_merge(DEFAULTS, values)
    finally:
        if own:
            db.close()

    _CACHE = merged
    return merged


def get_section(section: str, db=None) -> dict:
    return get_settings(db).get(section, {})


def set_section(section: str, data: dict, db) -> None:
    from .db import Setting

    row = db.get(Setting, section)
    payload = json.dumps(data, ensure_ascii=False)
    if row is None:
        db.add(Setting(key=section, value_json=payload))
    else:
        row.value_json = payload
    db.commit()
    invalidate()
