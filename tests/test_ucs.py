"""UCS naming: the patch's ucs block is checked against the official list, and --ucs names the files.  python tests/test_ucs.py"""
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


def patch(**ucs):
    return dict(TINY, ucs=ucs)


# the list
cats = sfx.ucs_catids()
assert len(cats) == 753 and cats["METLImpt"] == ("METAL", "IMPACT") and "WOODHndl" in cats, "UCS v8.2.1 list"

# validation
assert errors(patch(cat="UIClick", fx="Button Click")) == ""
e = errors(patch(cat="METLImpact", fx="Drop"))
assert "unknown CatID 'METLImpact'" in e and "'METLImpt'" in e, e
e = errors(patch(cat="metlimpt", fx="Drop"))
assert "'METLImpt'" in e and "case" in e, e
assert "must not contain '_'" in errors(patch(cat="UIClick", fx="Button_Click"))
assert "fx" in errors(patch(cat="UIClick"))
assert "unknown key 'name'" in errors(patch(cat="UIClick", fx="Click", name="x"))
assert "can't hold" in errors(patch(cat="UIClick", fx="A/B")) or "cannot hold" in errors(patch(cat="UIClick", fx="A/B"))
assert any("25" in w for w in sfx.ucs_warnings(patch(cat="UIClick", fx="A very long button click name")))
assert sfx.ucs_warnings(patch(cat="UIClick", fx="Button Click")) == []

# every recipe carries a valid ucs block
for p in glob.glob(os.path.join(HERE, "..", "skills", "game-sfx", "recipes", "*.json")):
    r = json.load(open(p, encoding="utf-8"))
    assert "ucs" in r, f"{os.path.basename(p)} has no ucs block"
    assert errors(r) == "", (p, errors(r))
    assert sfx.ucs_warnings(r) == [], (p, sfx.ucs_warnings(r))


# --ucs names the files
def run(p, *args):
    with open(os.path.join(tmp, "p.json"), "w", encoding="utf-8") as f:
        json.dump(p, f)
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, "sfx.py"), os.path.join(tmp, "p.json"), "-o", tmp, *args],
                          capture_output=True, text=True)


with tempfile.TemporaryDirectory() as tmp:
    r = run(patch(cat="UIClick", fx="Button Click"), "--ucs", "GG:MyGame")
    assert r.returncode == 0, r.stderr
    assert os.path.exists(os.path.join(tmp, "UIClick_Button Click_GG_MyGame.wav")), os.listdir(tmp)
    assert not os.path.exists(os.path.join(tmp, "tick.wav"))
    r = run(patch(cat="UIClick", fx="Button Click"), "--ucs", "GG:MyGame", "--variants", "2")
    assert r.returncode == 0, r.stderr
    for i in (1, 2):
        assert os.path.exists(os.path.join(tmp, f"UIClick_Button Click_GG_MyGame_{i:02d}.wav")), os.listdir(tmp)
    open(os.path.join(tmp, "project.godot"), "w").close()
    r = run(patch(cat="UIClick", fx="Button Click"), "--ucs", "GG:MyGame", "--variants", "2", "--godot")
    tres = os.path.join(tmp, "UIClick_Button Click_GG_MyGame.tres")
    assert r.returncode == 0 and os.path.exists(tres), (r.stderr, os.listdir(tmp))
    assert 'path="res://UIClick_Button Click_GG_MyGame_02.wav"' in open(tres, encoding="utf-8").read()
    r = run(dict(TINY), "--ucs", "GG:MyGame")
    assert r.returncode == 1 and "needs a \"ucs\" block" in r.stderr, r.stderr
    for bad in ("GG", "GG:", ":MyGame", "G_G:MyGame", "GG:My_Game"):
        r = run(patch(cat="UIClick", fx="Click"), "--ucs", bad)
        assert r.returncode == 2 and "--ucs" in r.stderr, (bad, r.stderr)
    r = run(patch(cat="UIClick", fx="Click"))  # without --ucs the patch name is used, as before
    assert r.returncode == 0 and os.path.exists(os.path.join(tmp, "tick.wav")), r.stderr
print("ok ucs")
