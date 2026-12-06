"""The demo page's data covers every recipe and points at files that exist.  python tests/test_site.py"""
import glob
import json
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
data = json.load(open(os.path.join(ROOT, "docs", "demo", "data.json"), encoding="utf-8"))
recipes = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(ROOT, "skills", "game-sfx", "recipes", "*.json"))}
assert set(data["recipes"]) == recipes, f"page vs recipes differ: {set(data['recipes']) ^ recipes}"
ids = data["recipes"] + [w["id"] for w in data["walkthrough"]] + data["variants"] + ["naive_beep"]
for i in ids:
    assert i in data["sounds"], f"{i} has no sound entry"
assert len(data["walkthrough"]) == 4 and data["walkthrough"][-1]["id"] == "coin_cartoon"
assert len(data["variants"]) == 8
for i, s in data["sounds"].items():
    for f in [s["src"], s["png"], s.get("patch"), (s.get("seam") or {}).get("src")]:
        assert f is None or os.path.exists(os.path.join(ROOT, f)), f"{i}: missing {f}"
    assert len(s["peaks"]) == 120, i
    assert s["loop"] == bool(s.get("seam")), f"{i}: loop without seam clip or the reverse"
print(f"site data ok: {len(data['recipes'])} recipes, {len(data['sounds'])} sounds")
