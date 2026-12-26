"""Астрологическое ядро: Kerykeion (натал, транзиты, синастрия, SVG) + расчёт окон транзитов."""
from __future__ import annotations

import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .scoring import angular_diff

try:  # kerykeion 6.x использует libephemeris, старые версии — swisseph
    import libephemeris as _swe  # type: ignore
except Exception:  # pragma: no cover
    try:
        import swisseph as _swe  # type: ignore
    except Exception:
        _swe = None

SIGN_CODES = {
    "Ari": "Aries", "Tau": "Taurus", "Gem": "Gemini", "Can": "Cancer", "Leo": "Leo",
    "Vir": "Virgo", "Lib": "Libra", "Sco": "Scorpio", "Sag": "Sagittarius",
    "Cap": "Capricorn", "Aqu": "Aquarius", "Pis": "Pisces",
}
SIGN_RU = {
    "Aries": "Овен", "Taurus": "Телец", "Gemini": "Близнецы", "Cancer": "Рак",
    "Leo": "Лев", "Virgo": "Дева", "Libra": "Весы", "Scorpio": "Скорпион",
    "Sagittarius": "Стрелец", "Capricorn": "Козерог", "Aquarius": "Водолей", "Pisces": "Рыбы",
}
PLANET_RU = {
    "sun": "Солнце", "moon": "Луна", "mercury": "Меркурий", "venus": "Венера",
    "mars": "Марс", "jupiter": "Юпитер", "saturn": "Сатурн", "uranus": "Уран",
    "neptune": "Нептун", "pluto": "Плутон", "asc": "Асцендент", "mc": "MC",
}
ASPECT_RU = {
    "conjunction": "соединение", "opposition": "оппозиция", "square": "квадрат",
    "trine": "тригон", "sextile": "секстиль", "quincunx": "квинконс",
}

_HOUSE_ORD = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
    "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12,
}

_NAME_TO_KEY = {
    "Sun": "sun", "Moon": "moon", "Mercury": "mercury", "Venus": "venus", "Mars": "mars",
    "Jupiter": "jupiter", "Saturn": "saturn", "Uranus": "uranus", "Neptune": "neptune",
    "Pluto": "pluto", "Ascendant": "asc", "Medium_Coeli": "mc", "Descendant": "dsc",
    "Imum_Coeli": "ic", "Chiron": "chiron", "Mean_Lilith": "lilith", "True_Lilith": "lilith",
    "Mean_North_Lunar_Node": "mean_node", "True_North_Lunar_Node": "true_node",
}


def _canon_sign(value) -> str:
    if not value:
        return ""
    v = str(value)
    return SIGN_CODES.get(v, v)


def _canon_house(value):
    if value is None:
        return None
    if isinstance(value, int):
        return value
    s = str(value)
    if s.isdigit():
        return int(s)
    low = s.lower().replace("-", "_").replace(" ", "_")
    for word, num in _HOUSE_ORD.items():
        if low.startswith(word):
            return num
    return None


def _canon_point(name) -> str:
    if not name:
        return ""
    s = str(name)
    return _NAME_TO_KEY.get(s, s.lower())


def _canon_aspect(name) -> str:
    if not name:
        return ""
    return str(name).lower().replace("-", "").replace(" ", "")


# --------------------------------------------------------------------------- гео

_LOC_CACHE: dict[str, tuple[float, float, str]] = {}


def resolve_location(city: str) -> tuple[float, float, str]:
    key = city.strip().lower()
    if key in _LOC_CACHE:
        return _LOC_CACHE[key]
    from geopy.geocoders import Nominatim
    from timezonefinder import TimezoneFinder

    geolocator = Nominatim(user_agent="ya-to-site-astrology/2.0", timeout=12)
    loc = geolocator.geocode(city, language="ru")
    if not loc:
        loc = geolocator.geocode(city)
    if not loc:
        raise ValueError(f"Город не найден: {city}")
    lat, lng = float(loc.latitude), float(loc.longitude)
    tz = TimezoneFinder().timezone_at(lat=lat, lng=lng)
    if not tz:
        raise ValueError("Не удалось определить часовой пояс")
    _LOC_CACHE[key] = (lat, lng, tz)
    return lat, lng, tz


# --------------------------------------------------------------------------- kerykeion

def _kery():
    from kerykeion import AstrologicalSubjectFactory, ChartDataFactory, ChartDrawer
    return AstrologicalSubjectFactory, ChartDataFactory, ChartDrawer


def make_subject(name: str, year: int, month: int, day: int, hour: int, minute: int,
                 lat: float, lng: float, tz_str: str):
    ASF, _, _ = _kery()
    return ASF.from_birth_data(
        name, year, month, day, hour, minute,
        lat=lat, lng=lng, tz_str=tz_str, online=False,
    )


def build_chart(subject, chart_data, time_known: bool = True) -> dict:
    """Нормализованная карта (канонические ключи) для движка индекса и для LLM."""
    d = subject.model_dump()
    order = ["sun", "moon", "mercury", "venus", "mars", "jupiter", "saturn",
             "uranus", "neptune", "pluto", "chiron", "mean_node", "true_node", "lilith"]
    planets = {}
    for key in order:
        p = d.get(key)
        if not isinstance(p, dict):
            continue
        planets[key] = {
            "name": PLANET_RU.get(key, key),
            "sign": _canon_sign(p.get("sign")),
            "degree": round(float(p.get("position", 0)), 2),
            "abs_pos": round(float(p.get("abs_pos", 0)), 3),
            "house": _canon_house(p.get("house")) if time_known else None,
            "retrograde": bool(p.get("retrograde", False)),
        }

    houses = []
    for i in range(1, 13):
        hkey = ["first_house", "second_house", "third_house", "fourth_house", "fifth_house",
                "sixth_house", "seventh_house", "eighth_house", "ninth_house", "tenth_house",
                "eleventh_house", "twelfth_house"][i - 1]
        h = d.get(hkey)
        if isinstance(h, dict):
            houses.append({
                "number": i,
                "sign": _canon_sign(h.get("sign")),
                "abs_pos": round(float(h.get("abs_pos", 0)), 3),
                "degree": round(float(h.get("position", 0)), 2),
            })

    asc = d.get("ascendant") or {}
    mc = d.get("medium_coeli") or {}
    chart = {
        "planets": planets,
        "houses": houses if time_known else [],
        "asc": {"sign": _canon_sign(asc.get("sign")), "degree": round(float(asc.get("position", 0)), 2),
                "abs_pos": round(float(asc.get("abs_pos", 0)), 3)} if time_known else None,
        "mc": {"sign": _canon_sign(mc.get("sign")), "degree": round(float(mc.get("position", 0)), 2),
               "abs_pos": round(float(mc.get("abs_pos", 0)), 3)} if time_known else None,
        "time_known": time_known,
        "aspects": [],
    }

    for a in getattr(chart_data, "aspects", None) or []:
        ad = a.model_dump() if hasattr(a, "model_dump") else dict(a)
        chart["aspects"].append({
            "p1": _canon_point(ad.get("p1_name")),
            "p2": _canon_point(ad.get("p2_name")),
            "aspect": _canon_aspect(ad.get("aspect")),
            "orbit": round(float(ad.get("orbit") or 0), 2),
        })
    return chart


def natal_chart(birth_name: str, date_str: str, time_str: str | None, city: str) -> dict:
    """Полный расчёт натальной карты. time_str=None -> время неизвестно (12:00, дома не считаем)."""
    year, month, day = (int(x) for x in date_str.split("-"))
    time_known = bool(time_str)
    if time_str:
        hour, minute = (int(x) for x in time_str.split(":")[:2])
    else:
        hour, minute = 12, 0
    lat, lng, tz = resolve_location(city)
    subject = make_subject(birth_name, year, month, day, hour, minute, lat, lng, tz)
    _, CDF, _ = _kery()
    chart_data = CDF.create_natal_chart_data(subject)
    chart = build_chart(subject, chart_data, time_known=time_known)
    return {
        "chart": chart,
        "chart_data": chart_data,
        "subject": subject,
        "location": {"lat": lat, "lng": lng, "tz": tz, "city": city},
    }


def subject_from_chart(birth_name: str, chart: dict, lat: float, lng: float, tz: str,
                       year: int, month: int, day: int, hour: int, minute: int):
    return make_subject(birth_name, year, month, day, hour, minute, lat, lng, tz)


# --------------------------------------------------------------------------- SVG

SVG_REPLACEMENTS = {
    "Birth Chart": "Натальная карта", "Natal Chart": "Натальная карта",
    "Synastry Chart": "Синастрия", "Transit Chart": "Транзиты",
    "Location": "Место", "Elements": "Стихии", "Qualities": "Качества",
    "Lunar phase": "Лунная фаза", "Zodiac": "Зодиак", "Dominant": "Доминанта",
    "Perspective": "Перспектива", "Apparent Geocentric": "Геоцентрическая",
    "Tropical": "Тропический", "Placidus": "Плацидус",
    "Fire": "Огонь", "Earth": "Земля", "Air": "Воздух", "Water": "Вода",
    "Cardinal": "Кардинальные", "Fixed": "Фиксированные", "Mutable": "Мутабельные",
    "Sun": "Солнце", "Moon": "Луна", "Mercury": "Меркурий", "Venus": "Венера",
    "Mars": "Марс", "Jupiter": "Юпитер", "Saturn": "Сатурн", "Uranus": "Уран",
    "Neptune": "Нептун", "Pluto": "Плутон", "Chiron": "Хирон",
    "Mean Node": "Средний узел", "True Node": "Истинный узел", "Lilith": "Лилит",
    "Ascendant": "Асцендент", "Descendant": "Десцендент",
    "Midheaven": "Середина неба", "Imum Coeli": "Глубина неба",
    "Aries": "Овен", "Taurus": "Телец", "Gemini": "Близнецы", "Cancer": "Рак",
    "Leo": "Лев", "Virgo": "Дева", "Libra": "Весы", "Scorpio": "Скорпион",
    "Sagittarius": "Стрелец", "Capricorn": "Козерог", "Aquarius": "Водолей", "Pisces": "Рыбы",
    "Ari": "Овен", "Tau": "Телец", "Gem": "Близнецы", "Can": "Рак", "Vir": "Дева",
    "Lib": "Весы", "Sco": "Скорпион", "Sag": "Стрелец", "Cap": "Козерог",
    "Aqu": "Водолей", "Pis": "Рыбы",
    "Conjunction": "Соединение", "Opposition": "Оппозиция", "Trine": "Тригон",
    "Square": "Квадрат", "Sextile": "Секстиль", "Quincunx": "Квинконс",
}


def translate_svg(svg: str) -> str:
    svg = re.sub(r"<\?xml[^>]*\?>", "", svg)
    svg = re.sub(r"<!DOCTYPE[^>]*>", "", svg)
    for en in sorted(SVG_REPLACEMENTS, key=len, reverse=True):
        svg = re.sub(r"\b" + re.escape(en) + r"\b", SVG_REPLACEMENTS[en], svg)
    svg = re.sub(r'(<svg[^>]*?)\s+width="[^"]*"', r"\1", svg, count=1)
    svg = re.sub(r'(<svg[^>]*?)\s+height="[^"]*"', r"\1", svg, count=1)
    return svg


def render_svg(chart_data, theme: str = "classic", style: str = "modern",
               grid_type: str = "list", grid_only: bool = False) -> str:
    """SVG карты. theme: classic|dark; style: modern|classic; grid_type: list|table."""
    _, _, ChartDrawer = _kery()
    kwargs = {"chart_data": chart_data, "theme": theme,
              "double_chart_aspect_grid_type": grid_type, "chart_language": "RU"}
    try:
        drawer = ChartDrawer(**kwargs)
    except (TypeError, ValueError):
        kwargs.pop("double_chart_aspect_grid_type", None)
        try:
            drawer = ChartDrawer(**kwargs)
        except (TypeError, ValueError):
            drawer = ChartDrawer(chart_data=chart_data)

    with tempfile.TemporaryDirectory() as tmp:
        if grid_only:
            drawer.save_aspect_grid_only_svg_file(output_path=tmp, filename="grid")
        else:
            try:
                drawer.save_svg(output_path=tmp, filename="chart", style=style)
            except TypeError:
                drawer.save_svg(output_path=tmp, filename="chart")
        svgs = list(Path(tmp).glob("*.svg"))
        if not svgs:
            raise RuntimeError("Kerykeion не создал SVG")
        path = max(svgs, key=lambda p: p.stat().st_size)
        return translate_svg(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- Транзиты (окна)

_PLANET_IDS = {"sun": 0, "moon": 1, "mercury": 2, "venus": 3, "mars": 4,
               "jupiter": 5, "saturn": 6, "uranus": 7, "neptune": 8, "pluto": 9}

ASPECT_ANGLE = {"conjunction": 0.0, "opposition": 180.0, "square": 90.0,
                "trine": 120.0, "sextile": 60.0}

HARD_ASPECTS = {"conjunction", "square", "opposition"}


def _jd(dt: datetime) -> float:
    return _swe.julday(dt.year, dt.month, dt.day, dt.hour + dt.minute / 60.0)


def _longitude(planet: str, dt: datetime) -> float:
    return float(_swe.calc_ut(_jd(dt), _PLANET_IDS[planet])[0][0])


def _orb_at(planet: str, target_abs: float, aspect: str, dt: datetime) -> float:
    return angular_diff(_longitude(planet, dt), target_abs) - ASPECT_ANGLE[aspect]


def _find_window(planet: str, target_abs: float, aspect: str, when: datetime, orb: float,
                 max_back_days: int, max_fwd_days: int, step_hours: int = 24) -> dict | None:
    """Определяет, попадает ли аспект в орб в момент when, и границы окна."""
    o0 = _orb_at(planet, target_abs, aspect, when)
    if abs(o0) > orb:
        return None
    step = timedelta(hours=step_hours)

    def edge(direction: int, max_days: int):
        t_inside = when
        t = when
        for _ in range(0, int(max_days * 24 / step_hours) + 1):
            t2 = t + step * direction
            if abs(_orb_at(planet, target_abs, aspect, t2)) > orb:
                # бисекция между t_inside (в орбе) и t2 (вне орбы)
                lo, hi = t_inside, t2
                for _ in range(12):
                    mid = lo + (hi - lo) / 2
                    if abs(_orb_at(planet, target_abs, aspect, mid)) <= orb:
                        lo = mid
                    else:
                        hi = mid
                return lo
            t_inside = t2
            t = t2
        return None

    start = edge(-1, max_back_days) or (when - timedelta(days=max_back_days))
    end = edge(+1, max_fwd_days) or (when + timedelta(days=max_fwd_days))

    # точная дата — минимум |орб| внутри окна (грубый поиск + уточнение)
    exact = None
    span = (end - start).total_seconds()
    if span > 0:
        steps = min(400, max(24, int(span / 3600 / 12)))
        best_t, best_v = None, 1e9
        for i in range(steps + 1):
            t = start + (end - start) * (i / steps)
            v = abs(_orb_at(planet, target_abs, aspect, t))
            if v < best_v:
                best_t, best_v = t, v
        step_td = timedelta(seconds=span / steps)
        for _ in range(18):
            for cand in (best_t - step_td, best_t + step_td):
                v = abs(_orb_at(planet, target_abs, aspect, cand))
                if v < best_v:
                    best_t, best_v = cand, v
            step_td = step_td / 2
        exact = best_t
    return {"start": start.isoformat(timespec="minutes"), "end": end.isoformat(timespec="minutes"),
            "exact": exact.isoformat(timespec="minutes") if exact else None,
            "orb": round(abs(o0), 2)}


def _transit_step(planet: str) -> int:
    return 24 if planet in ("jupiter", "saturn", "uranus", "neptune", "pluto") else 6


def active_transits(chart: dict, when: datetime | None = None, settings: dict | None = None,
                    include_fast: bool | None = None) -> dict:
    """Активные транзиты к натальной карте на дату when (UTC)."""
    from .settings_service import get_settings

    s = settings or get_settings()
    cfg = s.get("transits", {})
    orb = float(cfg.get("orb", 3.0))
    aspects = [a for a in cfg.get("aspects", []) if a in ASPECT_ANGLE]
    planets = list(cfg.get("slow_planets", []))
    if include_fast or (include_fast is None and cfg.get("use_fast_in_bot")):
        planets += list(cfg.get("fast_planets", []))
    when = when or datetime.now(timezone.utc)
    time_known = bool(chart.get("time_known", True))
    slow_back = int(cfg.get("window_days_back", 180))
    slow_fwd = int(cfg.get("window_days_forward", 540))

    targets: list[tuple[str, float, int | None]] = []
    for key, p in (chart.get("planets") or {}).items():
        if key in ("chiron", "mean_node", "true_node", "lilith"):
            continue
        targets.append((key, float(p["abs_pos"]), p.get("house")))
    if time_known and chart.get("asc"):
        targets.append(("asc", float(chart["asc"]["abs_pos"]), 1))
    if time_known and chart.get("mc"):
        targets.append(("mc", float(chart["mc"]["abs_pos"]), 10))

    out = []
    for pl in planets:
        if pl not in _PLANET_IDS:
            continue
        step = _transit_step(pl)
        back = slow_back if step == 24 else 4
        fwd = slow_fwd if step == 24 else 14
        # предохранитель: для быстрых планет окна короткие
        if pl in ("sun", "mercury", "venus"):
            back, fwd = 6, 6
        if pl == "moon":
            back, fwd = 1, 1
        for tkey, tabs, thouse in targets:
            for asp in aspects:
                w = _find_window(pl, tabs, asp, when, orb, back, fwd, step_hours=step)
                if not w:
                    continue
                hard = asp in HARD_ASPECTS
                out.append({
                    "planet": pl, "planet_ru": PLANET_RU.get(pl, pl),
                    "aspect": asp, "aspect_ru": ASPECT_RU.get(asp, asp),
                    "target": tkey, "target_ru": PLANET_RU.get(tkey, tkey),
                    "target_house": thouse,
                    "hard": hard,
                    "orb": w["orb"], "start": w["start"], "end": w["end"], "exact": w["exact"],
                    "points": (3 if hard and w["orb"] <= 2 else 2 if hard else 1),
                    "when": when.isoformat(timespec="minutes"),
                })
    out.sort(key=lambda x: (-x["points"], x["orb"]))
    hard_count = sum(1 for x in out if x["hard"])
    return {"when": when.isoformat(timespec="minutes"), "orb": orb, "items": out,
            "hard_count": hard_count, "total": len(out)}


def rushy_short(transits: dict, limit: int = 6) -> list[dict]:
    return transits.get("items", [])[:limit]


# --------------------------------------------------------------------------- Синастрия

def synastry_chart(subject_a, subject_b):
    _, CDF, _ = _kery()
    data = CDF.create_synastry_chart_data(subject_a, subject_b)
    aspects = []
    try:
        for a in getattr(data, "aspects", None) or []:
            ad = a.model_dump() if hasattr(a, "model_dump") else dict(a)
            aspects.append({
                "p1": _canon_point(ad.get("p1_name")), "p2": _canon_point(ad.get("p2_name")),
                "aspect": _canon_aspect(ad.get("aspect")),
                "orbit": round(float(ad.get("orbit") or 0), 2),
                "owner1": ad.get("p1_owner"), "owner2": ad.get("p2_owner"),
            })
    except Exception:
        pass
    return {"chart_data": data, "aspects": aspects}


def transit_chart(subject_natal, when: datetime):
    _, CDF, _ = _kery()
    Y, _, _ = _kery()
    transit_subject = Y.from_birth_data(
        "Transit", when.year, when.month, when.day, when.hour, when.minute,
        lat=float(getattr(subject_natal, "lat", 55.75)), lng=float(getattr(subject_natal, "lng", 37.62)),
        tz_str="UTC", online=False,
    )
    data = CDF.create_transit_chart_data(subject_natal, transit_subject)
    return data


SIGN_NAMES = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra",
              "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]


def sky_weather(when: datetime | None = None, planets: tuple = ("jupiter", "saturn", "uranus", "neptune", "pluto")) -> list[dict]:
    """Положение медленных планет в небе на дату (знак + градус + ретро)."""
    when = when or datetime.now(timezone.utc)
    out = []
    for pl in planets:
        lon = _longitude(pl, when)
        lon2 = _longitude(pl, when + timedelta(days=2))
        retro = (lon2 - lon) % 360 > 180
        sign = SIGN_NAMES[int(lon // 30)]
        out.append({"planet": pl, "planet_ru": PLANET_RU.get(pl, pl), "sign": sign,
                    "sign_ru": SIGN_RU[sign], "degree": round(lon % 30, 1), "retrograde": retro})
    return out
