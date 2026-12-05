"""Every recipe renders cleanly, deterministically, and variants differ.  python tests/test_recipes.py"""
import glob
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "game-sfx", "scripts"))
import doctor  # noqa: E402
import sfx  # noqa: E402
import tempfile  # noqa: E402
import test_dsp  # noqa: E402,F401  (Package Y: effects, pluck, mutate; also runs alone)

recipes = sorted(glob.glob(os.path.join(os.path.dirname(__file__), "..", "skills", "game-sfx", "recipes", "*.json")))
assert recipes, "no recipes found"
_seed0 = {}  # seed-0 WAV bytes, for the byte-identical check below (which also proves determinism)
for path in recipes:
    patch = sfx.load_patch(path)
    x = sfx.render(patch)
    with tempfile.TemporaryDirectory() as _d:  # removed even when an assertion below fails
        sfx.write_wav(os.path.join(_d, "x.wav"), x, bool(patch.get("duration")))
        with open(os.path.join(_d, "x.wav"), "rb") as f:
            _seed0[path] = f.read()
    m, issues = doctor.analyze(x, sfx.SR, patch.get("expect"), loop=bool(patch.get("duration")))
    bad = [msg for lv, msg in issues if lv != "OK"]
    assert not bad, f"{os.path.basename(path)}: {bad}"
    if patch.get("render", {}).get("loop"):  # crossfaded noise texture: no bigger step at the wrap than inside it
        assert m["seam"] < 1, f"{path}: loop seam {m['seam']:.2f}"
    elif patch.get("duration"):  # loop: the wrap point must be continuous
        assert abs(x[-1] - x[0]) < 0.02, f"{path}: click at loop point"
    else:
        assert abs(x[0]) < 1e-3 and abs(x[-1]) < 1e-3, f"{path}: click at boundary"
    assert sfx.render(patch, 1, True) != sfx.render(patch, 2, True), f"{path}: variants identical"
    print("ok", os.path.basename(path))

# 8 variants of every recipe pass their own expect (seed 0 alone hid coin_cartoon reading falling at seed 7), through
# the real CLI: lead layers, variant LUFS slack and all. One process per recipe, at most 4 running (texture renders
# hold big pure-Python lists; every recipe at once ran a machine low on memory).
import subprocess  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
import tempfile  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    _sfx = os.path.join(os.path.dirname(__file__), "..", "skills", "game-sfx", "scripts", "sfx.py")
    def _variants(job):
        i, p = job
        r = subprocess.run([sys.executable, _sfx, p, "--variants", "8", "-o", os.path.join(tmp, str(i))],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
        return p, r.stdout, r.returncode

    with ThreadPoolExecutor(4) as pool:  # all finish before tmp is removed
        done = list(pool.map(_variants, enumerate(recipes)))
for p, out, rc in done:
    levels = [ln.split()[0] for ln in out.splitlines() if ln.strip().startswith(("OK", "WARN", "FAIL"))]
    assert rc == 0 and levels == ["OK"] * 8, f"{os.path.basename(p)} variants:\n{out}"
print(f"ok {len(recipes)} recipes x 8 variants")

# examples/<name>.wav is each recipe at seed 0, byte for byte: a new engine feature must not move an old sound
_ex = os.path.join(os.path.dirname(__file__), "..", "examples")
for path in recipes:
    name = os.path.splitext(os.path.basename(path))[0]
    with open(os.path.join(_ex, name + ".wav"), "rb") as b:
        assert _seed0[path] == b.read(), f"{name}: render differs from examples/{name}.wav"
print(f"ok {len(recipes)} recipes byte-identical to examples/")

# doctor catches a classic bad sound: raw square, no envelope, clipped
bad = [1.0 if (i // 50) % 2 else -1.0 for i in range(4410)]
levels = {lv for lv, _ in doctor.analyze(bad, 44100)[1]}
assert "FAIL" in levels, levels
print("ok doctor flags bad sound")

# slicer finds isolated hits in a noisy "recording"; the limiter holds the ceiling
import random  # noqa: E402
import slice as slicer  # noqa: E402

rng = random.Random(1)
rec = [rng.uniform(-0.002, 0.002) for _ in range(sfx.SR * 2)]
for t in (0.3, 0.9, 1.5):
    for i in range(2000):
        rec[int(t * sfx.SR) + i] += rng.uniform(-1, 1) * 0.8 * (1 - i / 2000) ** 3
hits = slicer.detect(rec, 0.06, 0.3)
assert [round(h["start"] / sfx.SR, 1) for h in hits] == [0.3, 0.9, 1.5], hits
assert max(abs(v) for v in sfx.limit([v * 4 for v in rec], 0.89)) <= 0.89 + 1e-9
print("ok slicer + limiter")

# typos in a patch are errors, not silently ignored keys
try:
    sfx.validate({"layers": [{"wave": "sine", "filter": [], "env": {"decay": 0.2}}]})
    raise AssertionError("typo accepted")
except ValueError as e:
    assert "'filters'" in str(e) and "'release'" in str(e), e
print("ok patch validation")

# the name becomes <out>/<name>.wav: no path tricks, no characters NTFS turns into streams or rejects
for bad_name in ("coin: big", "../../escaped", "a/b", "  ", "tab\there", 5, "con", "NUL", "Com1.big", "lpt9"):
    try:
        sfx.validate({"name": bad_name, "layers": [{"wave": "sine"}]})
        raise AssertionError(f"name {bad_name!r} accepted")
    except ValueError as e:
        assert "name:" in str(e), e
for ok_name in ("coin_big-02 v2", "coin.", "console", "com10", "v1..2", "", None):  # "" / null = the file name  # .wav is always appended
    sfx.validate({"name": ok_name, "layers": [{"wave": "sine"}]})
print("ok patch name is a safe file name")

# every JSON patch shown in the docs validates as written (the SKILL.md template has "duration": null)
import json  # noqa: E402
import re  # noqa: E402

_root = os.path.join(os.path.dirname(__file__), "..")
_docs = [os.path.join(_root, "README.md")] + glob.glob(os.path.join(_root, "skills", "game-sfx", "**", "*.md"), recursive=True)
_shown = 0
for doc in _docs:
    with open(doc, encoding="utf-8") as f:
        for block in re.findall(r"```json\s*\n(.*?)```", f.read(), re.S):
            data = json.loads(block)
            if isinstance(data, dict) and "layers" in data:
                sfx.validate(data)
                _shown += 1
assert _shown, "no JSON patch found in the docs"
try:
    sfx.validate({"duration": 0, "layers": [{"wave": "sine"}]})
    raise AssertionError("duration 0 accepted")
except ValueError as e:
    assert "use null for a one-shot" in str(e), e
print(f"ok {_shown} JSON patch(es) in the docs validate")

# a recording's keys without "wave": "sample" used to render a 440 Hz sine and pass the doctor
for bad_layer in ({"file": "x.wav"}, {"wave": "noise", "start": 0.1}, {"length": 0.2}):
    try:
        sfx.validate({"layers": [bad_layer]})
        raise AssertionError(f"{bad_layer} accepted")
    except ValueError as e:
        assert '"wave": "sample"' in str(e), e
print("ok sample keys need wave sample")

# expect ranges are checked before rendering, not after the WAV is written ("cannot unpack non-iterable float")
for bad_ex in ({"duration": 0.3}, {"lufs": -18}, {"centroid": [2000, 500]}, {"hits": [1, "2"]}, {"tail_ms": [1, 2, 3]}):
    try:
        sfx.validate({"layers": [{"wave": "sine"}], "expect": bad_ex})
        raise AssertionError(f"{bad_ex} accepted")
    except ValueError as e:
        assert "range [lo, hi]" in str(e), e
sfx.validate({"layers": [{"wave": "sine"}], "expect": {"hits": [1, 1], "pitch": "steady", "allow": ["harsh"]}})
print("ok expect ranges validated")

# wrong types and a reverb without decay are clear errors, not a traceback one-liner after the WAV is written
for bad_patch, want in (({"master": {"reverb": {"mix": 0.1}}}, 'needs "decay"'),
                        ({"master": {"reverb": {"mix": 0.1, "decay": 0}}}, "decay must be > 0"),
                        ({"layers": [{"filters": [{"type": "lowpass", "cutoff": 900, "q": "2"}]}]}, "q must be a number"),
                        ({"layers": [{"env": {"release": "long"}}]}, "release must be a number"),
                        ({"layers": [{"partials": [1, 2]}]}, "partials must be"),
                        ({"layers": [{"at": 0.1}]}, "at must be a list"),
                        ({"layers": [{"fm": {"index": "big"}}]}, "fm.index must be"),
                        ({"layers": [{"filters": {"type": "lowpass"}}]}, "got {'type': 'lowpass'}"),
                        ({"master": {"reverb": {"mix": 0.1, "rt60": 0.5}}}, "did you mean 'decay'?")):
    try:
        sfx.validate({"layers": [{"wave": "sine"}], **bad_patch})
        raise AssertionError(f"{bad_patch} accepted")
    except ValueError as e:
        assert want in str(e), e
print("ok value types validated")

# a null or non-object master and non-list layers are errors, not a TypeError inside validate()
for bad_patch, want in (({"master": None, "layers": [{}]}, "master: expected an object"),
                        ({"master": "xreverb", "layers": [{}]}, "master: expected an object"),
                        ({"layers": "abc"}, "'layers' must be a non-empty list"),
                        ({"layers": {"wave": "sine"}}, "'layers' must be a non-empty list")):
    try:
        sfx.validate(bad_patch)
        raise AssertionError(f"{bad_patch} accepted")
    except ValueError as e:
        assert want in str(e), e
print("ok bad containers validated")

# breakpoints out of time order used to render one constant value
try:
    sfx.validate({"layers": [{"wave": "sine", "freq": [[0.2, 400], [0, 800]]}]})
    raise AssertionError("unordered breakpoints accepted")
except ValueError as e:
    assert "time order" in str(e), e
sfx.validate({"layers": [{"wave": "sine", "freq": [[0, 400], [0.1, 400], [0.1, 800]]}]})  # equal times = a step
print("ok breakpoints in time order")

# a sample crop that leaves nothing says so (it was "max() iterable argument is empty"); start can't be negative
with tempfile.TemporaryDirectory() as tmp:
    sp = os.path.join(tmp, "s.wav")
    sfx.write_wav(sp, [0.1] * 4410)
    try:
        sfx.render({"layers": [{"wave": "sample", "file": sp, "start": 5}]})
        raise AssertionError("empty crop rendered")
    except ValueError as e:
        assert "nothing to play" in str(e) and "0.100 s" in str(e), e
try:
    sfx.validate({"layers": [{"wave": "sample", "file": "s.wav", "start": -1}]})
    raise AssertionError("negative start accepted")
except ValueError as e:
    assert "start must be >= 0" in str(e), e
print("ok empty sample crop is an error")

# modal synthesis: every material is one clean hit; damping orders the decay like the real materials
import math  # noqa: E402
import time  # noqa: E402

decay = {}
for mat in sfx.MATERIALS:
    p = {"layers": [{"modes": mat, "freq": 600}]}
    sfx.validate(p)
    x = sfx.render(p)
    m, issues = doctor.analyze(x, sfx.SR)
    assert not [msg for lv, msg in issues if lv == "FAIL" or "click" in msg], (mat, issues)
    assert abs(x[0]) < 1e-3 and abs(x[-1]) < 1e-3 and m["hits"] == 1, (mat, m["hits"])
    decay[mat] = m["decay_ms"]
assert min(decay["glass"], decay["metal_bar"]) > decay["wood_bar"] > decay["plastic"], decay
for path in recipes:  # the pitch tracker misreads inharmonic modes (a wood plate "rises" an octave): never judge them on it
    patch = sfx.load_patch(path)
    if any("modes" in ly for ly in patch["layers"]):
        assert "pitch" not in patch.get("expect", {}), f"{path}: expect.pitch on a modal patch"
        assert not any(ly.get("lead") and "modes" in ly for ly in patch["layers"]), f"{path}: lead on a modes layer"
cent = [doctor.analyze(sfx.render({"layers": [{"modes": "metal_bar", "freq": 400, "strike": {"hardness": h}}]}), sfx.SR)[0]["centroid"]
        for h in (0, 0.5, 1)]
assert cent[0] < cent[1] < cent[2], cent
# explicit modes, bigger = lower, more damping = shorter, and every layer feature still applies
own = {"modes": [[1, 0, 0.4], [2.7, -6, 0.2]], "freq": "A4", "strike": {"hardness": 0.8, "position": 0.3}, "at": [0, 0.2],
       "jitter": {"time": 0.01, "pitch": 0.5, "gain_db": 2}, "filters": [{"type": "highpass", "cutoff": 200}], "drive": 1,
       "gain_db": -3, "lead": True}
p = {"layers": [own], "vary": {"pitch": 1, "gain_db": 2}}
sfx.validate(p)
x = sfx.render(p)
assert x == sfx.render(p) and sfx.render(p, 1, True) != sfx.render(p, 2, True) and abs(x[-1]) < 1e-3
assert doctor.analyze(x, sfx.SR)[0]["hits"] == 2 and any(sfx.render(p, lead=True))
assert [b[0] for b in sfx.mode_bank({**own, "size": 2}, 1)] == [220.0, 220.0 * 2.7]
assert sfx.mode_bank({**own, "damping": 2}, 1)[0][2] == 0.2
# one resonator: rings at its frequency and falls 60 dB per T60
one = sfx.modal([(1000.0, 1.0, 0.5)], sfx.SR, {"hardness": 1}, random.Random(0))
zc = [i for i in range(int(0.05 * sfx.SR), int(0.45 * sfx.SR)) if one[i - 1] < 0 <= one[i]]
hz = (len(zc) - 1) * sfx.SR / (zc[-1] - zc[0])
assert abs(hz - 1000) < 10, hz


def rms_at(x, t, w=0.02):
    seg = x[int(t * sfx.SR):int((t + w) * sfx.SR)]
    return math.sqrt(sum(v * v for v in seg) / len(seg))


fall = 20 * math.log10(rms_at(one, 0.45) / rms_at(one, 0.05))  # 0.4 s = 0.8 T60 -> -48 dB
assert abs(fall + 48) < 1, fall
mid = sfx.mode_bank({"modes": "metal_bar", "freq": 400, "strike": {"position": 0.5}}, 1)
assert mid[1][1] <= 0.1 * mid[0][1], mid  # struck in the middle: mode 2 has a node there, >= 20 dB down
assert len(sfx.mode_bank({"modes": "metal_bar", "freq": 8000}, 1)) == 1  # 8000 * 2.756 Hz is above 0.45 * SR: dropped
assert len(sfx.mode_bank({"modes": [[1 + k, 0, 0.1] for k in range(40)], "freq": 100}, 1)) == sfx.MAX_MODES
assert max(b[2] for b in sfx.mode_bank({"modes": "metal_bar", "freq": 300, "damping": 0.5}, 1)) <= sfx.MAX_T60
for capped in ({"modes": "metal_bar", "freq": 200, "damping": 0.25}, {"modes": [[1, 0, 15]], "freq": 200}):  # cap after damping
    assert max(b[2] for b in sfx.mode_bank(capped, 1)) == sfx.MAX_T60, capped
assert sfx.key_warnings({"key": "C major", "layers": [{"modes": "glass", "freq": 440 * 2 ** (1 / 12), "size": 2 ** (1 / 12)}]}) == []
assert sfx.modal_warnings({"layers": [{"modes": "glass", "freq": 100, "size": 4}]}) and not sfx.modal_warnings({"layers": [own]})
t = time.perf_counter()
x = sfx.render({"layers": [{"modes": [[1 + k * 1.37, -3 * k, 1.0] for k in range(8)], "freq": 300}]})
took = time.perf_counter() - t
assert took < 3.0 and len(x) > 0.8 * sfx.SR, took  # ~0.1 s on a normal PC; loose so slow CI does not flake
for bad_layer, want in (({"modes": "metal_bra"}, "did you mean 'metal_bar'?"), ({"modes": "zinc"}, "use: wood_bar"),
                  ({"modes": [[1, 0]]}, "[[ratio, gain_db, t60_s]"), ({"modes": "glass", "strike": {"hardness": 2}}, "strike.hardness"),
                  ({"modes": "glass", "strike": {"hardnes": 1}}, "did you mean 'hardness'?"), ({"modes": "glass", "size": 0}, "size: must be"),
                  ({"modes": "glass", "partials": [[1, 0, 1]]}, "remove 'partials'"), ({"wave": "sine", "damping": 2}, "only works on a layer with 'modes'"),
                  ({"modes": "glass", "freq": [[0, 400], [0.1, 800]]}, "no sweep"), ({"modes": [[1 + k, 0, 0.1] for k in range(33)]}, "at most 32"),
                  ({"modes": "glass", "freq": 21000}, "every mode is at or above"),
                  ({"modes": "glass", "strike": {"position": 0}}, "strike.position")):
    try:
        sfx.validate({"layers": [bad_layer]})
        raise AssertionError(f"accepted {bad_layer}")
    except ValueError as e:
        assert want in str(e), (bad_layer, str(e))
print(f"ok modal synthesis (8 modes, 1 s: {took * 1000:.0f} ms)")

# doctor checks intent: pitch direction, true peak, hits, loop seam, set loudness
import math  # noqa: E402
import tempfile  # noqa: E402
import wave  # noqa: E402

SR = sfx.SR


def sweep(f0, f1, dur=0.4):
    ph, out = 0.0, []
    for i in range(int(dur * SR)):
        ph += 2 * math.pi * f0 * (f1 / f0) ** (i / (dur * SR)) / SR
        out.append(0.5 * math.sin(ph) * min(1, i / 200, (dur * SR - i) / 200))
    return out


assert doctor.analyze(sweep(300, 900), SR, {"pitch": "rising"})[0]["pitch"] == "rising"
assert doctor.analyze(sweep(900, 200), SR)[0]["pitch"] == "falling"
assert doctor.analyze(sweep(440, 440), SR)[0]["pitch"] == "steady"
assert doctor.analyze([rng.uniform(-0.5, 0.5) for _ in range(SR // 2)], SR)[0]["pitch"] is None
m, issues = doctor.analyze(sweep(900, 200), SR, {"pitch": "rising"})
assert any(lv == "FAIL" and "pitch" in msg for lv, msg in issues), issues
print("ok pitch direction")

# FM bell C6 -> G6 in a room: the ringing C6 under G6 repeats only at C5; read it as rising, not -12 st
bell = {"layers": [{"wave": "sine", "freq": [[0, 1047], [0.08, 1047], [0.08, 1568]], "fm": {"ratio": 2, "index": [[0, 1.2], [0.3, 0.15]]},
                    "env": {"attack": 0.002, "hold": 0.12, "release": 0.18}}],
        "master": {"lufs": -20, "highpass": 300, "reverb": {"mix": 0.25, "decay": 0.8}}}
m = doctor.analyze(sfx.render(bell), SR)[0]
assert m["pitch"] == "rising", m
snapped = [f for _, f in doctor.snap_octaves([(i, f) for i, f in enumerate([440, 440, 220, 440, 880, 440, 440])])]
assert snapped == [440] * 7, snapped
snapped = [f for _, f in doctor.snap_octaves([(i, f) for i, f in enumerate([440] * 12 + [880])])]
assert snapped[-1] == 880, snapped  # a real leap on the last frame stays
ding = {"layers": [{"wave": "square", "freq": [[0, 440], [0.04, 440], [0.04, 880]],  # "ding-DING", 80 ms
                    "env": {"attack": 0.002, "hold": 0.056, "release": 0.024}}], "master": {"lufs": -18}}
assert doctor.analyze(sfx.render(ding), SR, {"pitch": "rising"})[0]["pitch"] == "rising"
coin = sfx.load_patch(os.path.join(os.path.dirname(recipes[0]), "coin_cartoon.json"))
for seed in range(4):  # FM bell, ratio 3: its 2nd harmonic fits about as well as the note
    assert doctor.analyze(sfx.render(coin, seed, True), SR)[0]["pitch"] == "rising", seed
pluck = {"layers": [{"wave": "triangle", "freq": [[0, 500], [0.5, 432]],  # -2.5 st, much of it 20+ dB down
                     "env": {"attack": 0.002, "release": 0.5, "curve": 4}}], "master": {"lufs": -18}}
assert doctor.analyze(sfx.render(pluck), SR)[0]["pitch"] == "falling"  # read steady with a 20 dB frame gate
print("ok pitch octave errors")

# three voices falling together: no direction to read, so say polyphonic and don't judge expect.pitch
chord = {"layers": [{"wave": w, "freq": [[0, f], [0.12, f], [0.12, f * 0.75]], "env": {"attack": 0.002, "hold": 0.2, "release": 0.1},
                     "gain_db": g, "filters": [{"type": "lowpass", "cutoff": 4000}]}
                    for w, f, g in (("square", 233, 0), ("triangle", 277, -2), ("saw", 349, -4))],
         "master": {"lufs": -20, "highpass": 150}}
m, issues = doctor.analyze(sfx.render(chord), SR, {"pitch": "falling"})
assert m["pitch"] == "polyphonic" and "pitch_st" not in m, m
assert [lv for lv, _ in issues] == ["WARN"] and "lead" in issues[0][1], issues  # never FAIL
assert doctor.analyze(sfx.render(chord), SR, {"pitch": "falling", "allow": ["poly"]})[1] == [("OK", "(allowed: poly)")]
assert "pitch polyphonic" in doctor.report("chord.wav", m, issues)
cx = sfx.render(chord)  # the lead layers are the chord: marking a lead would not help
assert "chord themselves" in doctor.analyze(cx, SR, {"pitch": "falling"}, pitch_x=cx)[1][0][1]
glide = {**chord, "layers": [{**ly, "freq": [[0, f], [0.3, f * 0.891]], "detune_cents": 8}
                             for ly, f in zip(chord["layers"], (294, 294 * 4 / 3, 294 * 3 / 2))]}
assert doctor.analyze(sfx.render(glide), SR)[0]["pitch"] == "polyphonic"  # read "rising +17.6 st" before
# ...but a clean note step is one voice: a wrong-direction step must still FAIL
m, issues = doctor.analyze(sfx.render(ding), SR, {"pitch": "falling"})
assert m["pitch"] != "polyphonic" and any(lv == "FAIL" for lv, _ in issues), (m["pitch"], issues)
for w in ("square", "sine"):  # an octave leap down, and a plain two-note step, read their direction
    for a, b, want in ((880, 440, "falling"), (523, 659, "rising")):
        step = {"layers": [{"wave": w, "freq": [[0, a], [0.06, a], [0.06, b]], "env": {"attack": 0.002, "hold": 0.084, "release": 0.036}}]}
        assert doctor.analyze(sfx.render(step), SR)[0]["pitch"] == want, (w, a, b)
# a clean drop of an octave + fifth (3:1) is a new note, not the old note's tail: read steady before the gate
drop = {"layers": [{"wave": "square", "freq": [[0, 1047], [0.1, 1047], [0.1, 349]], "env": {"attack": 0.002, "hold": 0.2, "release": 0.05}}]}
assert doctor.analyze(sfx.render(drop), SR, {"pitch": "falling"})[0]["pitch"] == "falling"
print("ok pitch polyphonic")

try:  # a manifest.json caught by a ** glob is not a patch: say so plainly
    sfx.validate([{"name": "coin"}])
    raise AssertionError("list accepted as a patch")
except ValueError as e:
    assert "not a patch" in str(e), e

import json  # noqa: E402
import subprocess  # noqa: E402

# "lead": a louder steady body hides a quieter rising melody; pitch is tracked on the lead layer alone
arp = [[0, 523], [0.07, 523], [0.07, 659], [0.14, 659], [0.14, 784], [0.21, 784], [0.21, 1047]]
item = {"layers": [{"wave": "triangle", "freq": 262, "env": {"attack": 0.005, "hold": 0.25, "release": 0.2}},
                   {"wave": "sine", "freq": arp, "fm": {"ratio": 2, "index": 0.8}, "lead": True,
                    "env": {"attack": 0.002, "hold": 0.25, "release": 0.2}, "gain_db": -8}],
        "master": {"lufs": -18, "highpass": 150}, "expect": {"pitch": "rising"}}
sfx.validate(item)
ix = sfx.render(item)
assert doctor.analyze(ix, SR, item["expect"])[0]["pitch"] == "steady"  # the body wins in the mix
m, issues = doctor.analyze(ix, SR, item["expect"], pitch_x=sfx.render(item, lead=True))
assert m["pitch"] == "rising" and issues == [("OK", "no problems found")], issues
assert doctor.report("item.wav", m, issues).splitlines()[3].endswith("Hz) (lead)")
with tempfile.TemporaryDirectory() as tmp:
    pj = os.path.join(tmp, "item.json")
    with open(pj, "w") as f:
        json.dump(item, f)
    out = subprocess.run([sys.executable, sfx.__file__, pj, "-o", tmp], capture_output=True, encoding="utf-8", errors="replace")
    assert out.returncode == 0 and "(lead)" in out.stdout, out.stdout + out.stderr
try:
    sfx.validate({"layers": [{"wave": "sine", "lead": "yes"}]})
    raise AssertionError("non-bool lead accepted")
except ValueError as e:
    assert "lead" in str(e), e
print("ok lead layer")

# expect.allow: WARNs that are the design (bright glint, slide whistle, swelling whoosh) pass as OK
by_design = {
    "harsh": [{"wave": "sine", "freq": 3200, "env": {"attack": 0.001, "release": 0.05}}],
    "flat": [{"wave": "sine", "freq": [[0, 700], [0.5, 1400]], "vibrato": {"rate": 6, "depth": 0.3},
              "env": {"attack": 0.03, "hold": 0.4, "release": 0.08, "curve": 1}}],
    "silence": [{"wave": "noise", "env": {"attack": 0.35, "release": 0.1},
              "filters": [{"type": "bandpass", "cutoff": [[0, 400], [0.4, 2000]], "q": 1.5}]}],
}
for wid, layers in by_design.items():
    p = {"layers": layers, "master": {"lufs": -18, "highpass": 100}, "expect": {"allow": [wid]}}
    sfx.validate(p)
    px = sfx.render(p)
    assert [lv for lv, _ in doctor.analyze(px, SR)[1]] == ["WARN"], (wid, doctor.analyze(px, SR)[1])
    m, issues = doctor.analyze(px, SR, p["expect"])
    assert issues == [("OK", f"(allowed: {wid})")], issues
    assert doctor.report("x.wav", m, issues).endswith(f"OK (allowed: {wid})")
assert "FAIL" in {lv for lv, _ in doctor.analyze(bad, 44100, {"allow": list(doctor.WARNS)})[1]}  # FAILs stay
try:
    sfx.validate({"layers": [{"wave": "sine"}], "expect": {"allow": ["hash"]}})
    raise AssertionError("unknown allow id accepted")
except ValueError as e:
    assert "did you mean 'harsh'" in str(e), e
with tempfile.TemporaryDirectory() as tmp:
    w = os.path.join(tmp, "glint.wav")
    sfx.write_wav(w, sfx.render({"layers": by_design["harsh"], "master": {"lufs": -18}}))
    cli = [sys.executable, doctor.__file__, w, "--allow"]
    out = subprocess.run(cli + ["harsh, flat"], capture_output=True, encoding="utf-8", errors="replace")
    assert out.returncode == 0 and "OK (allowed: harsh)" in out.stdout, out.stdout + out.stderr
    assert subprocess.run(cli + ["hrsh"], capture_output=True, encoding="utf-8", errors="replace").returncode == 2
print("ok expect.allow")

# a sine at SR/4 sampled 45 degrees off its peaks: every sample is 0.707, the real wave reaches 1.0
tp_sig = [math.sin(math.pi / 2 * i + math.pi / 4) for i in range(2000)]
assert max(abs(v) for v in tp_sig) < 0.71 and doctor.true_peak(tp_sig) > 0.95
print("ok true peak")

two = [0.0] * SR
for t in (0.1, 0.5):
    for i in range(800):
        two[int(t * SR) + i] = rng.uniform(-1, 1) * 0.6 * (1 - i / 800) ** 2
assert doctor.envelope_stats(two, SR)["hits"] == 2
hop = int(0.005 * SR)  # the doctor's frame


def strikes(starts, n=SR * 3 // 2, decay=0.15, hz=880.0, attack=0.0, gains=None):
    """A ringing bar struck at these sample offsets (`gains`: each strike's amplitude, default 1)."""
    y = [0.0] * n
    for k, s in enumerate(starts):
        for i in range(n - s):
            a = min(1.0, i / SR / attack) if attack else 1.0
            y[s + i] += (gains[k] if gains else 1) * a * 0.3 * math.exp(-i / SR / decay) * math.sin(2 * math.pi * hz * i / SR)
    return y


late = [k * 40 * hop + 9 * hop // 10 for k in range(5)]  # 90% into a frame: that frame is nearly silent
assert doctor.envelope_stats(strikes(late), SR)["hits"] == 5, "the ring 30 ms after a late strike is no new hit"
assert doctor.envelope_stats(strikes(late[:1]), SR)["hits"] == 1
roll = [int((0.1 + k * 0.035) * SR) + k * 37 for k in range(8)]  # a fast roll: 35 ms apart, each dies in ~10 ms
assert doctor.envelope_stats(strikes(roll, decay=0.004), SR)["hits"] == 8
gallop = [int((0.1 + t) * SR) for t in (0, 0.06, 0.16, 0.22, 0.42, 0.48, 0.58, 0.64)]  # pairs 60 ms apart
assert doctor.envelope_stats(strikes(gallop, decay=0.02), SR)["hits"] == 8
# a rise spread over several frames is still a hit: the baseline stops following once the level falls
assert doctor.envelope_stats(strikes([int(0.1 * SR), int(0.4 * SR)], decay=0.2, attack=0.02), SR)["hits"] == 2
H = lambda y: doctor.envelope_stats(y, SR)["hits"]
# fast strikes are read on the 5 ms frames: 30 ms apart once each has rung down 20 ms, louder or 12 dB quieter
assert H(strikes([int((0.1 + k * 0.03) * SR) + k * 37 for k in range(8)], decay=0.02)) == 8
assert H(strikes([int((0.1 + k * 0.06) * SR) + k * 37 for k in range(8)], decay=0.02, gains=[1, 0.25] * 4)) == 8
assert H(strikes([int(0.1 * SR), int(0.14 * SR)], decay=0.06)) == 2
ring2 = [0.0] * (SR * 3 // 2)  # bell-like strikes 60 ms apart: two modes 24 Hz apart beat inside each ring
for k in range(8):
    st = int((0.1 + k * 0.06) * SR) + k * 37
    for i in range(len(ring2) - st):
        t = i / SR
        ring2[st + i] += 0.3 * math.exp(-t / 0.03) * (math.sin(2 * math.pi * 880 * t) + math.sin(2 * math.pi * 904 * t))
assert H(ring2) == 8, "a beat inside a ring is no strike (the frame must be 3 dB over the 25 ms level)"
assert H(strikes([int(0.1 * SR), int(0.115 * SR)])) == 1  # 15 ms into a ring that has hardly fallen: one hit
assert H(strikes([int(0.1 * SR), int(0.6 * SR)], decay=0.08, gains=[1, 0.25])) == 2  # 12 dB under, over a dead ring
click = [v + 0.3 * 10 ** (-50 / 20) * rng.uniform(-1.7, 1.7) for v in strikes([int(0.1 * SR)], decay=0.03)]  # hiss
for i in range(int(0.002 * SR)):  # a 2 ms click 24 dB under the hit, 26 dB over the hiss
    click[int(0.6 * SR) + i] += 0.3 * 10 ** (-24 / 20) * rng.uniform(-1.7, 1.7)
assert H(click) == 2
# the slow level is the 25 ms average: a 40 Hz boom, a 0.5 s swell, a 5 dB tremolo or a beating partial is one hit
for hz in (40, 30):  # at 30 Hz the frames wobble 6 dB: only the 20 ms of steady fall keeps it one hit
    assert H([0.8 * math.exp(-i / SR / 0.3) * math.sin(2 * math.pi * hz * i / SR) for i in range(SR * 3 // 2)]) == 1, hz
swell = [min(1, i / (0.5 * SR)) * math.exp(-max(0, i - SR // 2) / SR / 0.2) for i in range(SR * 3 // 2)]
assert H([a * math.sin(2 * math.pi * 220 * i / SR) for i, a in enumerate(swell)]) == 1
assert H([a * rng.uniform(-1, 1) for a in swell]) == 1
assert H(sfx.render({"layers": [{"wave": "noise", "env": {"attack": 0.5, "release": 0.6, "curve": 2},
                                 "filters": [{"type": "lowpass", "cutoff": 800}]}]})) == 1
assert H([10 ** ((-2.5 + 2.5 * math.sin(2 * math.pi * 8 * i / SR)) / 20) * min(1, i / 441, (2 * SR - i) / 441)
          * 0.5 * math.sin(2 * math.pi * 440 * i / SR) for i in range(2 * SR)]) == 1
assert H([math.exp(-i / SR / 0.8) * 0.5 * (math.sin(2 * math.pi * 880 * i / SR) + 0.355 * math.sin(2 * math.pi * 886 * i / SR))
          for i in range(2 * SR)]) == 1
print("ok hit count")

loop_patch = sfx.load_patch(os.path.join(os.path.dirname(recipes[0]), "horse_gallop_cartoon.json"))
lx = sfx.render(loop_patch)
assert doctor.loop_seam(lx) < 2, doctor.loop_seam(lx)
cut = [math.sin(2 * math.pi * 437 * i / SR) * 0.5 for i in range(SR // 3)]  # stops mid-cycle
assert doctor.loop_seam(cut) > 2, doctor.loop_seam(cut)
with tempfile.TemporaryDirectory() as tmp:
    p = os.path.join(tmp, "loop.wav")
    sfx.write_wav(p, lx, loop=True)
    assert doctor.wav_loop(p) == (0, len(lx) - 1)
    with wave.open(p, "rb") as w:
        assert w.getnframes() == len(lx)
    sfx.write_wav(p, lx)
    assert doctor.wav_loop(p) is None
print("ok loop seam + smpl chunk")

out = doctor.set_report([("a.wav", {"lufs": -18.0}), ("b.wav", {"lufs": -18.4}), ("c.wav", {"lufs": -14.0})])
assert "WARN c.wav" in out and "a.wav" not in out, out
print("ok set loudness")

try:
    sfx.validate({"layers": [{"wave": "sine"}], "expect": {"pitch": "up"}})
    raise AssertionError("bad pitch accepted")
except ValueError as e:
    assert "expect.pitch" in str(e), e
print("ok pitch validation")

# freesound builds the documented /search/ queries (no network: `call` is stubbed)
import freesound  # noqa: E402

sent = []
freesound.call = lambda path, **p: sent.append((path, p)) or {"results": []}
freesound.search("hooves", single=True, dry=True)
freesound.search("", similar_to=434804)
(p1, a), (p2, b) = sent
assert p1 == p2 == "/search/", sent
assert 'license:"Creative Commons 0"' in a["filter"] and "single_event:true" in a["filter"] and "reverbness:false" in a["filter"]
assert a["sort"] == "score" and "similar_to" not in a
assert b["similar_to"] == 434804 and b["similarity_space"] == "laion_clap" and "sort" not in b and "Creative Commons 0" in b["filter"]
print("ok freesound queries")

# --target console renders 6 LU quieter than the patch as written
import copy  # noqa: E402

click = sfx.load_patch(os.path.join(os.path.dirname(recipes[0]), "ui_click.json"))
con = copy.deepcopy(click)
sfx.retarget(con, "console")
assert con["expect"] == click["expect"] and con["master"]["lufs"] == click["master"]["lufs"] - 6
d = doctor.loudness(sfx.render(click), SR) - doctor.loudness(sfx.render(con), SR)
assert abs(d - 6) < 0.5, d
nolufs = copy.deepcopy(click)
del nolufs["master"]["lufs"]
con = copy.deepcopy(nolufs)
sfx.retarget(con, "console")
d = doctor.loudness(sfx.render(nolufs), SR) - doctor.loudness(sfx.render(con), SR)
assert abs(d - 6) < 0.5, d  # peak-normalized patch: the peak ceiling moves instead
hand = {"master": {"lufs": -18}, "expect": {"lufs": [-20, -16]}}
sfx.retarget(hand, "console")
assert hand["master"]["lufs"] == -24 and hand["expect"]["lufs"] == [-26, -22], hand
print("ok --target console")

# --ogg: Vorbis next to the WAV, decodable (skipped without ffmpeg)
import shutil  # noqa: E402

if shutil.which("ffmpeg"):
    with tempfile.TemporaryDirectory() as tmp:
        w = os.path.join(tmp, "click.wav")
        cx = sfx.render(click)
        sfx.write_wav(w, cx)
        assert sfx.write_ogg(w) == os.path.join(tmp, "click.ogg")
        ox, osr, _ = doctor.read_wav(os.path.join(tmp, "click.ogg"))
        assert abs(len(ox) - len(cx)) < 0.1 * SR and osr in (SR, 48000), (len(ox), osr)
    print("ok --ogg")
else:
    print("skip --ogg (no ffmpeg)")

# missing ffmpeg: one WARN per run, not per file (PATH emptied so subprocess cannot find it)
import contextlib  # noqa: E402
import io  # noqa: E402

old_path, os.environ["PATH"] = os.environ.get("PATH"), ""
try:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert sfx.write_ogg("a.wav") is None and sfx.write_ogg("b.wav") is None
finally:
    os.environ["PATH"] = old_path
assert buf.getvalue().count("WARN") == 1, buf.getvalue()
print("ok ffmpeg warn once")

# --godot: .tres lists the variant files as res:// paths
with tempfile.TemporaryDirectory() as tmp:
    sub = os.path.join(tmp, "audio", "sfx")
    os.makedirs(sub)
    open(os.path.join(tmp, "project.godot"), "w").close()
    sfx.write_godot(sub, "ui_click", [os.path.join(sub, f"ui_click_0{i}.wav") for i in (1, 2, 3)])
    tres = open(os.path.join(sub, "ui_click.tres"), encoding="utf-8").read()
    assert tres.startswith('[gd_resource type="AudioStreamRandomizer" load_steps=4 format=3]'), tres
    assert tres.count("[ext_resource") == 3 and "streams_count = 3" in tres
    assert 'path="res://audio/sfx/ui_click_03.wav" id="3"' in tres and 'stream_2/stream = ExtResource("3")' in tres
    # letter case comes from the disk, not from what was typed (Windows only)
    odd = os.path.join(tmp, "AUDIO", "sfx")
    if os.name == "nt" and os.path.isdir(odd):  # macOS realpath keeps the typed case
        for i in (1, 2, 3):
            open(os.path.join(sub, f"ui_click_0{i}.wav"), "w").close()
        sfx.write_godot(odd, "ui_click", [os.path.join(odd, f"ui_click_0{i}.wav") for i in (1, 2, 3)])
        assert 'path="res://audio/sfx/ui_click_01.wav"' in open(os.path.join(sub, "ui_click.tres"), encoding="utf-8").read()
with tempfile.TemporaryDirectory() as tmp:
    try:
        sfx.write_godot(tmp, "x", [])
        raise AssertionError("no project.godot accepted")
    except SystemExit as e:
        assert "project.godot" in str(e)
print("ok --godot")

# batch: globs with **, --mirror-dirs, --only, a broken patch does not stop the batch (exit 1)
import json  # noqa: E402
import subprocess  # noqa: E402

SFX = os.path.join(os.path.dirname(__file__), "..", "skills", "game-sfx", "scripts", "sfx.py")
RDIR = os.path.dirname(recipes[0])


def run_sfx(*a):
    return subprocess.run([sys.executable, SFX, *a], capture_output=True, encoding="utf-8", errors="replace")


with tempfile.TemporaryDirectory() as tmp:
    for sub, nm in (("ui", "ui_click"), ("pickups/coins", "coin_retro")):
        os.makedirs(os.path.join(tmp, "p", sub))
        shutil.copy(os.path.join(RDIR, nm + ".json"), os.path.join(tmp, "p", sub))
    r = run_sfx(os.path.join(tmp, "p", "**", "*.json"), "-o", os.path.join(tmp, "o"), "--mirror-dirs")
    assert r.returncode == 0 and "total: 2 sounds" in r.stdout, r.stdout + r.stderr
    assert os.path.exists(os.path.join(tmp, "o", "ui", "ui_click.wav"))
    assert os.path.exists(os.path.join(tmp, "o", "pickups", "coins", "coin_retro.wav"))
    r = run_sfx(os.path.join(tmp, "p", "**", "*.json"), "-o", os.path.join(tmp, "o2"), "--only", "coin_retro")
    assert r.returncode == 0 and os.listdir(os.path.join(tmp, "o2")) == ["coin_retro.wav"], r.stdout
    with open(os.path.join(tmp, "p", "bad.json"), "w") as f:
        json.dump({"layers": [{"wave": "sine", "filter": []}]}, f)
    r = run_sfx(os.path.join(tmp, "p", "**", "*.json"), "-o", os.path.join(tmp, "o3"))
    assert r.returncode == 1 and "did you mean 'filters'" in r.stderr and "total: 2 sounds" in r.stdout, r
print("ok batch render")

# render.variants: validated, used by the CLI, overridden by an explicit --variants
for bad_render, want in (({"variants": -1}, "render.variants"), ({"variants": 2.5}, "render.variants"), ({"varients": 2}, "'variants'")):
    try:
        sfx.validate({"layers": [{"wave": "sine"}], "render": bad_render})
        raise AssertionError("bad render accepted")
    except ValueError as e:
        assert want in str(e), e
with tempfile.TemporaryDirectory() as tmp:
    with open(os.path.join(RDIR, "ui_click.json"), encoding="utf-8") as f:
        pj = json.load(f)
    pj["render"] = {"variants": 3}
    with open(os.path.join(tmp, "c.json"), "w") as f:
        json.dump(pj, f)
    run_sfx(os.path.join(tmp, "c.json"), "-o", os.path.join(tmp, "a"))
    assert sorted(os.listdir(os.path.join(tmp, "a"))) == ["ui_click_01.wav", "ui_click_02.wav", "ui_click_03.wav"]
    run_sfx(os.path.join(tmp, "c.json"), "-o", os.path.join(tmp, "b"), "--variants", "1")
    assert os.listdir(os.path.join(tmp, "b")) == ["ui_click_01.wav"]
print("ok render.variants")

# note names: A4 = 440, C6 ~ 1046.5, mixed breakpoints, bad names are validation errors
assert sfx.note_hz("A4") == 440 and abs(sfx.note_hz("C6") - 1046.5) < 0.1 and sfx.note_hz("Bb4") == sfx.note_hz("A#4")
assert sfx.note_hz(300) == 300 and abs(sfx.note_hz("C4") - 261.63) < 0.01
with tempfile.TemporaryDirectory() as tmp:
    with open(os.path.join(tmp, "n.json"), "w") as f:
        json.dump({"layers": [{"wave": "sine", "freq": [[0, "A4"], [0.1, 880], [0.2, "A5"]], "env": {"hold": 0.1}},
                              {"freq": "C6"}]}, f)
    lp = sfx.load_patch(os.path.join(tmp, "n.json"))
    assert lp["layers"][0]["freq"] == [[0, 440.0], [0.1, 880], [0.2, 880.0]], lp["layers"][0]["freq"]
    assert abs(lp["layers"][1]["freq"] - 1046.5) < 0.1
try:
    sfx.validate({"layers": [{"freq": [[0, "H4"], [1, 440]]}, {"freq": "C"}]})
    raise AssertionError("bad note accepted")
except ValueError as e:
    assert "layers[0].freq" in str(e) and "'H4'" in str(e) and "layers[1].freq" in str(e), e
print("ok note names")

# key: grammar, and WARN only for held notes more than 30 cents off the scale
assert sfx.parse_key("C pentatonic") == sfx.parse_key("C major pentatonic") == (0, (0, 2, 4, 7, 9))
assert sfx.parse_key("Am") == sfx.parse_key("A minor") == (9, sfx.SCALES["minor"])
assert sfx.parse_key("F#m pentatonic") == (6, sfx.SCALES["minor pentatonic"]) and sfx.parse_key("Bb")[0] == 10
for bad_key in ("H major", "C dorian", 5):
    try:
        sfx.validate({"layers": [{"wave": "sine"}], "key": bad_key})
        raise AssertionError("bad key accepted")
    except ValueError as e:
        assert "key:" in str(e), e


def kw(key, *freqs, wave="sine"):
    return sfx.key_warnings({"name": "t", "key": key, "layers": [{"wave": wave, "freq": f, "env": {"hold": 0.5}} for f in freqs]})


assert kw("C major pentatonic", 523.25, "C6", 1318.5, 880) == []  # C5, C6, E6, A5 are all in the scale
w = kw("C major pentatonic", 1245)  # D#6 (1244.5 Hz) is 99 cents under E6, the nearest scale note
assert len(w) == 1 and "layer 0 note 1245 Hz is 99c below E6 (nearest note in C major pentatonic)" in w[0], w
assert kw("C major pentatonic", 1300) == []  # 25 cents from E6: within tolerance
assert kw("C chromatic", 1245) == []
assert kw("C major pentatonic", 1245, wave="noise") == []
# held time decides: sweep endpoints and zero-length steps do not count; flat segments, the last point (held to the layer's
# end), a late first point and single-point lists do
HI, IN = 1245, 523.25  # HI (D#6) is off C major pentatonic
assert kw("C major pentatonic", [[0, HI], [0.1, IN]]) == []  # sweep up to IN, then held IN (in key)
assert kw("C major pentatonic", [[0, 200], [0.05, HI]])[0].count("1245") == 1  # last point is held to the end
assert kw("C major pentatonic", [[0, 200], [0.1, HI], [0.1, "C6"]]) == []  # HI lasts zero seconds before the step
assert len(kw("C major pentatonic", [[0, HI], [0.1, HI], [0.1, IN]])) == 1
assert len(kw("C major pentatonic", [[0.1, HI], [0.2, IN]])) == 1  # first point at t>0 is held from the start
assert len(kw("C major pentatonic", [[0, HI]])) == 1  # single point
vw = sfx.key_warnings({"name": "t", "key": "C", "vary": {"pitch": 1}, "layers": [{"freq": "C5"}, {"freq": "E5"}]})
assert len(vw) == 1 and "vary.pitch 1 st" in vw[0], vw
assert sfx.key_warnings({"name": "t", "key": "C", "vary": {"pitch": 0.3}, "layers": [{"freq": "C5"}]}) == []
assert "is 51c above Bb5 (nearest note in Bb major)" in kw("Bb  major", 960)[0]  # flats, spaces collapsed
two = sfx.key_warnings({"name": "t", "key": "C", "layers": [{"freq": 1245, "env": {"hold": 1}}, {"freq": 1245, "env": {"hold": 1}}]})
assert len(two) == 1 and "layers 0, 1" in two[0], two
print("ok key")

# bad values are validation errors; a render-time error does not end the batch
for bad_layer, want in (({"freq": "C999999"}, "out of range"), ({"freq": ["C6", "E6"]}, "layers[0]: freq"),
                        ({"filters": [{"type": "lowpass", "cutoff": "C7"}]}, "cutoff")):
    try:
        sfx.validate({"layers": [bad_layer]})
        raise AssertionError(f"accepted {bad_layer}")
    except ValueError as e:
        assert want in str(e), e
with tempfile.TemporaryDirectory() as tmp:
    shutil.copy(os.path.join(RDIR, "ui_click.json"), os.path.join(tmp, "a_ok.json"))
    with open(os.path.join(tmp, "b_missing.json"), "w") as f:
        json.dump({"layers": [{"wave": "sample", "file": "nope.wav"}]}, f)
    r = run_sfx(os.path.join(tmp, "*.json"), "-o", os.path.join(tmp, "o"))
    assert r.returncode == 1 and "b_missing.json" in r.stderr and "Traceback" not in r.stderr, r
    shutil.copy(os.path.join(RDIR, "coin_retro.json"), os.path.join(tmp, "c_ok.json"))
    r = run_sfx(os.path.join(tmp, "*.json"), "-o", os.path.join(tmp, "o"))
    assert r.returncode == 1 and "total: 2 sounds" in r.stdout, r
print("ok render errors")

# --godot in a batch: one-shot patches are skipped with a WARN; a folder outside any Godot project fails before rendering
with tempfile.TemporaryDirectory() as tmp:
    src = os.path.join(tmp, "src")
    os.makedirs(src)
    shutil.copy(os.path.join(RDIR, "ui_click.json"), src)
    with open(os.path.join(RDIR, "coin_retro.json"), encoding="utf-8") as f:
        pj = json.load(f)
    pj["render"] = {"variants": 2}
    with open(os.path.join(src, "coin_retro.json"), "w") as f:
        json.dump(pj, f)
    r = run_sfx(os.path.join(src, "*.json"), "-o", os.path.join(tmp, "g", "audio"), "--godot")
    assert r.returncode == 1 and "project.godot" in r.stderr and not os.path.exists(os.path.join(tmp, "g")), r
    os.makedirs(os.path.join(tmp, "g"))
    open(os.path.join(tmp, "g", "project.godot"), "w").close()
    r = run_sfx(os.path.join(src, "*.json"), "-o", os.path.join(tmp, "g", "audio"), "--godot")
    assert r.returncode == 0 and "ui_click: --godot skipped" in r.stdout, r
    assert sorted(f for f in os.listdir(os.path.join(tmp, "g", "audio")) if f.endswith(".tres")) == ["coin_retro.tres"]
print("ok --godot batch")

# two patches with the same output file: the second is an error, not a silent overwrite
with tempfile.TemporaryDirectory() as tmp:
    for d in ("a", "b"):
        os.makedirs(os.path.join(tmp, d))
        shutil.copy(os.path.join(RDIR, "ui_click.json"), os.path.join(tmp, d))
    r = run_sfx(os.path.join(tmp, "*", "*.json"), "-o", os.path.join(tmp, "o"))
    assert r.returncode == 1 and "would overwrite" in r.stderr and "total: 1 sound" in r.stdout, r
    assert run_sfx(os.path.join(tmp, "*", "*.json"), "-o", os.path.join(tmp, "o2"), "--mirror-dirs").returncode == 0
print("ok output collisions")

# overlapping globs render each patch once
with tempfile.TemporaryDirectory() as tmp:
    shutil.copy(os.path.join(RDIR, "ui_click.json"), tmp)
    r = run_sfx(os.path.join(tmp, "*.json"), os.path.join(tmp, "ui_*.json"), os.path.join(tmp, ".", "ui_click.json"), "-o", os.path.join(tmp, "o"))
    assert r.returncode == 0 and r.stdout.count("ui_click.wav") == 1 and "summary" not in r.stdout, r
print("ok glob dedupe")

# a literal file name with [ ] is a file, not a glob
with tempfile.TemporaryDirectory() as tmp:
    shutil.copy(os.path.join(RDIR, "ui_click.json"), os.path.join(tmp, "boss[1].json"))
    r = run_sfx(os.path.join(tmp, "boss[1].json"), "-o", os.path.join(tmp, "o"))
    assert r.returncode == 0 and os.path.exists(os.path.join(tmp, "o", "ui_click.wav")), r
print("ok literal brackets")

# a folder (or a glob matching only folders) is a clear message, not a crash
with tempfile.TemporaryDirectory() as tmp:
    os.makedirs(os.path.join(tmp, "sub"))
    for arg in (os.path.join(tmp, "sub"), os.path.join(tmp, "s*")):
        r = run_sfx(arg, "-o", os.path.join(tmp, "o"), "--mirror-dirs")
        assert r.returncode == 1 and "is a folder" in r.stderr and "Traceback" not in r.stderr, r
    assert "no patch matches" in run_sfx(os.path.join(tmp, "z*.json")).stderr
print("ok folder args")

# --mirror-dirs base is the glob's fixed prefix, whatever happens to match
with tempfile.TemporaryDirectory() as tmp:
    os.makedirs(os.path.join(tmp, "p", "weapons", "guns"))
    shutil.copy(os.path.join(RDIR, "hit.json"), os.path.join(tmp, "p", "weapons", "guns"))
    r = run_sfx(os.path.join(tmp, "p", "**", "hit*.json"), "-o", os.path.join(tmp, "o"), "--mirror-dirs")
    assert r.returncode == 0 and os.path.exists(os.path.join(tmp, "o", "weapons", "guns", "hit.wav")), r
print("ok mirror base")

# --only: unrelated broken patches are ignored, spaces are stripped, names that matched nothing are reported
with tempfile.TemporaryDirectory() as tmp:
    shutil.copy(os.path.join(RDIR, "coin_retro.json"), tmp)
    with open(os.path.join(tmp, "bad.json"), "w") as f:
        f.write("{not json")
    glob_arg = os.path.join(tmp, "*.json")
    r = run_sfx(glob_arg, "-o", os.path.join(tmp, "o"), "--only", "coin_retro")
    assert r.returncode == 0 and r.stderr == "", r
    r = run_sfx(glob_arg, "-o", os.path.join(tmp, "o"), "--only", "coin_retro, nope")
    assert r.returncode == 1 and "no patch named 'nope'" in r.stderr and "coin_retro.wav" in r.stdout, r
print("ok --only")

# summary wording, unmeasured LUFS, negative --variants
one = {"name": "a", "variants": 1, "lufs": [None], "pitch": None, "counts": {"OK": 0, "WARN": 0, "FAIL": 0}}
assert "total: 1 sound," in sfx.summary([one]) and "0.0 LUFS" not in sfx.summary([one])
r = run_sfx(os.path.join(RDIR, "ui_click.json"), "--variants", "-1")
assert r.returncode == 2 and "--variants must be 0 or more" in r.stderr, r
print("ok summary nits")

# patches on two drives: fine normally, a clear message only with --mirror-dirs (Windows, when the checkout is not on the temp drive)
with tempfile.TemporaryDirectory() as tmp:
    shutil.copy(os.path.join(RDIR, "ui_click.json"), tmp)
    other = os.path.abspath(os.path.join(RDIR, "coin_retro.json"))
    if os.path.splitdrive(other)[0].lower() != os.path.splitdrive(tmp)[0].lower():
        pair = (os.path.join(tmp, "ui_click.json"), other, "-o", os.path.join(tmp, "o"))
        assert run_sfx(*pair).returncode == 0
        r = run_sfx(*pair, "--mirror-dirs")
        assert r.returncode == 1 and "different drives" in r.stderr and "Traceback" not in r.stderr, r
        print("ok two drives")

# review page: variants grouped, one self-contained file, every sound embedded, no network references
import review  # noqa: E402

REVIEW = os.path.join(os.path.dirname(__file__), "..", "skills", "game-sfx", "scripts", "review.py")
blip = [math.sin(2 * math.pi * 880 * i / SR) * (1 - i / 2205) for i in range(2205)]
g = review.group(["a/coin_01.wav", "a/coin_02.wav", "a/coin_02.ogg", "a/jump.wav", "a/jump.ogg", "a/level_01.wav", "a/hit_cartoon.wav"])
assert g == {"coin": ["a/coin_01.wav", "a/coin_02.wav"], "hit_cartoon": ["a/hit_cartoon.wav"],
             "jump": ["a/jump.wav"], "level_01": ["a/level_01.wav"]}, g
with tempfile.TemporaryDirectory() as tmp:
    os.makedirs(os.path.join(tmp, "snd"))
    for stem in ("coin_01", "coin_02", "jump"):
        sfx.write_wav(os.path.join(tmp, "snd", stem + ".wav"), blip)
    with open(os.path.join(tmp, "coin.json"), "w") as f:
        json.dump({"name": "coin", "description": "bright <pickup>", "layers": []}, f)
    page = os.path.join(tmp, "r.html")
    r = subprocess.run([sys.executable, REVIEW, os.path.join(tmp, "**", "*.wav"), "--patches", os.path.join(tmp, "*.json"),
                        "--title", "Round test", "-o", page], capture_output=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r
    text = open(page, encoding="utf-8").read()
    assert "http" not in text.replace("http-equiv", ""), "page must not reference the network"
    assert "How to comment" in text and text.count('data-name="') == 2 and "bright &lt;pickup&gt;" in text
    for stem in ("coin_01", "coin_02", "jump"):
        with open(os.path.join(tmp, "snd", stem + ".wav"), "rb") as f:
            assert review.base64.b64encode(f.read()).decode() in text, stem
print("ok review page")
assert review.format_line("coin", "keep", 8, True, "bright,\n love it") == "coin: keep 8/10 ★ (bright, love it)"
assert review.format_line("jump", "redo", 4, False, "too thin at the end") == "jump: redo 4/10 (too thin at the end)"
assert review.format_line("hit") == ""
print("ok results lines")

# snapshots: next free round is one past the highest; the page shows every round of a sound, latest first
with tempfile.TemporaryDirectory() as tmp:
    src = os.path.join(tmp, "out")
    os.makedirs(src)
    for stem in ("coin_01", "coin_02", "jump"):
        sfx.write_wav(os.path.join(src, stem + ".wav"), blip)
    root = os.path.join(tmp, "rounds")
    os.makedirs(os.path.join(root, "v2"))
    assert review.snapshot(review.expand([os.path.join(src, "*.wav")]), root) == "v3"
    assert sorted(os.listdir(os.path.join(root, "v3"))) == ["coin_01.wav", "coin_02.wav", "jump.wav"]
    os.remove(os.path.join(src, "jump.wav"))
    r = subprocess.run([sys.executable, REVIEW, os.path.join(src, "*.wav"), "--snapshot", root], capture_output=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0 and "v4" in r.stdout, r
    with open(os.path.join(root, "rounds.json"), "w", encoding="utf-8") as f:
        json.dump({"v3": {"verdicts": {"coin": {"line": "redo 4/10 (too thin: the end)"}}},
                   "v4": {"changes": {"coin": "added a triangle an octave below"}}}, f)
    sounds, label = review.round_sounds(root, {})
    assert label == "v4" and [s["name"] for s in sounds] == ["coin"], sounds  # jump left the latest round
    assert [r["label"] for r in sounds[0]["rounds"]] == ["v4", "v3"] and sounds[0]["rounds"][1]["verdict"] == "redo 4/10 (too thin: the end)"
    r = subprocess.run([sys.executable, REVIEW, "--rounds", root], capture_output=True, encoding="utf-8", errors="replace")
    text = open(os.path.join(root, "review.html"), encoding="utf-8").read()
    assert r.returncode == 0 and "too thin: the end" in text and "added a triangle an octave below" in text, r
print("ok review rounds")

# --record: pasted "Copy results" text -> rounds.json, fields round-trip through format_line, lines kept verbatim
cases = [("coin", "keep", 8, True, "bright: love it (the end, mostly)"), ("jump", "redo", 4, False, "too thin at the end"),
         ("ui_click", "", 10, False, ""), ("hit", "", None, True, "like v1 (but more weight)"), ("laser", "redo", None, False, "")]
pasted = "# SFX review · v2\n\n" + "\n".join(review.format_line(*c) for c in cases) + "\nexplosion: louder please\n"
with tempfile.TemporaryDirectory() as tmp:
    os.makedirs(os.path.join(tmp, "v2"))
    src = os.path.join(tmp, "results.txt")
    with open(src, "w", encoding="utf-8") as f:
        f.write(pasted)
    r = subprocess.run([sys.executable, REVIEW, "--record", tmp, "v2", src], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0 and "WARN explosion" in r.stdout and "WARN these results" not in r.stdout, r
    got = json.load(open(os.path.join(tmp, "rounds.json"), encoding="utf-8"))["v2"]["verdicts"]
    for name, verdict, score, best, notes in cases:
        v = got[name]
        assert (v["verdict"], v["score"], v["best"], v["notes"]) == (verdict, score, best, notes), (name, v)
        assert review.format_line(name, v["verdict"], v["score"], v["best"], v["notes"]) == f"{name}: {v['line']}"
    assert got["explosion"] == {"line": "louder please"}
    r = subprocess.run([sys.executable, REVIEW, "--record", tmp, "v3", "-"], input=pasted.encode(), capture_output=True)
    assert r.returncode == 0 and b"from round v2" in r.stdout, r  # header names another round
print("ok review --record")

# saved verdicts are tied to each sound's audio: a re-rendered sound gets a new data-h, an unchanged one keeps it
with tempfile.TemporaryDirectory() as tmp:
    a, b = os.path.join(tmp, "a.wav"), os.path.join(tmp, "b.wav")
    sfx.write_wav(a, blip)
    sfx.write_wav(b, blip[:-10])
    assert review.audio_hash([a]) == review.audio_hash([a]) != review.audio_hash([b])
    page = os.path.join(tmp, "p.html")
    subprocess.run([sys.executable, REVIEW, a, "-o", page], capture_output=True, check=True)
    text = open(page, encoding="utf-8").read()
    assert f'data-h="{review.audio_hash([a])}"' in text and "location.pathname" in text
print("ok review state per sound")

# rebuilding from rounds measures each file once: doctor lines are cached in <dir>/measure.json by path, mtime and size
with tempfile.TemporaryDirectory() as tmp:
    src = os.path.join(tmp, "coin.wav")
    sfx.write_wav(src, blip)
    root = os.path.join(tmp, "rounds")
    review.snapshot(review.expand([src]), root)
    calls = []
    real = review.doctor.analyze
    review.doctor.analyze = lambda *a, **k: calls.append(1) or real(*a, **k)
    try:
        for _ in range(2):
            sounds, label = review.round_sounds(root, {})
            review.build(sounds, "t", label, os.path.join(tmp, "p.html"), root=root)
    finally:
        review.doctor.analyze = real
    assert len(calls) == 1 and os.path.exists(os.path.join(root, "measure.json")), calls
print("ok review measure cache")

# the same file name in two folders: named folder/name with a ** glob (snapshots keep the sub-folders), an error otherwise
with tempfile.TemporaryDirectory() as tmp:
    for d in ("grass", "rock"):
        os.makedirs(os.path.join(tmp, "out", d))
        for k in (1, 2):
            sfx.write_wav(os.path.join(tmp, "out", d, f"step_0{k}.wav"), blip)
    items = review.expand([os.path.join(tmp, "out", "**", "*.wav")])
    assert list(review.group(items)) == ["grass/step", "rock/step"], review.group(items)
    root = os.path.join(tmp, "rounds")
    review.snapshot(items, root)
    assert sorted(os.listdir(os.path.join(root, "v1", "rock"))) == ["step_01.wav", "step_02.wav"]
    sounds, _ = review.round_sounds(root, {})
    assert [s["name"] for s in sounds] == ["grass/step", "rock/step"] and len(sounds[1]["rounds"][0]["files"]) == 2
    r = subprocess.run([sys.executable, REVIEW, os.path.join(tmp, "out", "grass", "*.wav"), os.path.join(tmp, "out", "rock", "*.wav"),
                        "-o", os.path.join(tmp, "p.html")], capture_output=True, encoding="utf-8", errors="replace")
    assert r.returncode == 1 and "step_01" in r.stderr and "Traceback" not in r.stderr, r
print("ok review sub-folders")

# brackets in a rounds folder are literal; in a user glob they get a hint
with tempfile.TemporaryDirectory() as tmp:
    src = os.path.join(tmp, "coin.wav")
    sfx.write_wav(src, blip)
    root = os.path.join(tmp, "take[2]", "rounds")
    review.snapshot(review.expand([src]), root)
    assert [s["name"] for s in review.round_sounds(root, {})[0]] == ["coin"]
    r = subprocess.run([sys.executable, REVIEW, os.path.join(tmp, "take[2]", "rounds", "v1", "*.wav")], capture_output=True, encoding="utf-8", errors="replace")
    assert r.returncode == 1 and "[[]" in r.stderr, r
print("ok review brackets")

# a file the doctor cannot decode is "not measured" instead of ending the build; a non-audio file stops before any copy
with tempfile.TemporaryDirectory() as tmp:
    good, odd, junk = (os.path.join(tmp, n) for n in ("coin.wav", "odd.wav", "junk.wav"))
    sfx.write_wav(good, blip)
    with open(odd, "wb") as f:
        f.write(b"RIFF" + bytes(40))
    root = os.path.join(tmp, "rounds")
    r = subprocess.run([sys.executable, REVIEW, good, odd, "--snapshot", root], capture_output=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0 and "not measured" in open(os.path.join(root, "review.html"), encoding="utf-8").read(), r
    with open(junk, "w") as f:
        f.write("not audio")
    r = subprocess.run([sys.executable, REVIEW, good, junk, "--snapshot", root], capture_output=True, encoding="utf-8", errors="replace")
    assert r.returncode == 1 and "junk.wav: not a WAV" in r.stderr and review.round_dirs(root)[-1][0] == 1, r
print("ok review bad files")

# --record reads hand-edited or chat-formatted lines, and keeps lines about no sound of that round apart
assert review.parse_line("- coin: keep")[0] == "coin" and review.parse_line("**coin**: keep 7/10")[1]["score"] == 7
assert review.parse_line("**coin:** redo (thin)") == ("coin", {"line": "redo (thin)", "verdict": "redo", "score": None, "best": False, "notes": "thin"})
assert review.parse_line("2. jump: keep")[0] == "jump" and review.parse_line("#boss: keep")[0] == "#boss"
assert review.parse_line("# SFX review: round 2 · v2") is None
with tempfile.TemporaryDirectory() as tmp:
    os.makedirs(os.path.join(tmp, "v1"))
    for n in ("coin", "#boss"):
        sfx.write_wav(os.path.join(tmp, "v1", n + ".wav"), blip)
    got = review.record(tmp, "v1", "# t · v1\n- coin: keep\n#boss: redo\nOverall: all too loud\n")
    info = json.load(open(os.path.join(tmp, "rounds.json"), encoding="utf-8"))["v1"]
    assert sorted(got) == ["#boss", "coin"] and info["other"] == ["Overall: all too loud"], info
print("ok review --record lines")

# recording a round again replaces its verdicts (the page's Copy results always holds the full set)
with tempfile.TemporaryDirectory() as tmp:
    review.record(tmp, "v1", "coin: keep\njump: redo (thin)\n")
    review.record(tmp, "v1", "coin: keep 9/10\n")
    assert list(json.load(open(os.path.join(tmp, "rounds.json"), encoding="utf-8"))["v1"]["verdicts"]) == ["coin"]
print("ok review re-record")

# nits: variants only as a 01..N set, round folders keep their label, a file named like the next round, rounds.json shape
assert review.group(["a/x_02.wav", "a/x_03.wav"]) == {"x_02": ["a/x_02.wav"], "x_03": ["a/x_03.wav"]}
assert list(review.group(["a/x_01.wav", "a/x_02.wav", "a/x.wav"])) == ["x", "x_01", "x_02"]
with tempfile.TemporaryDirectory() as tmp:
    src = os.path.join(tmp, "coin.wav")
    sfx.write_wav(src, blip)
    root = os.path.join(tmp, "rounds")
    os.makedirs(os.path.join(root, "v007"))
    sfx.write_wav(os.path.join(root, "v007", "coin.wav"), blip)
    assert review.round_sounds(root, {})[1] == "v007"
    open(os.path.join(root, "v8"), "w").close()
    r = subprocess.run([sys.executable, REVIEW, src, "--snapshot", root], capture_output=True, encoding="utf-8", errors="replace")
    assert r.returncode == 1 and "not a round folder" in r.stderr, r
    os.remove(os.path.join(root, "v8"))
    with open(os.path.join(root, "rounds.json"), "w") as f:
        json.dump({"v007": {"changes": "louder"}}, f)
    r = subprocess.run([sys.executable, REVIEW, "--rounds", root], capture_output=True, encoding="utf-8", errors="replace")
    assert r.returncode == 1 and "v007.changes" in r.stderr and "Traceback" not in r.stderr, r
    os.remove(os.path.join(root, "rounds.json"))
    subprocess.run([sys.executable, REVIEW, "--rounds", root], capture_output=True, check=True)
    assert list(json.load(open(os.path.join(root, "measure.json"), encoding="utf-8"))) == ["v007/coin.wav"]  # relative, no user paths
print("ok review nits")
# Coin and coin are one file on Windows/macOS disks: a clash, not a silent overwrite
try:
    review.group(["a/Coin.wav", "b/coin.wav"])
    assert False, "case clash not caught"
except SystemExit:
    pass
print("ok review case clash")

# a snapshot that fails while copying leaves no half round behind
with tempfile.TemporaryDirectory() as tmp:
    src = os.path.join(tmp, "coin.wav")
    sfx.write_wav(src, blip)
    real_copy = review.shutil.copy2
    review.shutil.copy2 = lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device"))
    try:
        review.snapshot(review.expand([src]), os.path.join(tmp, "rounds"))
        raise AssertionError("snapshot did not fail")
    except SystemExit as ex:
        assert "No space left" in str(ex) and review.round_dirs(os.path.join(tmp, "rounds")) == [], ex
    finally:
        review.shutil.copy2 = real_copy
print("ok review snapshot cleanup")

# --png on a cached file draws the spectrogram without measuring it again
with tempfile.TemporaryDirectory() as tmp:
    src = os.path.join(tmp, "coin.wav")
    sfx.write_wav(src, blip)
    cache, calls = {}, []
    review.measure(src, False, cache)
    real = review.doctor.analyze
    review.doctor.analyze = lambda *a, **k: calls.append(1) or real(*a, **k)
    try:
        line, img = review.measure(src, True, cache)
    finally:
        review.doctor.analyze = real
    assert not calls and "LUFS" in line and img.startswith("data:image/png;base64,"), (calls, line)
print("ok review png from cache")


# doctor --ref: identical -> ~0, lowpassed -> darker, longer decay -> longer, expect.ref WARN/allow, missing ref -> clean error
def _noise(decay, lp=False, hits=1):
    rng = random.Random(1)
    x = [0.0] * int(0.6 * sfx.SR)
    for h in range(hits):
        for i in range(int(0.5 * sfx.SR)):
            if h * 8820 + i < len(x):
                x[h * 8820 + i] += rng.uniform(-1, 1) * math.exp(-i / sfx.SR / decay) * 0.5
    if lp:
        y = 0.0
        for i, v in enumerate(x):
            y += 0.2 * (v - y)
            x[i] = y * 2
    return x


_DOCTOR = os.path.join(os.path.dirname(SFX), "doctor.py")
with tempfile.TemporaryDirectory() as tmp:
    def wav(name, x):
        sfx.write_wav(os.path.join(tmp, name), x)
        return os.path.join(tmp, name)
    ref = wav("ref.wav", _noise(0.05))
    rd = doctor.ref_load(ref)

    def vs(x):
        m, _ = doctor.analyze(x, sfx.SR)
        return doctor.ref_compare(x, sfx.SR, m, rd)[:2]
    line, dist = vs(_noise(0.05))
    assert dist < 0.1 and "close match" in line, line
    line, dist = vs(_noise(0.05, lp=True))
    assert "darker" in line and dist > 3, line
    line, dist = vs(_noise(0.15))
    assert "decay" in line and "longer" in line, line
    line, dist = vs(_noise(0.05, hits=3))
    assert "3 hits vs 1" in line, line
    dark = wav("dark.wav", _noise(0.05, lp=True))
    r = subprocess.run([sys.executable, _DOCTOR, dark, "--ref", ref, "--ref-distance", "2", "--png"],
                       capture_output=True, encoding="utf-8", errors="replace")
    assert "ref: " in r.stdout and "over the limit" in r.stdout and os.path.getsize(os.path.join(tmp, "dark.png")) > 0, r.stdout + r.stderr
    r = subprocess.run([sys.executable, _DOCTOR, dark, "--ref", ref, "--ref-distance", "2", "--allow", "ref"],
                       capture_output=True, encoding="utf-8", errors="replace")
    assert "over the limit" not in r.stdout and "ref: " in r.stdout, r.stdout
    r = subprocess.run([sys.executable, _DOCTOR, ref, "--ref", os.path.join(tmp, "nope.wav")], capture_output=True, encoding="utf-8", errors="replace")
    assert r.returncode == 1 and "not found" in r.stderr and "Traceback" not in r.stderr, r.stderr

    os.makedirs(os.path.join(tmp, "p", "refs"))
    shutil.copy(ref, os.path.join(tmp, "p", "refs", "metal.wav"))
    patch = {"layers": [{"wave": "noise", "gain_db": -12, "env": {"attack": 0.001, "release": 0.3}}],
             "expect": {"ref": "refs/metal.wav", "ref_distance": 1.0}}
    pf = os.path.join(tmp, "p", "hit.json")

    def put():
        with open(pf, "w") as f:
            json.dump(patch, f)
    put()
    shutil.copy(pf, os.path.join(tmp, "p", "hit2.json"))
    r = run_sfx(os.path.join(tmp, "p", "*.json"), "-o", os.path.join(tmp, "o"))  # a glob prints the batch summary
    assert "over the limit" in r.stdout and " ref " in r.stdout.split("summary")[1], r.stdout + r.stderr
    patch["expect"]["allow"] = ["ref"]
    put()
    r = run_sfx(pf, "-o", os.path.join(tmp, "o"))
    assert "over the limit" not in r.stdout and r.returncode == 0, r.stdout + r.stderr
    patch["expect"]["ref"] = "refs/missing.wav"
    put()
    os.remove(os.path.join(tmp, "p", "hit2.json"))
    r = run_sfx(pf, "-o", os.path.join(tmp, "o"))
    assert r.returncode == 1 and "not found" in r.stderr and "Traceback" not in r.stderr, r.stderr
print("ok doctor --ref")


# doctor --ref, round 2: level match, sample rates, seeds, wording direction, short refs, batch, PNG width
def _burst(decay, lp=False, hits=1, seed=1, n=0.6, sub=0.0, sr=SR, attack=0.0):
    rng = random.Random(seed)
    x = [0.0] * int(n * sr)
    for h in range(hits):
        for i in range(int(0.5 * sr)):
            j = int(h * 0.2 * sr) + i
            if j < len(x):
                x[j] += rng.uniform(-1, 1) * math.exp(-i / sr / decay) * min(1.0, i / (attack * sr + 1)) * 0.5
    if lp:
        y = 0.0
        for i, v in enumerate(x):
            y += 0.2 * (v - y)
            x[i] = y * 2
    for i in range(len(x) if sub else 0):
        x[i] += sub * math.sin(2 * math.pi * 50 * i / sr) * math.exp(-i / sr / decay)
    return x


def _vs(x, ref_x, ref_sr=SR, sr=SR):
    with tempfile.TemporaryDirectory() as t:
        rp = os.path.join(t, "r.wav")
        sfx.write_wav(rp, ref_x) if ref_sr == SR else _write_sr(rp, ref_x, ref_sr)
        rd = doctor.ref_load(rp)
    m, _ = doctor.analyze(x, sr)
    return doctor.ref_compare(x, sr, m, rd)[:2]


def _write_sr(path, x, sr):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(int(max(-1, min(1, v)) * 32767).to_bytes(2, "little", signed=True) for v in x))


_base = _burst(0.05)
line, dist = _vs(_burst(0.05, lp=True), _base)
assert "darker" in line and "dB more" not in line, line  # a lowpass is darker, not "more low end"
line, dist = _vs(_burst(0.05, sub=0.5), _base)
assert "more below 200 Hz" in line and "darker" not in line and "less" not in line, line  # sub-bass shows at the low band only
line, dist = _vs(_burst(0.05, lp=True), _burst(0.05, lp=True, sub=0.5))
assert "less below 200 Hz" in line, line
line, dist = _vs(_base, _burst(0.05, lp=True))
assert "brighter" in line, line
line, dist = _vs(_base, _burst(0.05, sr=22050), 22050)
assert dist < 2.5 and "close match" in line, (line, dist)  # same sound, ref at another sample rate
line, dist = _vs(_burst(0.01, seed=3, n=0.06), _burst(0.01, seed=2, n=0.06))
assert dist < 4 and "close match" in line, (line, dist)  # 60 ms of noise: seed variation, no phantom low end
line, dist = _vs(_burst(0.05, hits=1), _burst(0.05, hits=3))
assert "1 hit vs 3 (2 too few)" in line, line
line, dist = _vs(_burst(0.05, hits=3), _burst(0.05, hits=1))
assert "3 hits vs 1 (2 too many)" in line, line
line, dist = _vs(_burst(0.05, attack=0.03), _base)
assert "attack" in line and "slower" in line, line
line, dist = _vs(_base, _burst(0.05, attack=0.03))
assert "attack" in line and "faster" in line, line
line, dist = _vs(_burst(0.15), _base)
assert "longer" in line, line
line, dist = _vs(_base, _burst(0.15))
assert "shorter" in line, line
line, dist = _vs(_base, [v for v in _burst(0.005, n=0.04)])  # a 40 ms click as the ref is accepted
assert line.startswith("ref: "), line
line, dist = _vs(_burst(0.004, lp=True, n=0.015), _burst(0.004, n=0.015))  # a lowpassed 15 ms click is darker, not "more"
assert "darker" in line and "dB more" not in line, line

with tempfile.TemporaryDirectory() as tmp:
    rp = os.path.join(tmp, "r22.wav")
    _write_sr(rp, _burst(0.05, sr=22050), 22050)
    op = os.path.join(tmp, "o.wav")
    sfx.write_wav(op, _base)
    r = subprocess.run([sys.executable, _DOCTOR, op, "--ref", rp, "--png"], capture_output=True, encoding="utf-8", errors="replace")
    with open(os.path.join(tmp, "o.png"), "rb") as f:
        assert int.from_bytes(f.read(24)[16:20], "big") == 520, r.stdout + r.stderr  # 400 columns + 120 strip
    r = subprocess.run([sys.executable, _DOCTOR, op, "--ref-distance", "2"], capture_output=True, encoding="utf-8", errors="replace")
    assert r.returncode == 2 and "--ref" in r.stderr, r.stderr
    r = subprocess.run([sys.executable, _DOCTOR, op, "--ref", rp, "--ref-distance", "-1"], capture_output=True, encoding="utf-8", errors="replace")
    assert r.returncode == 2, r.stderr
    # one patch has a missing ref, the other renders anyway
    os.makedirs(os.path.join(tmp, "p"))
    for nm, rf in (("a_bad", "gone.wav"), ("b_ok", "../r22.wav")):
        with open(os.path.join(tmp, "p", nm + ".json"), "w") as f:
            json.dump({"layers": [{"wave": "noise", "gain_db": -12, "env": {"attack": 0.001, "release": 0.3}}],
                       "expect": {"ref": rf}}, f)
    r = run_sfx(os.path.join(tmp, "p", "*.json"), "-o", os.path.join(tmp, "o2"))
    assert r.returncode == 1 and "gone.wav" in r.stderr and os.path.exists(os.path.join(tmp, "o2", "b_ok.wav")), r.stdout + r.stderr
    assert "total: 1 sound" in r.stdout, r.stdout
    with open(os.path.join(tmp, "p", "c_empty.json"), "w") as f:
        json.dump({"layers": [{"wave": "sine"}], "expect": {"ref": ""}}, f)
    r = run_sfx(os.path.join(tmp, "p", "c_empty.json"), "-o", os.path.join(tmp, "o3"))
    assert r.returncode == 1 and "expect.ref" in r.stderr, r.stderr
print("ok doctor --ref round 2")

# command-line robustness (package A): helpers for the checks below
_SCR = os.path.dirname(doctor.__file__)


def _run(script, *args, env=None):
    e = dict(os.environ, **(env or {}))
    return subprocess.run([sys.executable, os.path.join(_SCR, script), *args], capture_output=True, encoding="utf-8", errors="replace", env=e)


def _tone(path, n=4410):
    sfx.write_wav(path, [0.5 * math.sin(i * 0.1) * (1 - i / n) for i in range(n)])


# doctor and slice expand globs themselves (PowerShell and quoted globs arrive unexpanded); bad paths fail cleanly
with tempfile.TemporaryDirectory() as tmp:
    os.makedirs(os.path.join(tmp, "dir"))
    for nm in ("s1a", "s1b"):
        _tone(os.path.join(tmp, nm + ".wav"))
    r = _run("doctor.py", os.path.join(tmp, "s1*.wav"))
    assert r.returncode == 0 and r.stdout.count("s1a.wav") == 1 and "s1b.wav" in r.stdout, r.stdout + r.stderr
    r = _run("doctor.py", os.path.join(tmp, "s1a.wav"), os.path.join(tmp, "gone.wav"), os.path.join(tmp, "dir"),
             os.path.join(tmp, "none*.wav"), os.path.join(tmp, "s1b.wav"))
    assert r.returncode == 1 and "Traceback" not in r.stderr and "gone.wav" in r.stderr and "none*.wav" in r.stderr, r.stderr
    assert "s1a.wav" in r.stdout and "s1b.wav" in r.stdout, r.stdout  # the good files are still measured
    r = _run("slice.py", os.path.join(tmp, "s1*.wav"), "--list")
    assert r.returncode == 0 and " hits" in r.stdout, r.stdout + r.stderr
    r = _run("slice.py", os.path.join(tmp, "gone.wav"), "--list")
    assert r.returncode == 1 and "Traceback" not in r.stderr and "gone.wav" in r.stderr, r.stderr
print("ok doctor/slice globs and bad paths")

# a file that needs ffmpeg (or is not audio) is reported for that file; the rest of the run goes on
with tempfile.TemporaryDirectory() as tmp:
    a, b, junk = (os.path.join(tmp, n) for n in ("a.wav", "b.wav", "x.ogg"))
    _tone(a)
    _tone(b)
    with open(junk, "wb") as f:
        f.write(b"not audio")
    r = _run("doctor.py", a, junk, b)
    assert r.returncode == 1 and "Traceback" not in r.stderr and "x.ogg" in r.stderr, r.stderr
    assert "a.wav" in r.stdout and "b.wav" in r.stdout, r.stdout
    old = os.environ["PATH"]
    os.environ["PATH"] = ""  # no ffmpeg
    try:
        doctor.ffmpeg_decode(junk)
        raise AssertionError("decoded without ffmpeg")
    except doctor.AudioError as e:
        assert "needs ffmpeg" in str(e) and "any sample rate" in str(e), e
    finally:
        os.environ["PATH"] = old
    os.makedirs(os.path.join(tmp, "p"))
    for nm, layer in (("a_bad", {"wave": "sample", "file": junk}), ("b_ok", {"wave": "sine"})):
        with open(os.path.join(tmp, "p", nm + ".json"), "w") as f:
            json.dump({"layers": [layer]}, f)
    r = _run("sfx.py", os.path.join(tmp, "p", "*.json"), "-o", os.path.join(tmp, "o"))
    assert r.returncode == 1 and "x.ogg" in r.stderr and os.path.exists(os.path.join(tmp, "o", "b_ok.wav")), r.stdout + r.stderr
print("ok undecodable file does not end the run")

# 24-bit extensible and float WAVs are read without ffmpeg, and a non-44.1 kHz WAV is resampled without it
import struct  # noqa: E402


def _riff(path, vals, kind, bits, sr, ch=1, extensible=False):
    w = bits // 8
    if kind == 3:
        raw = struct.pack(f"<{len(vals)}{'f' if w == 4 else 'd'}", *vals)
    else:
        raw = b"".join(int(v * (2 ** (bits - 1) - 1)).to_bytes(w, "little", signed=True) for v in vals)
    fmt = struct.pack("<HHIIHH", 0xFFFE if extensible else kind, ch, sr, sr * ch * w, ch * w, bits)
    if extensible:
        fmt += struct.pack("<HHIH", 22, bits, 3, kind) + b"\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(raw)) + b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
                + b"data" + struct.pack("<I", len(raw)) + raw)


with tempfile.TemporaryDirectory() as tmp:
    sig = [0.5 * math.sin(i * 0.05) for i in range(4800)]
    for name, kind, bits, ext in (("p24x", 1, 24, True), ("f32", 3, 32, False), ("f64x", 3, 64, True), ("p16", 1, 16, False)):
        p = os.path.join(tmp, name + ".wav")
        _riff(p, sig, kind, bits, 48000, extensible=ext)
        got, sr, ch = doctor.read_wav(p)
        assert (sr, ch, len(got)) == (48000, 1, 4800) and max(abs(a - b) for a, b in zip(got, sig)) < 1e-3, (name, sr, ch, len(got))
    old = os.environ["PATH"]
    os.environ["PATH"] = ""  # no ffmpeg: 48 kHz must still load at 44.1 kHz
    try:
        at = doctor.read_wav_at(os.path.join(tmp, "p24x.wav"), 44100)
        assert abs(len(at) - 4410) <= 1 and max(abs(at[i] - 0.5 * math.sin(i * 48000 / 44100 * 0.05)) for i in range(50, 4300, 50)) < 0.01
        assert doctor.resample([], 48000, 44100) == [] and len(doctor.resample([1.0], 48000, 44100)) == 1
    finally:
        os.environ["PATH"] = old
print("ok float/24-bit/extensible WAVs and resampling without ffmpeg")

# doctor.py --lufs -20:-14 (negative range) works with a space and with '='
assert doctor.glue_ranges(["a.wav", "--lufs", "-20:-14", "--png", "--duration", "0.1:0.5"]) == \
    ["a.wav", "--lufs=-20:-14", "--png", "--duration=0.1:0.5"]
with tempfile.TemporaryDirectory() as tmp:
    w = os.path.join(tmp, "n.wav")
    _tone(w)
    for form in (["--lufs", "-60:-5"], ["--lufs=-60:-5"]):
        r = _run("doctor.py", w, *form)
        assert "error" not in r.stderr and "Traceback" not in r.stderr and "LUFS" in r.stdout, r.stdout + r.stderr
print("ok doctor negative A:B ranges")

# doctor --png-dir: PNGs go to that folder, nothing is written next to the audio
with tempfile.TemporaryDirectory() as tmp:
    w = os.path.join(tmp, "audio", "z.wav")
    os.makedirs(os.path.dirname(w))
    _tone(w)
    r = _run("doctor.py", w, "--png-dir", os.path.join(tmp, "pv", "sub"))
    assert r.returncode == 0 and os.path.exists(os.path.join(tmp, "pv", "sub", "z.png")), r.stdout + r.stderr
    assert os.listdir(os.path.dirname(w)) == ["z.wav"]
print("ok doctor --png-dir")

# freesound: `license` as a name or as a URL, clean errors, integer ids (stubbed: no network)
import contextlib  # noqa: E402
import io  # noqa: E402
import urllib.error  # noqa: E402

CC0_URL, CC0_NAME, BY_URL = ("https://creativecommons.org/publicdomain/zero/1.0/", "Creative Commons 0",
                             "https://creativecommons.org/licenses/by-nc/4.0/")
assert freesound.is_cc0(CC0_URL) and freesound.is_cc0(CC0_NAME) and not freesound.is_cc0(BY_URL) and not freesound.is_cc0("Attribution")
assert [freesound.license_label(v) for v in (CC0_URL, CC0_NAME, BY_URL, "Attribution NonCommercial", "Attribution", "Sampling+")] == ["CC0", "CC0", "by-nc", "by-nc", "by", "sampling+"]
snd = {"id": 7, "name": "Hoof", "duration": 1.5, "avg_rating": 4.0, "num_ratings": 3, "num_downloads": 9, "tags": ["a"],
       "username": "u", "url": "https://freesound.org/s/7/", "previews": {"preview-hq-ogg": "http://x/7.ogg"}}
name_col = []  # the name column must not move with the license text
for lic in (CC0_URL, CC0_NAME, BY_URL, "Attribution NonCommercial ShareAlike"):
    freesound.call = lambda path, lic=lic, **p: {"results": [dict(snd, license=lic)]} if path == "/search/" else dict(snd, license=lic)
    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    old_argv, sys.argv = sys.argv, ["freesound.py", "search", "hoof"]
    with contextlib.redirect_stdout(out):
        freesound.main()
        out.flush()
        shown = out.buffer.getvalue().decode()
    sys.argv = old_argv
    assert ("CC0" in shown) == (lic in (CC0_URL, CC0_NAME)) and "Hoof" in shown, (lic, shown)
    name_col.append(shown.index("Hoof"))
    assert len(set(name_col)) == 1, (lic, shown)
    with tempfile.TemporaryDirectory() as tmp:
        freesound.download = lambda url, path: open(path, "wb").close()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            freesound.get([7], tmp)
        assert ("not CC0" in buf.getvalue()) == (lic not in (CC0_URL, CC0_NAME)), (lic, buf.getvalue())
r = _run("freesound.py", "get", "abc")
assert r.returncode == 2 and "invalid int" in r.stderr, r.stderr
# a bad key and a dead network are one clean line, and the key is never printed (a fresh module: `call` above is stubbed)
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("freesound_real", os.path.join(_SCR, "freesound.py"))
fs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fs)
real_open, real_key = urllib.request.urlopen, os.environ.get("FREESOUND_API_KEY")
os.environ["FREESOUND_API_KEY"] = "SECRETKEY123"
try:
    for exc, want in ((urllib.error.HTTPError("u", 401, "Unauthorized", None, None), "refused the API key"),
                      (urllib.error.URLError("timed out"), "cannot reach Freesound: timed out")):
        def boom(*a, exc=exc, **k):
            raise exc
        urllib.request.urlopen = boom
        for fn in (lambda: fs.call("/search/"), lambda: fs.download("http://x/a.ogg", os.path.join(tempfile.gettempdir(), "dl_probe.ogg"))):
            try:
                fn()
                raise AssertionError("no error")
            except SystemExit as e:
                assert "SECRETKEY123" not in str(e.code) and isinstance(e.code, str), e.code
                assert want in str(e.code) or "download of" in str(e.code), e.code
finally:
    urllib.request.urlopen = real_open
    os.environ.pop("FREESOUND_API_KEY") if real_key is None else os.environ.update(FREESOUND_API_KEY=real_key)
assert not os.path.exists(os.path.join(tempfile.gettempdir(), "dl_probe.ogg"))
print("ok freesound licenses, ids and errors")

# doctor and preview survive file names a cp1252 console cannot print
with tempfile.TemporaryDirectory() as tmp:
    odd = os.path.join(tmp, "café ☆ コイン.wav")
    _tone(odd)
    r = _run("doctor.py", odd, env={"PYTHONIOENCODING": "cp1252"})
    assert r.returncode == 0 and "Traceback" not in r.stderr, r.stderr
    r = _run("preview.py", odd, "-o", os.path.join(tmp, "pv.wav"), env={"PYTHONIOENCODING": "cp1252"})
    assert r.returncode == 0 and "Traceback" not in r.stderr and os.path.exists(os.path.join(tmp, "pv.wav")), r.stderr
print("ok doctor/preview print odd file names")

# slice: bad --pick values and "no hits" end with a message and exit 1, not a traceback or a silent exit 0
with tempfile.TemporaryDirectory() as tmp:
    rec = [0.0] * (sfx.SR * 2)
    for t in (0.3, 0.9):
        for i in range(2000):
            rec[int(t * sfx.SR) + i] += rng.uniform(-1, 1) * 0.8 * (1 - i / 2000) ** 3
    src, quiet = os.path.join(tmp, "rec.wav"), os.path.join(tmp, "quiet.wav")
    sfx.write_wav(src, rec)
    sfx.write_wav(quiet, [0.0] * sfx.SR)
    for pick in ("0:99", "0-1", "x", "0:"):
        r = _run("slice.py", src, "-o", os.path.join(tmp, "o"), "--pick", pick)
        assert r.returncode == 1 and "Traceback" not in r.stderr and "--pick" in r.stderr, (pick, r.stderr)
    r = _run("slice.py", quiet, "-o", os.path.join(tmp, "o"))
    assert r.returncode == 1 and "0 hits" in r.stdout and not os.path.exists(os.path.join(tmp, "o")), r.stdout + r.stderr
    assert _run("slice.py", quiet, "--list").returncode == 0
    r = _run("slice.py", src, "-o", os.path.join(tmp, "o"), "--pick", "0:0", "--count", "1")
    assert r.returncode in (0, 1) and os.path.exists(os.path.join(tmp, "o", "hit_01.wav")), r.stdout + r.stderr
print("ok slice --pick and no-hit exits")

# doctor --png on a file with no samples: the FAIL line, no crash
with tempfile.TemporaryDirectory() as tmp:
    e = os.path.join(tmp, "empty.wav")
    sfx.write_wav(e, [])
    r = _run("doctor.py", e, "--png")
    assert r.returncode == 1 and "silent" in r.stdout and "Traceback" not in r.stderr, r.stdout + r.stderr
print("ok doctor --png on an empty file")

# doctor: a range flag without A:B is a usage error, not a traceback
for bad_range in ("0.3", "a:b", "1:2:3", ""):
    r = _run("doctor.py", "x.wav", "--duration", bad_range)
    assert r.returncode == 2 and "expects A:B" in r.stderr and "Traceback" not in r.stderr, (bad_range, r.stderr)
print("ok doctor range flag errors")

# doctor names the channel count it folded to mono
with tempfile.TemporaryDirectory() as tmp:
    for ch, word in ((2, "stereo file"), (6, "6-channel file")):
        w = os.path.join(tmp, f"c{ch}.wav")
        _riff(w, [0.4 * math.sin(i * 0.1) * (1 - i / (4410 * ch)) for i in range(4410 * ch)], 1, 16, 44100, ch=ch)
        r = _run("doctor.py", w)
        assert f"INFO {word} analyzed as mono sum" in r.stdout, r.stdout + r.stderr
print("ok doctor channel-count note")

# slice on a source shorter than one envelope frame: 0 hits, no crash
assert slicer.detect([0.5], 0.06, 0.3) == [] and slicer.detect([], 0.06, 0.3) == []
print("ok slice on a 1-sample source")

# preview --repeat 0 is a usage error
with tempfile.TemporaryDirectory() as tmp:
    w = os.path.join(tmp, "p.wav")
    _tone(w)
    r = _run("preview.py", w, "--repeat", "0", "-o", os.path.join(tmp, "o.wav"))
    assert r.returncode == 2 and "--repeat" in r.stderr and "Traceback" not in r.stderr, r.stderr
print("ok preview --repeat 0")

# preview opens a literal take[2].wav, still expands globs, and says so when nothing matches
with tempfile.TemporaryDirectory() as tmp:
    lit = os.path.join(tmp, "take[2].wav")
    _tone(lit)
    r = _run("preview.py", lit, "-o", os.path.join(tmp, "o.wav"))
    assert r.returncode == 0 and os.path.exists(os.path.join(tmp, "o.wav")), r.stdout + r.stderr
    r = _run("preview.py", os.path.join(tmp, "take*.wav"), "-o", os.path.join(tmp, "o2.wav"))
    assert r.returncode == 0 and "(1 files)" in r.stdout, r.stdout + r.stderr
    r = _run("preview.py", os.path.join(tmp, "nope*.wav"), "-o", os.path.join(tmp, "o3.wav"))
    assert r.returncode == 1 and "no files match" in r.stderr and "Traceback" not in r.stderr, r.stderr
    r = _run("preview.py", os.path.join(tmp, "gone.wav"), "-o", os.path.join(tmp, "o3.wav"))
    assert r.returncode == 1 and "no files match" in r.stderr and "Traceback" not in r.stderr, r.stderr
print("ok preview literal names")

# freesound download: a cut-off body (short Content-Length, IncompleteRead, Ctrl-C) leaves no file and is never "saved"
import http.client  # noqa: E402


class _Resp:
    def __init__(self, chunks, length, fail=None):
        self.chunks, self.headers, self.fail = list(chunks), ({"Content-Length": str(length)} if length is not None else {}), fail

    def read(self, n=-1):
        if self.chunks:
            return self.chunks.pop(0)
        if self.fail:
            raise self.fail
        return b""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "s.ogg")
    for resp, kind in ((_Resp([b"x" * 10], 5000), SystemExit), (_Resp([b"x" * 10], None, http.client.IncompleteRead(b"x", 9)), SystemExit),
                       (_Resp([b"x" * 10], None, KeyboardInterrupt()), KeyboardInterrupt)):
        urllib.request.urlopen = lambda *a, resp=resp, **k: resp
        try:
            fs.download("http://x/s.ogg", target)
            raise AssertionError("cut-off download accepted")
        except kind as e:
            assert kind is KeyboardInterrupt or "failed" in str(e.code), e
        finally:
            urllib.request.urlopen = real_open
        assert os.listdir(tmp) == [], os.listdir(tmp)
    urllib.request.urlopen = lambda *a, **k: _Resp([b"x" * 10], 10)
    try:
        fs.download("http://x/s.ogg", target)
    finally:
        urllib.request.urlopen = real_open
    assert os.listdir(tmp) == ["s.ogg"] and os.path.getsize(target) == 10
    # get() on a cut-off download: no "saved", no credits line
    freesound.call = lambda path, **p: dict(snd, license=CC0_NAME)
    freesound.download = fs.download
    urllib.request.urlopen = lambda *a, **k: _Resp([b"x"], 99)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            freesound.get([7], os.path.join(tmp, "out"))
        raise AssertionError("get went on")
    except SystemExit:
        pass
    finally:
        urllib.request.urlopen = real_open
    assert "saved" not in buf.getvalue() and not os.path.exists(os.path.join(tmp, "out", "CREDITS.md")), buf.getvalue()
print("ok freesound cut-off downloads")

# resampler: no aliasing going down, flat passband, 44.1 kHz untouched, same result with and without ffmpeg
def _rms(v):
    return math.sqrt(sum(a * a for a in v) / len(v))


def _tone_hz(hz, sr, n):
    return [0.5 * math.sin(2 * math.pi * hz * i / sr) for i in range(n)]


mid = slice(400, -400)
assert _rms(doctor.resample(_tone_hz(30000, 96000, 9600), 96000, 44100)[mid]) < 0.5 * 0.707 * 0.01  # 30 kHz is above the new Nyquist: > 40 dB down
for hz, sr in ((10000, 96000), (18000, 48000), (1000, 22050)):
    r = _rms(doctor.resample(_tone_hz(hz, sr, sr // 5), sr, 44100)[mid]) / (0.5 * 0.707)
    assert abs(20 * math.log10(r)) < 0.5, (hz, sr, r)
sq = _tone_hz(440, 44100, 2000)
assert doctor.resample(sq, 44100, 44100) == sq
with tempfile.TemporaryDirectory() as tmp:
    w = os.path.join(tmp, "n96.wav")
    _riff(w, _tone_hz(3000, 96000, 4800), 3, 32, 96000, ch=1)
    with_ff = doctor.read_wav_at(w, 44100)
    os.environ["PATH"], keep = "", os.environ["PATH"]
    try:
        assert doctor.read_wav_at(w, 44100) == with_ff
    finally:
        os.environ["PATH"] = keep
print("ok windowed-sinc resampler")

# expand(): one file spelled three ways is measured once, order ignores case, a bad [ glob gets the hint
with tempfile.TemporaryDirectory() as tmp:
    os.makedirs(os.path.join(tmp, "fmt"))
    for nm in ("b.wav", "A.wav", "a2.wav"):
        _tone(os.path.join(tmp, "fmt", nm))
    f = os.path.join(tmp, "fmt")
    got, miss = doctor.expand([os.path.join(f, "A.wav"), os.path.join(f, ".", "A.wav"), os.path.join(f, "*.wav")])
    assert [os.path.basename(p) for p in got] == ["A.wav", "a2.wav", "b.wav"] and not miss, got
    assert "[[]" in doctor.no_match("take[2]/*.wav") and "[[]" not in doctor.no_match("take/*.wav")
    r = _run("doctor.py", os.path.join(f, "A.wav"), os.path.join(f, ".", "A.wav"), os.path.join(f, "A*.wav"))
    assert r.stdout.count("A.wav") == 1, r.stdout
print("ok doctor expand dedupe")

# doctor: hit.wav in two folders keeps both PNGs and tells them apart in the header
with tempfile.TemporaryDirectory() as tmp:
    for sub in ("a", "b"):
        os.makedirs(os.path.join(tmp, "col", sub))
        _tone(os.path.join(tmp, "col", sub, "hit.wav"))
    r = _run("doctor.py", os.path.join(tmp, "col", "*", "hit.wav"), "--png-dir", os.path.join(tmp, "pv"))
    assert r.returncode == 0, r.stderr
    assert all(os.path.exists(os.path.join(tmp, "pv", s, "hit.png")) for s in "ab"), os.listdir(os.path.join(tmp, "pv"))
    assert os.path.join("a", "hit.wav") in r.stdout and os.path.join("b", "hit.wav") in r.stdout, r.stdout
print("ok doctor png-dir with clashing names")

# a folder where a file belongs: "is a folder, pass a glob", not "Permission denied"
with tempfile.TemporaryDirectory() as tmp:
    os.makedirs(os.path.join(tmp, "adir"))
    for script in ("doctor.py", "slice.py"):
        r = _run(script, os.path.join(tmp, "adir"))
        assert r.returncode == 1 and "is a folder, pass a glob like" in r.stderr + r.stdout and "/*.wav" in r.stderr, (script, r.stderr)
        assert "Permission" not in r.stderr and "Traceback" not in r.stderr, r.stderr
print("ok folder argument message")

# riff_pcm: RF64 data size from ds64, a foreign extensible GUID goes to ffmpeg, sample rate 0 is a clean error
with tempfile.TemporaryDirectory() as tmp:
    pcm = struct.pack("<8h", 0, 1000, -1000, 2000, -2000, 3000, -3000, 0)
    fmt16 = struct.pack("<HHIIHH", 1, 1, 44100, 88200, 2, 16)
    p = os.path.join(tmp, "rf64.wav")
    with open(p, "wb") as f:
        f.write(b"RF64" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE" + b"ds64" + struct.pack("<IQQQI", 28, 0, len(pcm), 8, 0)
                + b"fmt " + struct.pack("<I", 16) + fmt16 + b"data" + struct.pack("<I", 0xFFFFFFFF) + pcm)
    got = doctor.riff_pcm(p)
    assert got and len(got[0]) == 8 and got[1:] == (44100, 1), got
    p = os.path.join(tmp, "guid.wav")
    _riff(p, [0.1] * 8, 1, 16, 44100, extensible=True)
    raw = bytearray(open(p, "rb").read())
    assert doctor.riff_pcm(p)
    raw[raw.index(b"\x10\x00\x80\x00\x00\xaa") + 1] = 0x11  # not the standard sub-format GUID
    open(p, "wb").write(bytes(raw))
    assert doctor.riff_pcm(p) is None
    p = os.path.join(tmp, "sr0.wav")
    _riff(p, [0.1] * 8, 1, 16, 0)
    try:
        doctor.riff_pcm(p)
        raise AssertionError("sample rate 0 accepted")
    except doctor.AudioError as e:
        assert "sample rate 0" in str(e), e
    r = _run("doctor.py", p)
    assert r.returncode == 1 and "sample rate 0" in r.stderr and "Traceback" not in r.stderr, r.stderr
print("ok riff_pcm RF64, GUID, sample rate 0")

# reading: exact values for 16-bit mono/stereo (the fast paths give what v / 32768 and sum()/ch would)
with tempfile.TemporaryDirectory() as tmp:
    p = os.path.join(tmp, "st.wav")
    with wave.open(p, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(struct.pack("<6h", 1000, -3000, 32767, -32768, 5, 6))
    assert doctor.read_wav(p)[0] == [(1000 / 32768 + -3000 / 32768) / 2, (32767 / 32768 + -32768 / 32768) / 2, (5 / 32768 + 6 / 32768) / 2]
    assert doctor.to_mono([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0], 3) == [2.0, 5.0]  # a trailing partial frame is dropped
print("ok doctor read fast paths")

# doctor.main and preview.main run with a captured stdout (no .reconfigure), e.g. from another program
import preview  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    w = os.path.join(tmp, "cap.wav")
    _tone(w)
    for mod, argv in ((doctor, ["doctor.py", w]), (preview, ["preview.py", w, "-o", os.path.join(tmp, "cap_out.wav")])):
        old_argv, sys.argv = sys.argv, argv
        try:
            with contextlib.redirect_stdout(io.StringIO()) as cap:
                try:
                    mod.main()
                except SystemExit as e:
                    assert not e.code, e.code
            assert "cap" in cap.getvalue(), cap.getvalue()
        finally:
            sys.argv = old_argv
print("ok main with a captured stdout")

# review.measure: an undecodable file is "not measured", not a crash
import review  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    bad_ogg = os.path.join(tmp, "bad.ogg")
    with open(bad_ogg, "wb") as f:
        f.write(b"OggS" + b"\x00" * 20)
    with contextlib.redirect_stdout(io.StringIO()):
        assert review.measure(bad_ogg, False) == ("not measured", None)
print("ok review.measure on an undecodable file")

# riff_pcm: 8-bit, 32-bit int, an odd-sized chunk with its pad byte, chunks before data, truncated files
def _chunk(tag, body, size=None):
    return tag + struct.pack("<I", len(body) if size is None else size) + body + (b"\x00" if len(body) % 2 else b"")


def _wavfile(path, bits, data, before=b"", size=None, sr=44100):
    fmt = struct.pack("<HHIIHH", 1, 1, sr, sr * bits // 8, bits // 8, bits)
    body = b"WAVE" + before + _chunk(b"fmt ", fmt) + b"data" + struct.pack("<I", len(data) if size is None else size) + data
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", len(body)) + body)
    return doctor.riff_pcm(path)


with tempfile.TemporaryDirectory() as tmp:
    p = os.path.join(tmp, "t.wav")
    assert _wavfile(p, 8, bytes([128, 255, 0]))[0] == [0.0, 127 / 128, -1.0]
    assert _wavfile(p, 32, struct.pack("<2i", 2 ** 30, -2 ** 31))[0] == [0.5, -1.0]
    pcm = struct.pack("<3h", 16384, -16384, 0)
    assert _wavfile(p, 16, pcm, before=_chunk(b"junk", b"abc"))[0] == [0.5, -0.5, 0.0]  # 3 bytes + 1 pad byte
    assert _wavfile(p, 16, pcm, before=_chunk(b"LIST", b"INFOISFT" + struct.pack("<I", 4) + b"abcd"))[0] == [0.5, -0.5, 0.0]
    assert _wavfile(p, 16, pcm, size=100)[0] == [0.5, -0.5, 0.0]  # header promises more than the file holds
    assert _wavfile(p, 16, pcm + b"\x01", size=7)[0] == [0.5, -0.5, 0.0]  # and a cut in the middle of a sample
    assert _wavfile(p, 16, b"")[0] == []
    with open(p, "wb") as f:
        f.write(b"RIFF\x00\x00\x00\x00WAVE")  # no fmt, no data
    assert doctor.riff_pcm(p) is None
    with open(p, "wb") as f:
        f.write(b"OggS" + b"\x00" * 40)
    assert doctor.riff_pcm(p) is None
print("ok riff_pcm formats and chunk layouts")

# doctor --set: the off-the-set warning names the folder when two files share a name
with tempfile.TemporaryDirectory() as tmp:
    for sub, amp in (("a", 0.5), ("b", 0.5), ("c", 0.02)):
        os.makedirs(os.path.join(tmp, sub))
        sfx.write_wav(os.path.join(tmp, sub, "hit.wav"), [amp * math.sin(i * 0.1) * (1 - i / 4410) for i in range(4410)])
    r = _run("doctor.py", os.path.join(tmp, "*", "hit.wav"), "--set")
    assert "WARN " + os.path.join("c", "hit.wav") + " is" in r.stdout, r.stdout
print("ok doctor --set labels")

# preview: an undecodable input is one line and exit 1
with tempfile.TemporaryDirectory() as tmp:
    junk = os.path.join(tmp, "x.ogg")
    with open(junk, "wb") as f:
        f.write(b"OggS" + b"\x00" * 20)
    r = _run("preview.py", junk, "-o", os.path.join(tmp, "o.wav"))
    assert r.returncode == 1 and "x.ogg" in r.stderr and "Traceback" not in r.stderr and len(r.stderr.strip().splitlines()) == 1, r.stderr
    assert not os.path.exists(os.path.join(tmp, "o.wav"))
print("ok preview undecodable input")

# hit.wav and hit.ogg in one folder: two PNGs that keep their extension, for --png and --png-dir
with tempfile.TemporaryDirectory() as tmp:
    d = os.path.join(tmp, "au")
    os.makedirs(d)
    _tone(os.path.join(d, "hit.wav"))
    subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(d, "hit.wav"), os.path.join(d, "hit.ogg")], check=False)
    if os.path.exists(os.path.join(d, "hit.ogg")):
        r = _run("doctor.py", os.path.join(d, "hit.*"), "--png")
        assert r.returncode == 0 and {"hit.wav.png", "hit.ogg.png"} <= set(os.listdir(d)) and "hit.png" not in os.listdir(d), (os.listdir(d), r.stderr)
        r = _run("doctor.py", os.path.join(d, "hit.*"), "--png-dir", os.path.join(tmp, "pv"))
        assert sorted(os.listdir(os.path.join(tmp, "pv"))) == ["hit.ogg.png", "hit.wav.png"], os.listdir(os.path.join(tmp, "pv"))
    _tone(os.path.join(d, "solo.wav"))
    _run("doctor.py", os.path.join(d, "solo.wav"), "--png")
    assert "solo.png" in os.listdir(d)  # no clash: the usual name
print("ok png names when stems clash")

# v0.7 textures: grains (Poisson micro-events), gust, render.loop crossfade
import time  # noqa: E402


def _db_rms(v):
    return 10 * math.log10(sum(s * s for s in v) / len(v) + 1e-20)


_g = {"rate": 100, "shape": "click", "gain_db": 0}
_a = sfx.grains(_g, 10 * SR, 1.0, random.Random(1))
assert _a == sfx.grains(_g, 10 * SR, 1.0, random.Random(1)), "grains not deterministic per seed"
assert _a != sfx.grains(_g, 10 * SR, 1.0, random.Random(2)), "grains ignore the seed"
_hits = sum(1 for v in _a if v)
assert 1000 - 100 < _hits < 1000 + 100, _hits  # Poisson: 1000 expected, sd ~32
_c = sfx.grains({**_g, "rate": [[0, 0], [5, 0], [5, 200], [10, 200]]}, 10 * SR, 1.0, random.Random(3))
assert not any(_c[: 5 * SR]) and 1000 - 100 < sum(1 for v in _c[5 * SR:] if v) < 1000 + 100, "rate curve not followed"
# a curve that starts near 0 still follows the curve (gaps were once drawn at the rate of the previous event: a
# 0.2/s start meant a ~5 s first gap, so 0-30 events here instead of ~229). Expected: integral of the log-interpolated
# curve, 0.2 * 999 / ln(1000) = 28.9 in the first second, + 200 in the second.
_ramp = {**_g, "rate": [[0, 0.2], [1, 200], [2, 200]]}
_counts = [sum(1 for v in sfx.grains(_ramp, 2 * SR, 1.0, random.Random(k)) if v) for k in range(10)]
assert all(229 - 60 < c < 229 + 60 for c in _counts) and abs(sum(_counts) / 10 - 229) < 20, _counts
for _shape in ("noise", "ping", "chirp"):  # every shape sounds, starts quiet enough not to click, stays finite
    _x = sfx.grains({"rate": 20, "shape": _shape, "length": 0.02}, SR, 1.0, random.Random(4))
    assert any(_x) and all(abs(v) < 20 for v in _x), _shape
# one event of each shape, alone: ping and chirp start at 0, every shape ends at or below -50 dB of its own peak (a
# chirp with a `length` shorter than its ring was cut mid-ring: last sample 0.35, then 0, a click per bubble)
for _shape, _extra in (("noise", {}), ("ping", {}), ("chirp", {}), ("chirp", {"length": 0.02}), ("chirp", {"length": [0.005, 0.03]})):
    _x = sfx.grains({"rate": 5, "shape": _shape, "freq": 1000, "gain_db": 0, **_extra}, 4 * SR, 1.0, random.Random(7))
    _pk = max(map(abs, _x))
    _ends = [i for i in range(1, len(_x) - 10) if _x[i - 1] and not any(_x[i:i + 10])]  # last sample before silence
    _starts = [i for i in range(10, len(_x)) if _x[i] and not any(_x[i - 10:i])]  # first sample after silence
    assert len(_ends) > 5 and all(abs(_x[i - 1]) < 2e-3 * _pk for i in _ends), (_shape, _extra, max(abs(_x[i - 1]) for i in _ends) / _pk)
    if _shape != "noise":  # noise bursts crack in on purpose (Farnell's crackle: full level, linear decay)
        assert all(abs(_x[i]) < 0.2 * _pk for i in _starts), (_shape, _extra)
# a huge rise keeps the whole sweep under 0.45 SR (freq 8000, rise 5 once swept to ~284 kHz and aliased): zero
# crossings per 10 ms climb steadily and never pass 0.9 per sample
_x = sfx.grains({"rate": 0.5, "shape": "chirp", "freq": 8000, "rise": 5, "gain_db": 0}, 4 * SR, 1.0, random.Random(1))
_s = next(i for i, v in enumerate(_x) if v)
_ev = _x[_s:_s + SR // 2]
_end = max(i for i, v in enumerate(_ev) if abs(v) > 0.01 * max(map(abs, _ev)))
_zc = [sum(1 for i in range(k + 1, k + 441) if (_ev[i - 1] < 0) != (_ev[i] < 0)) for k in range(0, _end - 441, 441)]
assert len(_zc) > 5 and all(b >= a for a, b in zip(_zc, _zc[1:])) and max(_zc) <= 0.9 * 441, _zc
# a chirp rises: the zero crossings of one bubble get closer together (van den Doel: f0 (1 + 0.1 beta t))
_b = sfx.grains({"rate": 0.5, "shape": "chirp", "freq": 1000, "gain_db": 0}, 4 * SR, 1.0, random.Random(5))
_s = next(i for i, v in enumerate(_b) if v)
_z = [i for i in range(_s + 1, _s + int(0.15 * SR)) if (_b[i - 1] < 0) != (_b[i] < 0)]
_early, _late = (_z[10] - _z[0]) / 10, (_z[-1] - _z[-11]) / 10
assert _late < _early * 0.92, (_early, _late)
print("ok grains: deterministic, rate and rate curve, shapes, rising chirp")

# gust: layers with the same rate share one gust (one wind speed), the level really moves, cutoff validated
_w = {"duration": 4, "layers": [{"wave": "noise", "env": {"hold": 4}, "gust": {"rate": 1, "gain_db": 20}}]}
_x = sfx.render(_w)
_win = [_db_rms(_x[i:i + SR // 4]) for i in range(0, 4 * SR - SR // 4, SR // 4)]
assert max(_win) - min(_win) > 6, _win
_flat = sfx.render({**_w, "layers": [{"wave": "noise", "env": {"hold": 4}}]})
_win = [_db_rms(_flat[i:i + SR // 4]) for i in range(0, 4 * SR - SR // 4, SR // 4)]
assert max(_win) - min(_win) < 1.5, _win


def _gust_gap(rate2):
    """Two layers in one render, a low band and a high band, each gusting 20 dB: the largest gap (dB, means removed)
    between their 100 ms level curves, read back from the mix by splitting it into the two bands."""
    y = sfx.render({"duration": 2, "layers": [
        {"wave": "noise", "env": {"hold": 2}, "filters": [{"type": "lowpass", "cutoff": 300}], "gust": {"rate": 2, "gain_db": 20}},
        {"wave": "noise", "env": {"hold": 2}, "filters": [{"type": "highpass", "cutoff": 6000}], "gust": {"rate": rate2, "gain_db": 20}}]})
    w = SR // 10
    lo, hi = sfx.svf(y, "lowpass", [600] * len(y), 0.707), sfx.svf(y, "highpass", [3000] * len(y), 0.707)
    a = [_db_rms(lo[i:i + w]) for i in range(w, 2 * SR - w, w)]
    b = [_db_rms(hi[i:i + w]) for i in range(w, 2 * SR - w, w)]
    return max(abs((x - sum(a) / len(a)) - (z - sum(b) / len(b))) for x, z in zip(a, b))


# the same rate moves both layers together, written 2 or 2.0 (the seed once used the raw text); another rate does not
assert _gust_gap(2) < 3 and _gust_gap(2.0) < 3 and _gust_gap(2.1) > 5, (_gust_gap(2.0), _gust_gap(2.1))
print("ok gust: level moves, shared per rate")

for _bad, _want in (({"layers": [{"grains": {"rate": 5, "shap": "click"}}]}, "did you mean 'shape'"),
                    ({"layers": [{"grains": {"rate": 5, "shape": "pong"}}]}, "did you mean 'ping'"),
                    ({"layers": [{"grains": {"shape": "click"}}]}, 'needs "rate"'),
                    ({"layers": [{"grains": {"rate": [[0, 5], [1, -1]]}}]}, "must be >= 0"),
                    ({"layers": [{"grains": {"rate": 1e12}}]}, "at most 2000 events per second"),
                    ({"layers": [{"grains": {"rate": [[0, 5], [1, 3000]]}}]}, "at most 2000 events per second"),
                    ({"layers": [{"grains": {"rate": 5, "length": [0.2, 0.1]}}]}, "grains.length"),
                    ({"layers": [{"grains": {"rate": 5}, "wave": "noise"}]}, "remove 'wave'"),
                    ({"layers": [{"wave": "noise", "gust": {"rate": 1, "gain": 3}}]}, "did you mean 'gain_db'"),
                    ({"layers": [{"wave": "noise", "gust": {"rate": 0}}]}, "gust.rate: must be a number > 0"),
                    ({"render": {"loop": True}, "layers": [{"wave": "noise"}]}, 'needs a fixed patch "duration"'),
                    ({"duration": 2, "render": {"loop": 1.5}, "layers": [{"wave": "noise"}]}, "at most half"),
                    ({"duration": 2, "render": {"loop": "yes"}, "layers": [{"wave": "noise"}]}, "render.loop must be")):
    try:
        sfx.validate(_bad)
        raise AssertionError(f"accepted {_bad}")
    except ValueError as e:
        assert _want in str(e), (_want, str(e))
print("ok texture validation")

# render.loop: no click at the wrap (the steps across it look like the steps inside), no level bump or dip in the
# crossfade, and a noise bed that the plain wrap doubles up stays even
_rain = sfx.load_patch(os.path.join(RDIR, "rain_loop.json"))
_t = time.time()
_x = sfx.render(_rain)
_secs = time.time() - _t
_steps = [abs(_x[i + 1] - _x[i]) for i in range(len(_x) - 1)]
_typ = sorted(_steps)[int(0.99 * len(_steps))]
assert all(abs(b - a) <= _typ for a, b in zip((_x[-3:] + _x[:3])[:-1], (_x[-3:] + _x[:3])[1:])), "step at the loop seam"
assert doctor.loop_seam(_x) < 1, doctor.loop_seam(_x)
_bed = {"duration": 2, "render": {"loop": 0.4}, "layers": [{"wave": "noise", "env": {"hold": 2.5}}]}
for _loop, _ok in ((0.4, True), (False, False)):
    _y = sfx.render({**_bed, "render": {"loop": _loop}})
    _bump = _db_rms(_y[: int(0.4 * SR)]) - _db_rms(_y[int(0.6 * SR):])
    assert (abs(_bump) < 1) == _ok, (_loop, _bump)  # the plain wrap sums 0.5 s of tail over the head: +3 dB
assert sfx.render({**_bed, "render": {}}) == sfx.render({**_bed, "render": {"loop": False}})  # opt-in only
# a one-shot inside the crossfade is faded down with the head (SKILL.md: place one-shots after it): two identical
# clicks at 0.1 s (sin(pi/2 * 0.25) = 0.38, -8.3 dB) and 1.0 s (untouched)
_two = sfx.render({"duration": 2, "render": {"loop": 0.4}, "master": {"highpass": 10},
                   "layers": [{"wave": "sine", "freq": 1000, "env": {"attack": 0.001, "release": 0.02}, "at": [0.1, 1.0]}]})
_p1, _p2 = max(map(abs, _two[: int(0.5 * SR)])), max(map(abs, _two[int(0.9 * SR):int(1.2 * SR)]))
assert abs(20 * math.log10(_p1 / _p2) + 8.3) < 0.5, 20 * math.log10(_p1 / _p2)
# a steady tone across the seam: in phase (441 Hz, whole periods in 2 s) the fade is linear, no +3 dB swell
_tone = {"duration": 2, "render": {"loop": 0.4}, "layers": [{"wave": "sine", "freq": 441, "env": {"hold": 2.5}}]}
_y = sfx.render(_tone)
assert abs(_db_rms(_y[int(0.1 * SR):int(0.3 * SR)]) - _db_rms(_y[int(0.8 * SR):int(1.6 * SR)])) < 0.5
# half a period off (440.25 Hz: 880.5 periods) it cancels almost to silence mid-crossfade, as SKILL.md warns
_y = sfx.render({**_tone, "layers": [{"wave": "sine", "freq": 440.25, "env": {"hold": 2.5}}]})
_mid = _db_rms(_y[int(0.8 * SR):int(1.6 * SR)])
assert min(_db_rms(_y[i:i + SR // 50]) for i in range(0, int(0.4 * SR), SR // 100)) - _mid < -20
# a long layer (a bed) that does not cover 0 to duration + crossfade (2.4 s here) warns: hold 2.0 ends at 2.1 s (a
# ~10 dB dip at the seam), hold 1.6 at 1.7 s (a silent gap), at 0.5 s with hold 1.4 starts after the crossfade and
# runs into the seam (silent head, cut tail). No WARN for hold 2.5 (covers it), short one-shots in or after the
# crossfade, or a long one-shot swell that sits wholly between the crossfade and the end (0.45 to 1.85 s).
import contextlib  # noqa: E402
import io  # noqa: E402

_ones = {"wave": "noise", "env": {"hold": 0.05}, "at": [0.1, 1.0]}
_swell = {"wave": "noise", "env": {"attack": 0.5, "hold": 0.4, "release": 0.5}, "at": [0.45]}
for _layer, _warns in (({"wave": "noise", "env": {"hold": 2.0}}, True), ({"wave": "noise", "env": {"hold": 1.6}}, True),
                       ({"wave": "noise", "env": {"hold": 1.4}, "at": [0.5]}, True),
                       ({"wave": "noise", "env": {"hold": 2.5}}, False), (_swell, False)):
    _err = io.StringIO()
    with contextlib.redirect_stderr(_err):
        sfx.render({**_bed, "layers": [_layer, _ones]})
    assert ("WARN render.loop" in _err.getvalue()) == _warns, (_layer, _err.getvalue())
print(f"ok render.loop seam and level (rain_loop 4 s rendered in {_secs:.1f} s)")
assert _secs < 30, f"rain_loop took {_secs:.1f} s to render"
