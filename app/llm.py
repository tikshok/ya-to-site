"""LLM-слой: промпты из админки, вызов Timeweb AI (OpenAI-совместимый), учёт токенов и стоимости."""
from __future__ import annotations

import json
from datetime import datetime

from . import config
from .db import Scan
from .settings_service import get_settings


def _client():
    from openai import OpenAI
    return OpenAI(api_key=config.AI_API_KEY, base_url=config.AI_BASE_URL,
                  timeout=90.0, max_retries=1)


def _price(settings: dict, prompt_tokens: int, completion_tokens: int) -> float:
    llm = settings.get("llm", {})
    pin = float(llm.get("price_in_per_1k", 0.0)) / 1000
    pout = float(llm.get("price_out_per_1k", 0.0)) / 1000
    return round(prompt_tokens * pin + completion_tokens * pout, 4)


def generate(prompt_key: str, payload: dict | str, db=None, kind: str = "natal",
             user_id: int | None = None, model_key: str = "model",
             max_tokens_key: str = "max_tokens_bot", settings: dict | None = None) -> dict:
    """Вызывает LLM с промптом из settings["prompts"][prompt_key] и пишет скан в БД."""
    s = settings or get_settings(db)
    prompts = s.get("prompts", {})
    llm = s.get("llm", {})
    system_prompt = prompts.get(prompt_key)
    if not system_prompt:
        raise ValueError(f"Промпт {prompt_key} не задан в настройках")
    model = llm.get(model_key) or config.AI_MODEL
    max_tokens = int(llm.get(max_tokens_key, 300))
    temperature = float(llm.get("temperature", 0.7))

    payload_str = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, sort_keys=True)
    result = {"text": "", "prompt_tokens": 0, "completion_tokens": 0, "cost_rub": 0.0, "model": model}

    if not config.AI_API_KEY:
        result["text"] = "ИИ недоступен: не задан AI_API_KEY."
        return result

    try:
        resp = _client().chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Данные (JSON):\n{payload_str}"},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        result["text"] = (resp.choices[0].message.content or "").strip()
        usage = getattr(resp, "usage", None)
        if usage:
            result["prompt_tokens"] = int(getattr(usage, "prompt_tokens", 0) or 0)
            result["completion_tokens"] = int(getattr(usage, "completion_tokens", 0) or 0)
        result["cost_rub"] = _price(s, result["prompt_tokens"], result["completion_tokens"])
    except Exception as e:  # noqa: BLE001
        result["text"] = f"ИИ вернул ошибку: {e}"

    if db is not None:
        try:
            db.add(Scan(
                user_id=user_id, kind=kind, prompt_key=prompt_key, model=model,
                payload_json=payload_str[:20000], result_text=result["text"],
                prompt_tokens=result["prompt_tokens"],
                completion_tokens=result["completion_tokens"],
                cost_rub=result["cost_rub"],
            ))
            db.commit()
        except Exception:
            db.rollback()
    return result


# --------------------------------------------------------------------------- компактные payload'ы

def compact_natal(chart: dict, score: dict | None = None, extra: dict | None = None,
                  with_score: bool = True) -> dict:
    planets = {}
    for k, p in (chart.get("planets") or {}).items():
        if k in ("chiron", "mean_node", "true_node", "lilith"):
            continue
        planets[k] = {"sign": p.get("sign"), "deg": p.get("degree"),
                      "house": p.get("house"), "retro": p.get("retrograde")}
    houses = [{"n": h["number"], "sign": h["sign"], "deg": h["degree"]} for h in chart.get("houses", [])]
    out = {
        "planets": planets,
        "asc": chart.get("asc"), "mc": chart.get("mc"),
        "houses": houses,
        "aspects": [{"a": a["p1"], "b": a["p2"], "t": a["aspect"], "orb": a["orbit"]}
                    for a in chart.get("aspects", []) if a["aspect"] in
                    ("conjunction", "opposition", "square", "trine", "sextile")][:60],
        "time_known": chart.get("time_known", True),
    }
    if with_score and score:
        out["index"] = {
            "contour_a_stability": score.get("a"),
            "contour_b_pressure": score.get("b"),
            "ratio_tag": (score.get("ratio") or {}).get("tag"),
            "format": score.get("line"),
            "pythagoras_ones": (score.get("pythagoras") or {}).get("ones"),
            "early_degrees": {k: [f"{x['planet']} {x['degree']}°" for x in v]
                              for k, v in (score.get("flags", {}).get("early") or {}).items() if v},
        }
    if extra:
        out["extra"] = extra
    return out


def compact_transits(transits: dict, limit: int = 14) -> dict:
    items = []
    for t in transits.get("items", [])[:limit]:
        items.append({
            "planet": t["planet"], "aspect": t["aspect"], "to": t["target"],
            "to_house": t.get("target_house"), "orb": t["orb"],
            "active_from": (t.get("start") or "")[:10], "active_to": (t.get("end") or "")[:10],
            "exact": (t.get("exact") or "")[:10],
        })
    return {"date": (transits.get("when") or "")[:10], "orb": transits.get("orb"), "transits": items}
