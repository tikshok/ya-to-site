import json
import os
import re
import tempfile
import traceback
from hashlib import md5
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

app = FastAPI(title="Я-ТО — Натальная карта")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_LOC_CACHE: dict[str, tuple[float, float, str]] = {}
_INTERP_CACHE: dict[str, str] = {}


class BirthRequest(BaseModel):
    name: str = "Гость"
    city: str
    date: str
    time: str
    interpret: bool = True


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/")
def index():
    index_file = STATIC_DIR / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    return JSONResponse(status_code=500, content={"detail": f"Файл не найден: {index_file}"})


def resolve_location(city: str):
    key = city.strip().lower()
    if key in _LOC_CACHE:
        return _LOC_CACHE[key]

    from geopy.geocoders import Nominatim
    from timezonefinder import TimezoneFinder

    geolocator = Nominatim(user_agent="ya-to-site-astrology/1.0", timeout=10)
    location = geolocator.geocode(city, language="ru")
    if not location:
        raise HTTPException(status_code=400, detail=f"Город не найден: {city}")

    lat = float(location.latitude)
    lng = float(location.longitude)
    tf = TimezoneFinder()
    tz_str = tf.timezone_at(lat=lat, lng=lng)
    if not tz_str:
        raise HTTPException(status_code=400, detail="Не удалось определить часовой пояс")

    result = (lat, lng, tz_str)
    _LOC_CACHE[key] = result
    return result


def import_kerykeion():
    try:
        from kerykeion import AstrologicalSubjectFactory, ChartDataFactory, ChartDrawer
        return AstrologicalSubjectFactory, ChartDataFactory, ChartDrawer
    except Exception as e:
        raise RuntimeError(f"Ошибка импорта Kerykeion: {e}\n{traceback.format_exc()}")


def make_subject(AstrologicalSubjectFactory, **kwargs):
    try:
        return AstrologicalSubjectFactory.from_birth_data(chart_language="RU", **kwargs)
    except (TypeError, ValueError, KeyError):
        return AstrologicalSubjectFactory.from_birth_data(**kwargs)


SVG_REPLACEMENTS = {
    "Birth Chart": "Натальная карта",
    "Natal Chart": "Натальная карта",
    "Location": "Место",
    "Elements": "Стихии",
    "Qualities": "Качества",
    "Lunar phase": "Лунная фаза",
    "Zodiac": "Зодиак",
    "Dominant": "Доминанта",
    "Perspective": "Перспектива",
    "Apparent Geocentric": "Видимая геоцентрическая",
    "Tropical": "Тропический",
    "Placidus": "Плацидус",
    "Fire": "Огонь",
    "Earth": "Земля",
    "Air": "Воздух",
    "Water": "Вода",
    "Cardinal": "Кардинальные",
    "Fixed": "Фиксированные",
    "Mutable": "Мутабельные",
    "Sun": "Солнце",
    "Moon": "Луна",
    "Mercury": "Меркурий",
    "Venus": "Венера",
    "Mars": "Марс",
    "Jupiter": "Юпитер",
    "Saturn": "Сатурн",
    "Uranus": "Уран",
    "Neptune": "Нептун",
    "Pluto": "Плутон",
    "Chiron": "Хирон",
    "Mean Node": "Средний узел",
    "True Node": "Истинный узел",
    "Lilith": "Лилит",
    "Ascendant": "Асцендент",
    "Descendant": "Десцендент",
    "Midheaven": "Середина неба",
    "Imum Coeli": "Глубина неба",
    "Aries": "Овен", "Taurus": "Телец", "Gemini": "Близнецы", "Cancer": "Рак",
    "Leo": "Лев", "Virgo": "Дева", "Libra": "Весы", "Scorpio": "Скорпион",
    "Sagittarius": "Стрелец", "Capricorn": "Козерог", "Aquarius": "Водолей", "Pisces": "Рыбы",
    "Ari": "Овен", "Tau": "Телец", "Gem": "Близнецы", "Can": "Рак",
    "Vir": "Дева", "Lib": "Весы", "Sco": "Скорпион", "Sag": "Стрелец",
    "Cap": "Козерог", "Aqu": "Водолей", "Pis": "Рыбы",
    "Conjunction": "Соединение",
    "Opposition": "Оппозиция",
    "Trine": "Тригон",
    "Square": "Квадрат",
    "Sextile": "Секстиль",
    "Quincunx": "Квинконс",
    "Semi-sextile": "Полусекстиль",
    "Semi-square": "Полуквадрат",
    "Sesquiquadrate": "Полутораквадрат",
    "Sesqui-quadrate": "Полутораквадрат",
}


def translate_svg(svg: str) -> str:
    svg = re.sub(r"<\?xml[^>]*\?>", "", svg)
    svg = re.sub(r"<!DOCTYPE[^>]*>", "", svg)
    for en in sorted(SVG_REPLACEMENTS, key=len, reverse=True):
        ru = SVG_REPLACEMENTS[en]
        svg = re.sub(r"\b" + re.escape(en) + r"\b", ru, svg)
    svg = re.sub(r'(<svg[^>]*?)\s+width="[^"]*"', r"\1", svg, count=1)
    svg = re.sub(r'(<svg[^>]*?)\s+height="[^"]*"', r"\1", svg, count=1)
    return svg


def build_chart_svg(ChartDrawer, chart_data) -> str:
    try:
        drawer = ChartDrawer(chart_data=chart_data, theme="classic")
    except (TypeError, ValueError):
        drawer = ChartDrawer(chart_data=chart_data)

    with tempfile.TemporaryDirectory() as tmpdir:
        drawer.save_svg(output_path=tmpdir, filename="natal")
        svgs = list(Path(tmpdir).glob("*.svg"))
        if not svgs:
            raise RuntimeError("Kerykeion не создал SVG")
        svg_path = max(svgs, key=lambda p: p.stat().st_size)
        return translate_svg(svg_path.read_text(encoding="utf-8"))


def normalize_chart(subject, chart_data) -> dict:
    data = subject.model_dump()

    planet_keys = (
        "sun", "moon", "mercury", "venus", "mars", "jupiter",
        "saturn", "uranus", "neptune", "pluto", "chiron",
        "mean_node", "true_node", "lilith",
    )
    planets = []
    for key in planet_keys:
        p = data.get(key)
        if isinstance(p, dict):
            planets.append({
                "name": p.get("name", key),
                "sign": p.get("sign", ""),
                "position": round(float(p.get("position", 0)), 2),
                "house": p.get("house", ""),
                "retrograde": bool(p.get("retrograde", False)),
            })

    house_keys = (
        "first_house", "second_house", "third_house", "fourth_house",
        "fifth_house", "sixth_house", "seventh_house", "eighth_house",
        "ninth_house", "tenth_house", "eleventh_house", "twelfth_house",
    )
    houses = []
    for i, key in enumerate(house_keys, start=1):
        h = data.get(key)
        if isinstance(h, dict):
            houses.append({
                "number": i,
                "name": h.get("name", key),
                "sign": h.get("sign", ""),
                "position": round(float(h.get("position", 0)), 2),
            })

    aspects = []
    raw_aspects = getattr(chart_data, "aspects", None)
    if raw_aspects is None and isinstance(chart_data, dict):
        raw_aspects = chart_data.get("aspects", [])
    for a in raw_aspects or []:
        try:
            a_dict = a.model_dump() if hasattr(a, "model_dump") else (a if isinstance(a, dict) else vars(a))
        except Exception:
            continue
        p1 = a_dict.get("p1_name") or a_dict.get("p1") or a_dict.get("planet1")
        p2 = a_dict.get("p2_name") or a_dict.get("p2") or a_dict.get("planet2")
        aspect = a_dict.get("aspect") or a_dict.get("name") or a_dict.get("type")
        orbit = a_dict.get("orbit")
        try:
            orbit_val = round(float(orbit), 2) if orbit is not None else None
        except Exception:
            orbit_val = None
        aspects.append({
            "p1": str(p1) if p1 is not None else "",
            "p2": str(p2) if p2 is not None else "",
            "aspect": str(aspect) if aspect is not None else "",
            "orbit": orbit_val,
        })

    return {"planets": planets, "houses": houses, "aspects": aspects}


def interpret_with_llm(chart: dict, enabled: bool = True) -> str:
    if not enabled:
        return "ИИ-интерпретация отключена. Поставьте галочку «ИИ-интерпретация», чтобы получить текстовый разбор."

    api_key = os.getenv("AI_API_KEY")
    base_url = os.getenv("AI_BASE_URL")
    model = os.getenv("AI_MODEL", "timeweb/deepseek-v4.1-flash")
    if not api_key or not base_url:
        return "Интерпретация недоступна: не настроены AI_API_KEY / AI_BASE_URL."

    compact = {
        "planets": [{k: p.get(k) for k in ("name", "sign", "position", "house", "retrograde")} for p in chart.get("planets", [])],
        "houses": [{k: h.get(k) for k in ("number", "sign", "position")} for h in chart.get("houses", [])],
        "aspects": chart.get("aspects", [])[:60],
    }
    payload_str = json.dumps(compact, ensure_ascii=False, sort_keys=True)
    cache_key = md5(payload_str.encode("utf-8")).hexdigest()
    if cache_key in _INTERP_CACHE:
        return _INTERP_CACHE[cache_key]

    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=90.0, max_retries=1)

    system_prompt = (
        "Ты профессиональный астролог и психолог. Пиши на русском языке, "
        "структурированно, без воды и мистического пафоса. "
        "ВАЖНО: не вычисляй положение планет и дома самостоятельно — используй ТОЛЬКО переданные данные. "
        "Структура: 1) Краткий портрет; 2) Сильные стороны; 3) Эмоции и отношения; "
        "4) Предназначение и циклы; 5) Ключевые аспекты; 6) Практические рекомендации. "
        "Обычный текст с абзацами, без Markdown-таблиц. До 500 слов."
    )
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Рассчитанные данные натальной карты (JSON):\n{payload_str}"},
        ],
        temperature=0.7,
        max_tokens=900,
    )
    text = response.choices[0].message.content
    _INTERP_CACHE[cache_key] = text
    return text


@app.post("/api/natal")
def natal(data: BirthRequest):
    try:
        year, month, day = map(int, data.date.split("-"))
        hour, minute = map(int, data.time.split(":"))
    except Exception:
        raise HTTPException(status_code=400, detail="Неверный формат даты или времени")

    try:
        lat, lng, tz_str = resolve_location(data.city)
        AstrologicalSubjectFactory, ChartDataFactory, ChartDrawer = import_kerykeion()
        subject = make_subject(
            AstrologicalSubjectFactory,
            name=data.name, year=year, month=month, day=day,
            hour=hour, minute=minute, lat=lat, lng=lng, tz_str=tz_str, online=False,
        )
        chart_data = ChartDataFactory.create_natal_chart_data(subject)
        chart = normalize_chart(subject, chart_data)
        svg = build_chart_svg(ChartDrawer, chart_data)

        try:
            interpretation = interpret_with_llm(chart, enabled=data.interpret)
        except Exception as e:
            interpretation = f"Карта рассчитана, но ИИ вернул ошибку: {e}"

        return {
            "svg": svg,
            "chart": chart,
            "interpretation": interpretation,
            "location": {"lat": round(lat, 4), "lng": round(lng, 4), "tz": tz_str},
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{e}\n{traceback.format_exc()}")
