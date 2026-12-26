"""Движок индекса «Устойчивость и сила личности»: контур A (каркас) + контур B (натиск).

Реализация строго по спецификации: орбисы 0–2° (точный) и 2–6° (широкий),
один аспект не считается дважды (берётся максимальный балл),
без времени рождения все домовые бонусы = 0.
Все веса читаются из settings["scoring"] и правятся в админке.
"""
from __future__ import annotations

ASPECT_ANGLES = {
    "conjunction": 0, "opposition": 180, "square": 90,
    "trine": 120, "sextile": 60, "quincunx": 150,
    "semisextile": 30, "semisquare": 45, "sesquiquadrate": 135,
}

SIGN_RULER = {
    "Aries": "mars", "Taurus": "venus", "Gemini": "mercury", "Cancer": "moon",
    "Leo": "sun", "Virgo": "mercury", "Libra": "venus", "Scorpio": "pluto",
    "Sagittarius": "jupiter", "Capricorn": "saturn", "Aquarius": "uranus", "Pisces": "neptune",
}


def angular_diff(a: float, b: float) -> float:
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


# --------------------------------------------------------------------------- Пифагор

def pythagoras(date_str: str) -> dict:
    """Квадрат Пифагора: считаем количество единиц в матрице.

    date_str: YYYY-MM-DD. Возвращает {"ones": n, "matrix": {"1": "111", ...}, "working": [...] }.
    """
    try:
        y, m, d = (int(x) for x in date_str.split("-"))
    except Exception:
        return {"ones": 0, "matrix": {}, "working": [], "valid": False}

    day_str = f"{d:02d}{m:02d}{y:04d}"
    n1 = sum(int(c) for c in day_str)
    n2 = sum(int(c) for c in str(n1))
    first_digit = int(str(d)[0])
    n3 = n1 - 2 * first_digit
    n4 = sum(int(c) for c in str(abs(n3)))
    working = [n1, n2, n3, n4]

    all_digits = day_str + "".join(str(abs(x)) for x in working)
    matrix = {}
    for i in range(1, 10):
        cnt = all_digits.count(str(i))
        if cnt:
            matrix[str(i)] = str(i) * cnt
    return {
        "ones": all_digits.count("1"),
        "matrix": matrix,
        "working": working,
        "digits": all_digits,
        "valid": True,
    }


def pythagoras_points(ones: int, w: dict) -> int:
    table = w.get("pythagoras", {})
    key = str(min(ones, 6))
    if key in table:
        return int(table[key])
    # если в админке задали точные ключи до 6
    return int(table.get(str(ones), 0))


# --------------------------------------------------------------------------- Контуры

def _sign_of(chart: dict, planet: str) -> str:
    p = (chart.get("planets") or {}).get(planet) or {}
    return p.get("sign") or ""


def _house_of(chart: dict, planet: str, time_known: bool):
    if not time_known:
        return None
    h = ((chart.get("planets") or {}).get(planet) or {}).get("house")
    try:
        return int(h) if h is not None else None
    except Exception:
        return None


def _house_points(table: dict, house) -> int:
    if house is None:
        return 0
    return int(table.get(str(house), 0))


def _get_abs(chart: dict, point: str):
    if point in ("asc", "mc"):
        return (chart.get(point) or {}).get("abs_pos")
    p = (chart.get("planets") or {}).get(point) or {}
    return p.get("abs_pos")


def _aspects_between(chart: dict, p1: str, p2: str) -> list[dict]:
    out = []
    for a in chart.get("aspects", []):
        x, y = a.get("p1"), a.get("p2")
        if {x, y} == {p1, p2}:
            out.append(a)
    return out


def _is_hard(aspect: str) -> bool:
    return aspect in ("conjunction", "square", "opposition")


def _is_soft(aspect: str) -> bool:
    return aspect in ("trine", "sextile")


def compute_index(chart: dict, pyth: dict, w: dict) -> dict:
    """Возвращает полный разбор индекса. w = settings["scoring"]."""
    time_known = bool(chart.get("time_known", True))
    signs = {k: _sign_of(chart, k) for k in ("sun", "moon", "saturn", "mars", "pluto")}

    bd_b: list[dict] = []
    bd_a: list[dict] = []

    def add(container, label, points, detail=""):
        if points:
            container.append({"label": label, "points": int(points), "detail": detail})
        return int(points)

    # ------------------------------------------------------------------ КОНТУР Б
    B = 0

    # Плутон: знак + дом + близость к ASC + управление
    B += add(bd_b, "Плутон в знаке", w["pluto_sign"].get(signs["pluto"], 0), signs["pluto"])
    pl_house = _house_of(chart, "pluto", time_known)
    B += add(bd_b, "Плутон в доме", _house_points(w["pluto_house"], pl_house), f"дом {pl_house}")

    near_orb = float(w.get("near_asc_orb", 3.0))
    asc_abs = _get_abs(chart, "asc")
    if time_known and pl_house == 1 and asc_abs is not None:
        pl_abs = _get_abs(chart, "pluto")
        if pl_abs is not None and angular_diff(pl_abs, asc_abs) <= near_orb:
            B += add(bd_b, "Плутон в 1-м у ASC", w.get("pluto_near_asc_bonus", 2),
                     f"{angular_diff(pl_abs, asc_abs):.1f}° от ASC")
    if time_known:
        for hnum, pts in (w.get("pluto_rules_house") or {}).items():
            h = next((x for x in chart.get("houses", []) if str(x.get("number")) == str(hnum)), None)
            if h and SIGN_RULER.get(h.get("sign")) == "pluto":
                B += add(bd_b, f"Плутон управляет {hnum}-м домом", int(pts), h.get("sign"))

    # Марс: знак + дом + близость к ASC
    B += add(bd_b, "Марс в знаке", w["mars_sign"].get(signs["mars"], 0), signs["mars"])
    ma_house = _house_of(chart, "mars", time_known)
    B += add(bd_b, "Марс в доме", _house_points(w["mars_house"], ma_house), f"дом {ma_house}")
    if time_known and ma_house == 1 and asc_abs is not None:
        ma_abs = _get_abs(chart, "mars")
        if ma_abs is not None and angular_diff(ma_abs, asc_abs) <= near_orb:
            B += add(bd_b, "Марс в 1-м у ASC", w.get("mars_near_asc_bonus", 2),
                     f"{angular_diff(ma_abs, asc_abs):.1f}° от ASC")

    # Аспекты: собираем по парам, один и тот же аспект не считаем дважды
    mp_w = w.get("mars_pluto_aspect", {})
    cc_w = w.get("core_contact", {})
    core_orb = float(w.get("core_orb", 6.0))

    pair_scores: dict[tuple, dict] = {}

    # Марс—Плутон
    for a in _aspects_between(chart, "mars", "pluto"):
        asp = a.get("aspect"); orb = float(a.get("orbit") or 0)
        pts = 0
        if asp == "conjunction":
            pts = mp_w.get("conjunction_2", 3) if orb <= 2 else (mp_w.get("conjunction_6", 2) if orb <= 6 else 0)
        elif asp in ("square", "opposition"):
            pts = mp_w.get("hard_2", 2) if orb <= 2 else (mp_w.get("hard_6", 1) if orb <= 6 else 0)
        elif asp in ("trine", "sextile"):
            pts = mp_w.get("soft", 1) if orb <= 6 else 0
        if pts:
            pair_scores[("mars", "pluto")] = {
                "score": max(pts, pair_scores.get(("mars", "pluto"), {}).get("score", 0)),
                "label": "Марс—Плутон", "detail": f"{asp} {orb:.1f}°",
            }

    # Аспект к ядру (с участием Марса или Плутона)
    core_targets = ("sun", "moon", "mc", "asc", "uranus", "neptune", "saturn", "mercury", "venus")
    for a in chart.get("aspects", []):
        p1, p2 = a.get("p1"), a.get("p2")
        asp = a.get("aspect"); orb = float(a.get("orbit") or 0)
        if orb > core_orb or asp not in ASPECT_ANGLES:
            continue
        pm = None
        if p1 in ("mars", "pluto") and p2 in core_targets:
            pm, other = p1, p2
        elif p2 in ("mars", "pluto") and p1 in core_targets:
            pm, other = p2, p1
        if not pm:
            continue
        pts = 0
        if other in ("sun", "moon", "asc", "mc"):
            if _is_hard(asp) and orb <= 2:
                pts = cc_w.get("hard_to_lights_2", 3)
            elif _is_soft(asp) and asp in ("trine", "sextile"):
                pts = cc_w.get("soft_to_lights", 2)
        if other in ("uranus", "neptune", "saturn") and asp in ("conjunction", "square", "opposition", "trine"):
            pts = max(pts, cc_w.get("to_outer", 1))
        if other in ("sun", "moon", "mercury", "venus", "saturn") and 2 < orb <= 6 and asp in (
                "conjunction", "square", "opposition", "trine"):
            pts = max(pts, cc_w.get("hard_to_personal_6", 1))
        if pts:
            key = tuple(sorted((pm, other)))
            prev = pair_scores.get(key, {})
            if pts > prev.get("score", 0):
                pair_scores[key] = {
                    "score": pts,
                    "label": f"Контакт к ядру ({pm}—{other})",
                    "detail": f"{asp} {orb:.1f}°",
                }

    # суммируем: Марс—Плутон (если есть) + 1 лучший контакт к ядру
    used_pairs: set[tuple] = set()
    mp_pair = pair_scores.get(("mars", "pluto"))
    if mp_pair:
        B += add(bd_b, mp_pair["label"], mp_pair["score"], mp_pair["detail"])
        used_pairs.add(("mars", "pluto"))

    other_pairs = {k: v for k, v in pair_scores.items() if k not in used_pairs}
    if other_pairs:
        best_key = max(other_pairs, key=lambda k: other_pairs[k]["score"])
        best = other_pairs[best_key]
        B += add(bd_b, best["label"], best["score"], best["detail"])
        used_pairs.add(best_key)

    # ------------------------------------------------------------------ КОНТУР А
    A = 0
    A += add(bd_a, "Солнце в знаке", w["sun_sign"].get(signs["sun"], 0), signs["sun"])
    A += add(bd_a, "Солнце в доме", _house_points(w["sun_house"], _house_of(chart, "sun", time_known)),
             f"дом {_house_of(chart, 'sun', time_known)}")
    A += add(bd_a, "Луна в знаке", w["moon_sign"].get(signs["moon"], 0), signs["moon"])
    A += add(bd_a, "Луна в доме", _house_points(w["moon_house"], _house_of(chart, "moon", time_known)),
             f"дом {_house_of(chart, 'moon', time_known)}")
    A += add(bd_a, "Сатурн в знаке", w["saturn_sign"].get(signs["saturn"], 0), signs["saturn"])
    A += add(bd_a, "Сатурн в доме", _house_points(w["saturn_house"], _house_of(chart, "saturn", time_known)),
             f"дом {_house_of(chart, 'saturn', time_known)}")
    A += add(bd_a, "Квадрат Пифагора (единицы)", pythagoras_points(pyth.get("ones", 0), w),
             f"{str('1') * pyth.get('ones', 0) or 'нет'}")

    # Бонус связки A: мажорный аспект <= link_orb между Солнцем/Луной/Сатурном и/или ASC/MC
    link_orb = float(w.get("link_orb", 2.0))
    link_aspects = set(w.get("link_aspects") or [])
    link_points = {"sun", "moon", "saturn", "asc", "mc"}
    link_found = None
    for a in chart.get("aspects", []):
        p1, p2 = a.get("p1"), a.get("p2")
        asp = a.get("aspect"); orb = float(a.get("orbit") or 0)
        if p1 in link_points and p2 in link_points and asp in link_aspects and orb <= link_orb:
            if not time_known and ("asc" in (p1, p2) or "mc" in (p1, p2)):
                continue
            key = tuple(sorted((p1, p2)))
            if key in used_pairs:
                continue
            link_found = link_found or (p1, p2, asp, orb)
    if link_found:
        p1, p2, asp, orb = link_found
        A += add(bd_a, "Связка A (светила/Сатурн/углы)", w.get("link_bonus_points", 1), f"{p1}—{p2} {asp} {orb:.1f}°")

    # ------------------------------------------------------------------ флаги «начала знаков»
    ed = w.get("early_degrees", {})
    groups = {"cardinal": set(w.get("cardinal_signs", [])),
              "fixed": set(w.get("fixed_signs", [])),
              "mutable": set(w.get("mutable_signs", []))}
    early = {"cardinal": [], "fixed": [], "mutable": []}
    for pl in w.get("personal_planets", ["sun", "moon", "mercury", "venus", "mars"]):
        p = (chart.get("planets") or {}).get(pl) or {}
        sign = p.get("sign"); deg = p.get("degree")
        if not sign or deg is None:
            continue
        for gname, sset in groups.items():
            if sign in sset:
                limit = float(ed.get(gname, 0))
                if float(deg) <= limit:
                    early[gname].append({"planet": pl, "sign": sign, "degree": round(float(deg), 2)})

    flags = {
        "early": early,
        "fixed_start": bool(early["fixed"]),
        "mutable_start": bool(early["mutable"]),
        "cardinal_start": bool(early["cardinal"]),
        "time_known": time_known,
    }

    z = w.get("zones", {})
    zone = "low"
    if A >= int(z.get("a_high", 15)):
        zone = "high"
    elif A >= int(z.get("a_mid", 8)):
        zone = "mid"
    bomb = (A >= int(z.get("bomb_a", 12)) and B >= int(z.get("bomb_b", 10)) and flags["fixed_start"])
    if bomb:
        zone = "bomb"
    flags["bomb"] = bomb

    # ------------------------------------------------------------ тег соотношения A и B
    ratio = w.get("ratio_tags", {})
    if A > B:
        ratio_key, ratio_tag = "a_gt_b", ratio.get("a_gt_b", "КАРКАС > НАТИСК")
        ratio_note = ratio.get("a_gt_b_note",
                               "устойчивость выше пробивной силы; в кризисе опирается на выдержку, а не на лобовой удар")
    elif B > A:
        ratio_key, ratio_tag = "b_gt_a", ratio.get("b_gt_a", "НАТИСК > КАРКАС")
        ratio_note = ratio.get("b_gt_a_note",
                               "давления больше, чем опоры; риск перегрева и срывов на длинных транзитах")
    else:
        ratio_key, ratio_tag = "equal", ratio.get("equal", "БАЛАНС (A = B)")
        ratio_note = ratio.get("equal_note",
                               "соразмерность контуров; уровень автономности оценивай по сумме A + B")

    return {
        "a": A, "b": B, "total": A + B,
        "breakdown_a": bd_a, "breakdown_b": bd_b,
        "flags": flags, "zone": zone,
        "pythagoras": pyth,
        "ratio": {"key": ratio_key, "tag": ratio_tag, "note": ratio_note},
        "line": f"({A}; {B}) — сумма: {A + B} | [{ratio_tag}]",
    }
