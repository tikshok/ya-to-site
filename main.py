import os
import re
import tempfile
import traceback
from pathlib import Path
from hashlib import md5

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

app = FastAPI(title="ya-to.site")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Простой кэш интерпретаций в памяти процесса (экономит токены LLM)
_INTERP_CACHE: dict[str, str] = {}


class BirthRequest(BaseModel):
    name: str = "Гость"
    city: str
    date: str
    time: str


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/")
def index():
    index_file = STATIC_DIR / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    return JSONResponse(
        status_code=500,
        content={"detail": f"Файл не найден: {index_file}"},
    )


def resolve_location(city: str):
    from geopy.geocoders import Nominatim
    from timezonefinder import TimezoneFinder

    geolocator = Nominatim(user_agent="ya-to-site")
    location = geolocator.geocode(city, language="ru")
    if not location:
        raise HTTPException(status_code=400, detail="Город не найден")

    lat = location.latitude
    lng = location.longitude
    tf = TimezoneFinder()
    tz_str = tf.timezone_at(lat=lat, lng=lng)
    if not tz_str:
        raise HTTPException(status_code=400, detail="Не удалось определить часовой пояс")
    return lat, lng, tz_str


def import_kerykeion():
    try:
        from kerykeion import AstrologicalSubjectFactory, ChartDataFactory, ChartDrawer
        return AstrologicalSubjectFactory, ChartDataFactory, ChartDrawer
    except Exception as e:
        raise RuntimeError(f"Ошибка импорта Kerykeion: {e}\n{traceback.format_exc()}")


def make_subject(AstrologicalSubjectFactory, **kwargs):
    """Создаёт subject с русским языком карты; если версия Kerykeion не принимает chart_language — откатывается."""
    try:
        return AstrologicalSubjectFactory.from_birth_data(chart_language="RU", **kwargs)
    except TypeError:
        return AstrologicalSubjectFactory.from_birth_data(**kwargs)


def translate_svg(svg: str) -> str:
    """Допереводит оставшиеся английские подписи внутри SVG и делает его адаптивным по ширине."""
    replacements = {
        "Birth Chart": "Натальная карта",
        "Natal Chart": "Натальная карта",
        "Location": "Место",
        "Elements": "Стихии",
        "Qualities": "Качества",
        "Fire": "Огонь",
        "Earth": "Земля",
        "Air": "Воздух",
        "Water": "Вода",
        "Cardinal": "Кардинальные",
        "Fixed": "Фиксированные",
        "Mutable": "Мутабельные",
        "Planets": "Планеты",
        "Houses": "Дома",
        "Aspects": "Аспекты",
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
        "Aries": "Овен",
        "Taurus": "Телец",
        "Gemini": "Близнецы",
        "Cancer": "Рак",
        "Leo": "Лев",
        "Virgo": "Дева",
        "Libra": "Весы",
        "Scorpio": "Скорпион",
        "Sagittarius": "Стрелец",
        "Capricorn": "Козерог",
        "Aquarius": "Водолей",
        "Pisces": "Рыбы",
    }
    for en, ru in replacements.items():
        svg = svg.replace(en, ru)

    # Убираем фиксированные width/height у корневого <svg>, чтобы CSS мог растянуть карту
    svg = re.sub(r'(<svg[^>]*?)\s+width="[^"]*"', r'\1', svg, count=1)
    svg = re.sub(r'(<svg[^>]*?)\s+height="[^"]*"', r'\1', svg, count=1)
    return svg


def build_chart_svg(ChartDrawer, chart_data) -> str:
    try:
        drawer = ChartDrawer(chart_data=chart_data, theme="classic")
    except TypeError:
        drawer = ChartDrawer(chart_data=chart_data)

    with tempfile.TemporaryDirectory() as tmpdir:
        drawer.save_svg(output_path=tmpdir, filename="natal")
        svgs = list(Path(tmpdir).glob("*.svg"))
        if not svgs:
            raise RuntimeError("Kerykeion не создал SVG")
        svg_text = svgs[0].read_text(encoding="utf-8")
        return translate_svg(svg_text)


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
                "retrograde": p.get("retrograde", False),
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
    for a in getattr(chart_data, "aspects", []) or []:
        a_dict = a.model_dump() if hasattr(a, "model_dump") else dict(a)
        aspects.append({
            "p1": a_dict.get("p1_name") or a_dict.get("p1"),
            "p2": a_dict.get("p2_name") or a_dict.get("p2"),
            "aspect": a_dict.get("aspect") or a_dict.get("name"),
            "orbit": round(float(a_dict.get("orbit", 0)), 2),
        })

    return {"planets": planets, "houses": houses, "aspects": aspects}


def interpret_with_llm(chart_json: dict) -> str:
    api_key = os.getenv("AI_API_KEY")
    base_url = os.getenv("AI_BASE_URL")
    model = os.getenv("AI_MODEL", "timeweb/deepseek-v4.1-flash")

    if not api_key or not base_url:
        return "Интерпретация недоступна: не настроены AI_API_KEY / AI_BASE_URL."

    # Ключ кэша по содержимому карты — одинаковые данные не тратят токены повторно
    cache_key = md5(str(sorted(chart_json.items())).encode("utf-8")).hexdigest()
    if cache_key in _INTERP_CACHE:
        return _INTERP_CACHE[cache_key]

    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url=base_url)

    system_prompt = (
        "Ты профессиональный астролог и психолог. Пиши на русском языке, "
        "структурированно, без воды и мистического пафоса. "
        "ВАЖНО: не вычисляй положение планет и дома самостоятельно. "
        "Используй ТОЛЬКО переданные ниже рассчитанные данные. "
        "Разбери: сильные стороны, предназначение, эмоциональные циклы, "
        "ключевые аспекты и практические рекомендации. Объём — до 600 слов."
    )
    user_prompt = f"Рассчитанные данные натальной карты (JSON):\n{chart_json}"

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.7,
        max_tokens=1000,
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
            name=data.name,
            year=year, month=month, day=day,
            hour=hour, minute=minute,
            lat=lat, lng=lng, tz_str=tz_str,
            online=False,
        )
        chart_data = ChartDataFactory.create_natal_chart_data(subject)
        chart = normalize_chart(subject, chart_data)
        svg = build_chart_svg(ChartDrawer, chart_data)

        try:
            interpretation = interpret_with_llm(chart)
        except Exception as e:
            interpretation = f"Карта рассчитана, но LLM вернула ошибку: {e}"

        return {
            "svg": svg,
            "chart": chart,
            "interpretation": interpretation,
            "location": {"lat": lat, "lng": lng, "tz": tz_str},
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"{e}\n{traceback.format_exc()}",
        )
