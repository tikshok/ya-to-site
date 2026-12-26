import os
import tempfile
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from geopy.geocoders import Nominatim
from timezonefinder import TimezoneFinder
from openai import OpenAI

from kerykeion import AstrologicalSubjectFactory
from kerykeion.chart_data_factory import ChartDataFactory
from kerykeion.charts.chart_drawer import ChartDrawer

app = FastAPI(title="ya-to.site")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class BirthRequest(BaseModel):
    name: str = "Гость"
    city: str
    date: str        # формат YYYY-MM-DD
    time: str        # формат HH:MM


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


def resolve_location(city: str):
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


def build_chart_svg(subject) -> str:
    chart_data = ChartDataFactory.create_natal_chart_data(subject)
    drawer = ChartDrawer(chart_data=chart_data)

    with tempfile.TemporaryDirectory() as tmpdir:
        drawer.save_svg(output_path=tmpdir, filename="natal")
        svg_path = Path(tmpdir) / "natal.svg"
        if not svg_path.exists():
            raise RuntimeError("Kerykeion не создал SVG")
        return svg_path.read_text(encoding="utf-8")


def interpret_with_llm(chart_json: dict) -> str:
    api_key = os.getenv("AI_API_KEY")
    base_url = os.getenv("AI_BASE_URL")
    model = os.getenv("AI_MODEL", "deepseek-v4.1-flash")

    if not api_key or not base_url:
        return "Интерпретация недоступна: не настроены AI_API_KEY / AI_BASE_URL."

    client = OpenAI(api_key=api_key, base_url=base_url)

    system_prompt = (
        "Ты профессиональный астролог и психолог. Пиши на русском языке, "
        "структурированно, без воды и без мистического пафоса. "
        "ВАЖНО: не вычисляй положение планет и дома самостоятельно. "
        "Используй ТОЛЬКО переданные ниже рассчитанные данные. "
        "Разбери: сильные стороны, предназначение, эмоциональные циклы, "
        "ключевые аспекты и практические рекомендации."
    )

    user_prompt = (
        "Рассчитанные данные натальной карты (JSON):\n"
        f"{chart_json}"
    )

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.7,
    )
    return response.choices[0].message.content


@app.post("/api/natal")
def natal(data: BirthRequest):
    try:
        year, month, day = map(int, data.date.split("-"))
        hour, minute = map(int, data.time.split(":"))
    except Exception:
        raise HTTPException(status_code=400, detail="Неверный формат даты или времени")

    lat, lng, tz_str = resolve_location(data.city)

    try:
        subject = AstrologicalSubjectFactory.from_birth_data(
            name=data.name,
            year=year,
            month=month,
            day=day,
            hour=hour,
            minute=minute,
            lat=lat,
            lng=lng,
            tz_str=tz_str,
            online=False,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка расчёта карты: {e}")

    chart_json = subject.model_dump()
    svg = build_chart_svg(subject)

    try:
        interpretation = interpret_with_llm(chart_json)
    except Exception as e:
        interpretation = f"Карта рассчитана, но LLM вернула ошибку: {e}"

    return {
        "svg": svg,
        "chart": chart_json,
        "interpretation": interpretation,
        "location": {"lat": lat, "lng": lng, "tz": tz_str},
    }