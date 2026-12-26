import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.scoring import pythagoras, compute_index, pythagoras_points
from app.settings_defaults import DEFAULTS


def _chart(**kw):
    base = {
        "time_known": True,
        "planets": {
            "sun": {"sign": "Leo", "degree": 10.0, "abs_pos": 130.0, "house": 1},
            "moon": {"sign": "Cancer", "degree": 5.0, "abs_pos": 95.0, "house": 4},
            "saturn": {"sign": "Capricorn", "degree": 3.0, "abs_pos": 273.0, "house": 10},
            "mars": {"sign": "Aries", "degree": 12.0, "abs_pos": 12.0, "house": 1},
            "pluto": {"sign": "Scorpio", "degree": 12.0, "abs_pos": 222.0, "house": 1},
        },
        "houses": [{"number": 1, "sign": "Aries"}, {"number": 8, "sign": "Scorpio"}],
        "asc": {"sign": "Aries", "degree": 9.0, "abs_pos": 9.0},
        "mc": {"sign": "Capricorn", "degree": 0.0, "abs_pos": 270.0},
        "aspects": [],
    }
    base.update(kw)
    return base


def test_pythagoras_counts():
    p = pythagoras("1990-07-15")
    assert p["ones"] == 2
    assert pyth_points_by_ones() == [0, 1, 2, 2, 3, 3, 3]


def pyth_points_by_ones():
    w = DEFAULTS["scoring"]
    return [pythagoras_points(i, w) for i in range(0, 7)]


def test_no_time_zeros_houses():
    ch = _chart()
    ch["time_known"] = False
    for p in ch["planets"].values():
        p["house"] = None
    ch["houses"] = []
    idx = compute_index(ch, {"ones": 0}, DEFAULTS["scoring"])
    labels = [b["label"] for b in idx["breakdown_a"] + idx["breakdown_b"]]
    assert not any("дом" in l for l in labels)


def test_fixed_start_flag():
    ch = _chart()
    ch["planets"]["mars"] = {"sign": "Taurus", "degree": 1.0, "abs_pos": 31.0, "house": 1}
    idx = compute_index(ch, {"ones": 6}, DEFAULTS["scoring"])
    assert idx["flags"]["fixed_start"] is True


def test_ratio_tag_and_line():
    w = DEFAULTS["scoring"]
    ch = _chart()
    idx = compute_index(ch, {"ones": 4}, w)
    assert idx["ratio"]["key"] in ("a_gt_b", "b_gt_a", "equal")
    assert idx["line"] == f"({idx['a']}; {idx['b']}) — сумма: {idx['a'] + idx['b']} | [{idx['ratio']['tag']}]"
    assert idx["ratio"]["tag"] == {"a_gt_b": "КАРКАС > НАТИСК", "b_gt_a": "НАТИСК > КАРКАС",
                                    "equal": "БАЛАНС (A = B)"}[idx["ratio"]["key"]]


def test_equal_ratio_tag():
    w = DEFAULTS["scoring"]
    # подгоняем: A = B через пустые таблицы
    import copy
    w2 = copy.deepcopy(w)
    for k in ("sun_sign", "sun_house", "moon_sign", "moon_house", "saturn_sign", "saturn_house",
              "pluto_sign", "pluto_house", "mars_sign", "mars_house", "mars_pluto_aspect", "core_contact"):
        w2[k] = {} if isinstance(w2[k], dict) else w2[k]
    w2["pythagoras"] = {}
    w2["pluto_rules_house"] = {}
    w2["pluto_near_asc_bonus"] = 0
    w2["mars_near_asc_bonus"] = 0
    ch = _chart()
    ch["aspects"] = []
    idx = compute_index(ch, {"ones": 0}, w2)
    assert idx["a"] == idx["b"] == 0
    assert idx["ratio"]["tag"] == "БАЛАНС (A = B)"
