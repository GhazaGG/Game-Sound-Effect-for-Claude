"""Captions: the patch's caption block is checked, and --captions writes captions.csv.  python tests/test_captions.py"""
import csv
import glob
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "skills", "game-sfx", "scripts")
sys.path.insert(0, SCRIPTS)
import sfx  # noqa: E402

TINY = {"name": "tick", "layers": [{"wave": "noise", "env": {"attack": 0.0005, "hold": 0.002, "release": 0.01}}],
        "master": {"lufs": -20, "peak_db": -1}}


def errors(patch):
    try:
        sfx.validate(patch)
        return ""
    except ValueError as e:
        return str(e)


def patch(name="tick", **cap):
    return dict(TINY, name=name, caption=cap)


# validation
assert errors(patch(text="coin chimes")) == ""
assert errors(patch(text="rain falls", type="ambient")) == ""
assert "caption.text" in errors(patch(type="ui"))
assert "caption.text" in errors(patch(text="  "))
assert "brackets" in errors(patch(text="[coin chimes]"))
e = errors(patch(text="hum", type="music"))
assert "caption.type" in e and "ambient" in e, e
assert "unknown key 'kind'" in errors(patch(text="hum", kind="ui"))
assert "caption must be" in errors(dict(TINY, caption="coin chimes"))
assert any("40" in w for w in sfx.caption_warnings(patch(text="a very long caption that keeps going and going")))
assert any("capitals" in w for w in sfx.caption_warnings(patch(text="COIN CHIMES")))
assert sfx.caption_warnings(patch(text="coin chimes")) == []

# every recipe carries a valid caption
for p in glob.glob(os.path.join(HERE, "..", "skills", "game-sfx", "recipes", "*.json")):
    r = json.load(open(p, encoding="utf-8"))
    assert "caption" in r, f"{os.path.basename(p)} has no caption"
    assert errors(r) == "", (p, errors(r))
    assert sfx.caption_warnings(r) == [], (p, sfx.caption_warnings(r))
    want = "ambient" if r.get("duration") else "ui" if r["name"].startswith("ui_") else "gameplay"
    assert r["caption"].get("type", "gameplay") == want, (p, r["caption"])


def run(p, *args):
    with open(os.path.join(tmp, p["name"] + ".json"), "w", encoding="utf-8") as f:
        json.dump(p, f)
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, "sfx.py"), os.path.join(tmp, p["name"] + ".json"),
                           "-o", out, *args], capture_output=True, text=True)


def rows():
    with open(os.path.join(out, "captions.csv"), encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


with tempfile.TemporaryDirectory() as tmp:
    out = os.path.join(tmp, "out")
    r = run(patch(text="coin chimes"), "--captions")
    assert r.returncode == 0, r.stderr
    assert rows() == [{"key": "tick", "caption": "[coin chimes]", "type": "gameplay", "duration_s": rows()[0]["duration_s"],
                       "loop": "false"}], rows()
    assert 0 < float(rows()[0]["duration_s"]) < 0.1, rows()
    # merge: a second sound is added, the first kept; re-rendering replaces its row
    r = run(dict(TINY, name="bed", duration=1, render={"loop": True}, caption={"text": "low hum", "type": "ambient"}), "--captions")
    assert r.returncode == 0, r.stderr
    run(patch(text="coin rings"), "--captions")
    assert [(x["key"], x["caption"], x["type"], x["duration_s"], x["loop"]) for x in rows()] == \
        [("bed", "[low hum]", "ambient", "1.00", "true"), ("tick", "[coin rings]", "gameplay", rows()[1]["duration_s"], "false")], rows()
    # variants share one row; UCS names the key
    r = run(dict(patch("click", text="button clicks", type="ui"), ucs={"cat": "UIClick", "fx": "Button Click"}),
            "--captions", "--variants", "3", "--ucs", "GG:MyGame")
    assert r.returncode == 0, r.stderr
    assert [x["key"] for x in rows()] == ["UIClick_Button Click_GG_MyGame", "bed", "tick"], rows()
    # no caption: no row, a note
    r = run(dict(TINY, name="silent"), "--captions")
    assert r.returncode == 0 and "no caption" in r.stdout, r.stdout
    assert "silent" not in [x["key"] for x in rows()]
    # without --captions nothing is written
    out = os.path.join(tmp, "out2")
    run(patch(text="coin chimes"))
    assert not os.path.exists(os.path.join(out, "captions.csv"))
print("ok captions")
