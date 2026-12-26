"""Дизайн человека (Human Design) и Матрица судьбы (базовая схема) — сырые данные для админки."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

try:  # kerykeion 6.x -> libephemeris, старые версии -> swisseph
    import libephemeris as _swe  # type: ignore
except Exception:  # pragma: no cover
    import swisseph as _swe  # type: ignore

# --------------------------------------------------------------------------- Дизайн человека

# Порядок гейтов от 2°00' Водолея по часовой (зодиакальному) кругу
GATE_ORDER = [
    41, 19, 13, 49, 30, 55, 37, 63, 22, 36, 25, 17, 21, 51, 42, 3, 27, 24, 2, 23,
    8, 20, 16, 35, 45, 12, 15, 52, 39, 53, 62, 56, 31, 33, 7, 4, 29, 59, 40, 64,
    47, 6, 46, 18, 48, 57, 32, 50, 28, 44, 1, 43, 14, 34, 9, 5, 26, 11, 10, 58,
    38, 54, 61, 60,
]
WHEEL_START = 302.0          # 2°00' Водолея
GATE_SPAN = 360.0 / 64.0     # 5.625°
LINE_SPAN = GATE_SPAN / 6.0  # 0.9375°

CENTERS = {
    "head": {"ru": "Голова (Head)", "gates": {64, 61, 63}},
    "ajna": {"ru": "Аджна", "gates": {47, 24, 4, 17, 43, 11}},
    "throat": {"ru": "Горло", "gates": {62, 23, 56, 35, 12, 45, 31, 8, 20, 16, 33}},
    "g": {"ru": "G / Самость", "gates": {1, 13, 25, 46, 2, 15, 10, 7}},
    "heart": {"ru": "Сердце / Эго", "gates": {21, 40, 26, 51}},
    "sacral": {"ru": "Сакральный", "gates": {5, 14, 29, 59, 9, 3, 42, 27, 34}},
    "spleen": {"ru": "Селезёночный", "gates": {48, 57, 44, 50, 32, 28, 18}},
    "solar": {"ru": "Солнечное сплетение", "gates": {36, 22, 37, 6, 49, 55, 30}},
    "root": {"ru": "Корневой", "gates": {58, 38, 54, 53, 60, 52, 19, 39, 41}},
}
GATE_CENTER = {g: c for c, v in CENTERS.items() for g in v["gates"]}

# 36 каналов: (гейт1, гейт2, центр1, центр2)
CHANNELS = [
    (64, 47, "head", "ajna"), (61, 24, "head", "ajna"), (63, 4, "head", "ajna"),
    (17, 62, "ajna", "throat"), (43, 23, "ajna", "throat"), (11, 56, "ajna", "throat"),
    (16, 48, "throat", "spleen"), (20, 57, "throat", "spleen"), (35, 36, "throat", "solar"),
    (12, 22, "throat", "solar"), (45, 21, "throat", "heart"), (31, 7, "throat", "g"),
    (8, 1, "throat", "g"), (33, 13, "throat", "g"), (26, 44, "heart", "spleen"),
    (40, 37, "heart", "solar"), (51, 25, "heart", "g"), (10, 57, "g", "spleen"),
    (10, 34, "g", "sacral"), (10, 20, "g", "throat"), (2, 14, "g", "sacral"),
    (15, 5, "g", "sacral"), (46, 29, "g", "sacral"), (7, 31, "g", "throat"),
    (5, 15, "sacral", "g"), (14, 2, "sacral", "g"), (29, 46, "sacral", "g"),
    (59, 6, "sacral", "solar"), (9, 52, "sacral", "root"), (3, 60, "sacral", "root"),
    (42, 53, "sacral", "root"), (27, 50, "sacral", "spleen"), (34, 57, "sacral", "spleen"),
    (34, 10, "sacral", "g"), (34, 20, "sacral", "throat"), (34, 57, "sacral", "spleen"),
    (6, 59, "solar", "sacral"), (37, 40, "solar", "heart"), (22, 12, "solar", "throat"),
    (36, 35, "solar", "throat"), (30, 41, "solar", "root"), (55, 39, "solar", "root"),
    (49, 19, "solar", "root"), (19, 49, "root", "solar"), (39, 55, "root", "solar"),
    (41, 30, "root", "solar"), (58, 18, "root", "spleen"), (38, 28, "root", "spleen"),
    (54, 32, "root", "spleen"), (53, 42, "root", "sacral"), (60, 3, "root", "sacral"),
    (52, 9, "root", "sacral"), (19, 49, "root", "solar"), (28, 38, "spleen", "root"),
    (18, 58, "spleen", "root"), (32, 54, "spleen", "root"), (50, 27, "spleen", "sacral"),
    (44, 26, "spleen", "heart"), (57, 20, "spleen", "throat"), (57, 10, "spleen", "g"),
    (57, 34, "spleen", "sacral"), (48, 16, "spleen", "throat"), (21, 45, "heart", "throat"),
    (26, 44, "heart", "spleen"), (40, 37, "heart", "solar"), (25, 51, "g", "heart"),
]
# уникальные каналы (без дублей)
CHANNELS = list({tuple(sorted((a, b))): (a, b, ca, cb) for a, b, ca, cb in CHANNELS}.values())

HD_PLANETS = [("sun", 0), ("earth", 1), ("moon", 1), ("mercury", 2), ("venus", 3),
              ("mars", 4), ("jupiter", 5), ("saturn", 6), ("uranus", 7), ("neptune", 8),
              ("pluto", 9)]
HD_PLANETS_RU = {"sun": "Солнце", "earth": "Земля", "moon": "Луна", "mercury": "Меркурий",
                 "venus": "Венера", "mars": "Марс", "jupiter": "Юпитер", "saturn": "Сатурн",
                 "uranus": "Уран", "neptune": "Нептун", "pluto": "Плутон",
                 "node": "Северный узел", "snode": "Южный узел"}


def _jd(dt: datetime) -> float:
    return _swe.julday(dt.year, dt.month, dt.day, dt.hour + dt.minute / 60.0)


def _lon(planet_id: int, dt: datetime) -> float:
    return float(_swe.calc_ut(_jd(dt), planet_id)[0][0])


def gate_line(lon: float) -> dict:
    """Долгота -> гейт, линия, цвет, тон."""
    offset = (lon - WHEEL_START) % 360.0
    idx = int(offset / GATE_SPAN) % 64
    gate = GATE_ORDER[idx]
    in_gate = offset - idx * GATE_SPAN
    line = int(in_gate / LINE_SPAN) + 1
    color = int((in_gate % LINE_SPAN) / (LINE_SPAN / 6)) + 1
    tone = int((in_gate % (LINE_SPAN / 6)) / (LINE_SPAN / 36)) + 1
    return {"gate": gate, "line": min(line, 6), "color": min(color, 6), "tone": min(tone, 6),
            "center": GATE_CENTER.get(gate, "?"), "longitude": round(lon % 360, 2)}


def _hd_positions(dt: datetime) -> dict:
    out = {}
    for key, pid in HD_PLANETS:
        if key == "earth":
            continue
        lon = _lon(pid, dt)
        out[key] = gate_line(lon)
        if key == "sun":
            out["earth"] = gate_line((lon + 180.0) % 360.0)
    # узлы (средний лунный узел)
    node_id = getattr(_swe, "MEAN_NODE", 10)
    nlon = _lon(node_id, dt)
    out["node"] = gate_line(nlon)
    out["snode"] = gate_line((nlon + 180.0) % 360.0)
    return out


def _design_time(birth_utc: datetime) -> datetime:
    """Момент, когда Солнце было на 88° дуги раньше рождения (дизайн-карта)."""
    target = (_lon(0, birth_utc) - 88.0) % 360.0
    lo, hi = birth_utc - timedelta(days=100), birth_utc - timedelta(days=75)

    def f(dt):
        d = (_lon(0, dt) - target) % 360.0
        return d - 360.0 if d > 180 else d

    for _ in range(40):
        mid = lo + (hi - lo) / 2
        if f(mid) < 0:
            lo = mid
        else:
            hi = mid
    return lo + (hi - lo) / 2


def _hd_type(defined: set[str], channels: list[tuple[int, int]]) -> tuple[str, str, str]:
    """Возвращает (тип, стратегия, авторитет)."""
    throat = "throat" in defined
    sacral = "sacral" in defined
    motors = {"root", "sacral", "solar", "heart"}

    # мотор, соединённый каналом с горлом (напрямую)
    motor_to_throat = any(
        (a in motors and b == "throat") or (b in motors and a == "throat") for a, b in channels
    )
    if not defined:
        hd_type, strategy = "Рефлектор", "Ждать полный лунный цикл (≈28 дней)"
    elif sacral and motor_to_throat and throat:
        hd_type, strategy = "Манифестирующий Генератор", "Ждать отклика, затем информировать"
    elif sacral:
        hd_type, strategy = "Генератор", "Ждать отклика"
    elif motor_to_throat and throat:
        hd_type, strategy = "Манифестор", "Информировать перед действием"
    else:
        hd_type, strategy = "Проектор", "Ждать приглашения"

    if "solar" in defined:
        authority = "Эмоциональный"
    elif "sacral" in defined:
        authority = "Сакральный"
    elif "spleen" in defined:
        authority = "Селезёночный"
    elif "heart" in defined:
        authority = "Эго-манифестированный"
    elif "g" in defined:
        authority = "Само-проекция (G)"
    elif "head" in defined or "ajna" in defined:
        authority = "Ментальный (внешний)"
    else:
        authority = "Лунный"
    return hd_type, strategy, authority


def human_design(birth_utc: datetime, birth_local: datetime | None = None) -> dict:
    """Расчёт Дизайна человека. birth_utc — момент рождения в UTC."""
    design_utc = _design_time(birth_utc)
    personality = _hd_positions(birth_utc)
    design = _hd_positions(design_utc)

    gates_defined = {v["gate"] for v in personality.values()} | {v["gate"] for v in design.values()}
    active_channels = []
    for a, b, ca, cb in CHANNELS:
        if a in gates_defined and b in gates_defined:
            active_channels.append({"gates": [a, b], "centers": [ca, cb]})
    defined_centers = set()
    for ch in active_channels:
        defined_centers.update(ch["centers"])
    undef_centers = [c for c in CENTERS if c not in defined_centers]

    hd_type, strategy, authority = _hd_type(defined_centers, [(a, b) for a, b, _, _ in
                                                               [(c["gates"][0], c["gates"][1], 0, 0) for c in active_channels]])
    p_sun, p_earth = personality["sun"], personality["earth"]
    d_sun, d_earth = design["sun"], design["earth"]
    profile = f"{p_sun['line']}/{d_sun['line']}"

    def fmt(pos: dict) -> dict:
        return {k: {"gate": v["gate"], "line": v["line"], "center": v["center"],
                    "center_ru": CENTERS.get(v["center"], {}).get("ru", v["center"])}
                for k, v in pos.items()}

    return {
        "type": hd_type,
        "strategy": strategy,
        "authority": authority,
        "profile": profile,
        "definition": _definition(active_channels),
        "signature": _signature(hd_type),
        "not_self": _not_self(hd_type),
        "personality": fmt(personality),
        "design": fmt(design),
        "defined_centers": sorted(defined_centers),
        "defined_centers_ru": [CENTERS[c]["ru"] for c in sorted(defined_centers)],
        "open_centers_ru": [CENTERS[c]["ru"] for c in undef_centers],
        "channels": [f"{c['gates'][0]}-{c['gates'][1]}" for c in active_channels],
        "design_date_utc": design_utc.isoformat(timespec="minutes"),
        "raw": {
            "personality": {k: {"gate": v["gate"], "line": v["line"], "color": v["color"],
                                "tone": v["tone"]} for k, v in personality.items()},
            "design": {k: {"gate": v["gate"], "line": v["line"], "color": v["color"],
                           "tone": v["tone"]} for k, v in design.items()},
        },
        "note": "Расчёт по Раве-мандале (гейт 41 = 2° Водолея), дизайн — Солнце на 88° дуги раньше рождения.",
    }


def _definition(channels: list[dict]) -> str:
    """Число «определений» — число связных групп определённых центров."""
    adj: dict[str, set[str]] = {}
    for ch in channels:
        a, b = ch["centers"]
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    seen, groups = set(), 0
    for c in adj:
        if c in seen:
            continue
        groups += 1
        stack = [c]
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            stack.extend(adj.get(x, ()))
    names = {0: "Нет определения", 1: "Единое", 2: "Двойное", 3: "Тройное", 4: "Четверное"}
    return names.get(groups, "Множественное")


def _signature(t: str) -> str:
    return {"Генератор": "Удовлетворение", "Манифестирующий Генератор": "Удовлетворение",
            "Манифестор": "Мир", "Проектор": "Успех", "Рефлектор": "Удивление"}.get(t, "—")


def _not_self(t: str) -> str:
    return {"Генератор": "Фрустрация", "Манифестирующий Генератор": "Фрустрация и гнев",
            "Манифестор": "Гнев", "Проектор": "Горечь", "Рефлектор": "Разочарование"}.get(t, "—")


# --------------------------------------------------------------------------- Матрица судьбы

ARCANA = {
    1: "Маг", 2: "Верховная Жрица", 3: "Императрица", 4: "Император", 5: "Иерофант",
    6: "Влюблённые", 7: "Колесница", 8: "Справедливость", 9: "Отшельник",
    10: "Колесо Фортуны", 11: "Сила", 12: "Повешенный", 13: "Смерть", 14: "Умеренность",
    15: "Дьявол", 16: "Башня", 17: "Звезда", 18: "Луна", 19: "Солнце", 20: "Суд",
    21: "Мир", 22: "Шут",
}


def arcana(n: int) -> int:
    n = abs(int(n))
    if n == 0:
        return 22
    while n > 22:
        n = n - 22
    return n or 22


def matrix_of_fate(date_str: str) -> dict:
    """Базовая матрица судьбы по дате рождения (дд.мм.гггг).

    Схема (энергии 1–22):
      день  = число месяца (свёрнуто до 22)
      месяц = месяц
      год   = сумма цифр года (свёрнуто)
      сумма = день + месяц + год (свёрнуто)   — «кармический хвост»
      центр = день + месяц + год + сумма (свёрнуто)
      д+г, м+г, д+м — диагональные суммы
      год+центр — «точка реализации»
    """
    try:
        y, m, d = (int(x) for x in date_str.split("-"))
    except Exception:
        return {"valid": False}

    day = arcana(d)
    month = arcana(m)
    year = arcana(sum(int(c) for c in str(y)))
    total = arcana(day + month + year)
    center = arcana(day + month + year + total)
    dg = arcana(day + year)
    mg = arcana(month + year)
    dm = arcana(day + month)
    yc = arcana(year + center)

    def item(n: int, label: str, where: str) -> dict:
        return {"value": n, "arcana": ARCANA.get(n, str(n)), "label": label, "where": where}

    points = {
        "day": item(day, "День рождения", "низ слева"),
        "month": item(month, "Месяц", "верх слева"),
        "year": item(year, "Год", "верх справа"),
        "sum": item(total, "Сумма (кармический хвост)", "низ справа"),
        "center": item(center, "Центр", "центр"),
        "day_year": item(dg, "День + Год", "диагональ 1"),
        "month_year": item(mg, "Месяц + Год", "диагональ 2"),
        "day_month": item(dm, "День + Месяц", "диагональ 3"),
        "year_center": item(yc, "Год + Центр", "точка реализации"),
    }
    return {"valid": True, "points": points,
            "summary": {k: f"{v['value']} · {v['arcana']}" for k, v in points.items()},
            "note": "Базовая схема (8 энергий + центр). Точные позиции и трактовки можно расширить в админке."}


def build_extra(date_str: str, birth_utc: datetime | None) -> dict:
    """Собирает HD + матрицу судьбы + пифагор в один словарь extra_json."""
    from .scoring import pythagoras

    out = {"pythagoras": pythagoras(date_str)}
    if birth_utc is not None:
        try:
            out["human_design"] = human_design(birth_utc)
        except Exception as e:  # noqa: BLE001
            out["human_design"] = {"error": str(e)}
    try:
        out["matrix_of_fate"] = matrix_of_fate(date_str)
    except Exception as e:  # noqa: BLE001
        out["matrix_of_fate"] = {"error": str(e)}
    return out
