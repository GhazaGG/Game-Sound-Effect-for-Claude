"""Package Y: per-layer effects, pluck and mutate.  python tests/test_dsp.py"""
import math
import os
import random
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "game-sfx", "scripts"))
import sfx  # noqa: E402

SR = sfx.SR


def tone(hz, n=SR // 2, amp=0.9):
    return [amp * math.sin(2 * math.pi * hz * i / SR) for i in range(n)]


def spectrum(x, hz_list):
    """Amplitude at each frequency (single-bin DFT, Hann window), for sideband checks."""
    n = len(x)
    win = [0.5 - 0.5 * math.cos(2 * math.pi * i / n) for i in range(n)]
    out = {}
    for hz in hz_list:
        re = sum(v * wi * math.cos(2 * math.pi * hz * i / SR) for i, (v, wi) in enumerate(zip(x, win)))
        im = sum(v * wi * math.sin(2 * math.pi * hz * i / SR) for i, (v, wi) in enumerate(zip(x, win)))
        out[hz] = 4 * math.hypot(re, im) / n
    return out


def layer(**kw):
    return {"wave": "sine", "freq": 440, "env": {"attack": 0.001, "hold": 0.3, "release": 0.05}, **kw}


def rejects(layer_spec, what):
    try:
        sfx.validate({"layers": [layer_spec]})
    except ValueError:
        return
    raise AssertionError(f"{what} accepted: {layer_spec}")


# crush: bits=4 leaves at most 16 distinct levels; bits=1 at most 2; a layer still ends at zero
for bits in (1, 2, 4, 8):
    y = sfx.fx_crush(tone(440), {"bits": bits})
    assert len(set(y)) <= max(3, 2 ** bits - 1), (bits, len(set(y)))  # 2^bits - 1 levels (1 bit: -peak, 0, +peak)
    assert abs(max(y) + min(y)) < 1e-12 and abs(max(y) - 0.9) < 1e-5, (bits, max(y), min(y))  # symmetric: top = -bottom = peak
    assert abs(sum(y) / len(y)) < 1e-3, (bits, "DC")  # a sine stays free of DC at any bit depth
assert set(map(abs, sfx.fx_crush(tone(440), {"bits": 1}))) <= {0.0, max(map(abs, tone(440)))}  # 1 bit = sign
assert len(set(sfx.fx_crush(tone(440), {"bits": 2}))) == 3  # -peak, 0, +peak
assert len(set(sfx.fx_crush(tone(440), {"bits": 4}))) >= 8  # and it really uses them
r = sfx.render_layer(layer(crush={"bits": 3}), random.Random(0), 1.0, 0)
assert abs(r[-1]) < 1e-3 and abs(r[0]) < 1e-3
# silence stays silent (mid-tread: zero is a level), 16 bits is transparent
assert set(sfx.fx_crush([0.0] * 100, {"bits": 2})) == {0.0}
t = tone(440, 2000)
assert max(abs(a - b) for a, b in zip(t, sfx.fx_crush(t, {"bits": 16}))) < 1e-3
# rate: values are held for SR/rate samples (11025 Hz = 4 samples); a fractional step averages to the right count
y = sfx.fx_crush(tone(300, 400), {"rate": 11025})
assert all(y[i] == y[i - i % 4] for i in range(400))
y = sfx.fx_crush(tone(300, 4410), {"rate": 8000})
changes = sum(1 for a, b in zip(y, y[1:]) if a != b)
assert 0.9 * 800 <= changes <= 801, changes  # 0.1 s at 8 kHz = 800 new values (equal neighbours merge)
for bad in ({"bits": 0}, {"bits": 17}, {"bits": 4.5}, {"rate": 50}, {"rate": 48000}, {"bit": 4}):
    rejects({"crush": bad}, "crush")
sfx.validate({"layers": [{"crush": {"bits": 4, "rate": 8000}}]})
print("ok crush")

# ring: a 1000 Hz tone through a 300 Hz carrier = 700 + 1300 Hz and nothing at 1000; mix 0 is the dry tone
y = sfx.fx_ring(tone(1000), {"freq": 300}, 1.0)
sp = spectrum(y, (700, 1000, 1300, 300))
assert sp[700] > 0.4 and sp[1300] > 0.4 and sp[1000] < 0.02 and sp[300] < 0.02, sp
assert abs(sp[700] - sp[1300]) < 0.02
y = sfx.fx_ring(tone(1000), {"freq": 300, "mix": 0.5}, 1.0)  # half dry: the original is still there
sp = spectrum(y, (700, 1000, 1300))
assert sp[1000] > 0.3 and sp[700] > 0.15, sp
assert sfx.fx_ring(tone(1000, 500), {"freq": 300, "mix": 0}, 1.0) == tone(1000, 500)
# the carrier follows pitch (variants keep the sidebands in proportion); a sweeping carrier is accepted
y = sfx.fx_ring(tone(1000), {"freq": 300}, 2.0)
sp = spectrum(y, (400, 700, 1300, 1600))  # pitch 2: carrier 600 -> 400 and 1600, not 700 and 1300
assert sp[400] > 0.4 and sp[1600] > 0.4 and sp[700] < 0.05 and sp[1300] < 0.05, sp
r = sfx.render_layer(layer(ring={"freq": [[0, 200], [0.3, 800]], "mix": 0.8}), random.Random(0), 1.0, 0)
assert abs(r[-1]) < 1e-3 and abs(r[0]) < 1e-3
for bad in ({}, {"freq": 0}, {"freq": "x"}, {"freq": 300, "mix": 1.5}, {"freq": 300, "mix": -0.1}, {"freq": 300, "wet": 1},
            {"freq": [[0, 300], [0.1, -5]]}):
    rejects({"ring": bad}, "ring")
sfx.validate({"layers": [{"ring": {"freq": "A3", "mix": 0.6}}, {"ring": {"freq": [[0, 100], [0.2, 400]]}}]})
print("ok ring")

# shape: bounded by the input's peak, DC removed, amount 0 is transparent, and each type adds what it says
t = tone(200, SR // 4, 0.8)
for kind in ("fold", "hard", "asym"):
    for amt in (0.5, 1, 4, 20):
        y = sfx.fx_shape(t, {"type": kind, "amount": amt})
        assert max(map(abs, y)) <= 0.8 + 1e-9, (kind, amt, max(map(abs, y)))
        assert abs(sum(y) / len(y)) < 0.03 * 0.8, (kind, amt, "DC")  # the blocker leaves ~1% of the peak (start-up, partial cycle)
    if kind != "asym":  # asym at 0 still rounds the peaks (tanh(1) = 0.76)
        z = sfx.fx_shape(t, {"type": kind, "amount": 0})
        assert max(abs(a - b) for a, b in zip(t, z)) < 0.08, (kind, "amount 0 changed the signal")


def odd(y):
    return sum(spectrum(y, [200 * h for h in (3, 5)]).values())


def even(y):
    return sum(spectrum(y, [200 * h for h in (2, 4)]).values())


sym = sfx.fx_shape(t, {"type": "hard", "amount": 3})
assert odd(sym) > 0.1 and even(sym) < 0.01, (odd(sym), even(sym))  # symmetric clip: odd harmonics only
asy = sfx.fx_shape(t, {"type": "asym", "amount": 3})
assert even(asy) > 0.05, even(asy)  # the lopsided curve adds even harmonics
fld = sfx.fx_shape(t, {"type": "fold", "amount": 3})
assert odd(fld) > 0.1 and even(fld) < 0.01  # the fold is odd-symmetric too
hard_n = sfx.fx_shape(tone(200, 4410, 1.0), {"type": "hard", "amount": 5})
assert sum(1 for v in hard_n if abs(v) > 0.9) > 0.5 * len(hard_n)  # clipped flat for most of the wave
r = sfx.render_layer(layer(shape={"type": "asym", "amount": 2}), random.Random(0), 1.0, 0)
assert abs(r[-1]) < 1e-3 and abs(r[0]) < 1e-3
for bad in ({}, {"type": "fuzz"}, {"type": "fold", "amount": -1}, {"type": "fold", "amt": 2}, {"type": "flod"}):
    rejects({"shape": bad}, "shape")
sfx.validate({"layers": [{"shape": {"type": "asym", "amount": 2}}]})
# a decaying source (the real use): no offset left over the tail, no step at the start (a global mean left -28 dB there)
dec = [math.sin(2 * math.pi * 200 * i / SR) * math.exp(-i / (0.08 * SR)) for i in range(SR // 2)]
for kind in ("asym", "fold"):
    y = sfx.fx_shape(dec, {"type": kind, "amount": 3})
    tail = y[SR // 5:]
    assert abs(sum(tail) / len(tail)) < 0.003 * max(map(abs, y)), (kind, sum(tail) / len(tail))
    assert abs(y[0]) < 0.02, (kind, y[0])
print("ok shape")

def measured_hz(x, hz, skip=0.04, span=0.12):
    """Pitch of a periodic-ish note: autocorrelation at k periods (k as large as `span` s allows) with parabolic peak
    interpolation, so the one-sample resolution is divided by k."""
    k = max(1, int(span * hz))
    a0, n = int(skip * SR), int(0.08 * SR)
    lag0 = round(k * SR / hz)
    acf = {lag: sum(x[a0 + i] * x[a0 + i + lag] for i in range(n)) for lag in (lag0 - 1, lag0, lag0 + 1)}
    for _ in range(3):  # walk to the local maximum if the first guess was a sample off
        best = max(acf, key=acf.get)
        if best != lag0:
            lag0 = best
            acf = {lag: acf.get(lag, sum(x[a0 + i] * x[a0 + i + lag] for i in range(n))) for lag in (lag0 - 1, lag0, lag0 + 1)}
    ym, y0, yp = acf[lag0 - 1], acf[lag0], acf[lag0 + 1]
    lag = lag0 + 0.5 * (ym - yp) / (ym - 2 * y0 + yp)
    return k * SR / lag


# pluck: Karplus-Strong with a tuned fractional delay, C3..C7 within 2 cents (a plain integer delay is off by
# up to 24 cents at C7); every brightness; note names; deterministic; ends at zero
cents = lambda a, b: 1200 * math.log2(a / b)  # noqa: E731
worst = 0.0
for note in ("C3", "G3", "C4", "F#4", "C5", "E5", "C6", "A6", "C7"):
    hz = sfx.note_hz(note)
    for bright in (0.0, 0.5, 1.0):
        y = sfx.pluck({"freq": note, "pluck": {"decay": 1.0, "brightness": bright}}, SR // 2, 1.0, random.Random(3))
        err = cents(measured_hz(y, hz), hz)
        worst = max(worst, abs(err))
        assert abs(err) < 2.0, (note, bright, err)
print(f"ok pluck tuning (worst {worst:.2f} cents over C3..C7 x 3 brightness)")
a = sfx.pluck({"freq": "A4"}, 5000, 1.0, random.Random(1))
assert a == sfx.pluck({"freq": "A4"}, 5000, 1.0, random.Random(1)) and a != sfx.pluck({"freq": "A4"}, 5000, 1.0, random.Random(2))
assert abs(max(map(abs, a)) - 1) < 1e-9
# pitch (vary) retunes it; the loop never gains energy; decay sets the fall: the fundamental drops 60 dB in ~decay
y = sfx.pluck({"freq": 220, "pluck": {"decay": 0.5, "brightness": 0.5}}, SR, 2.0, random.Random(0))
assert abs(cents(measured_hz(y, 440), 440)) < 2.0
y = sfx.pluck({"freq": 220, "pluck": {"decay": 0.4, "brightness": 1.0}}, SR * 2, 1.0, random.Random(0))
rms = lambda v: math.sqrt(sum(s * s for s in v) / len(v))  # noqa: E731
r0, r1 = rms(y[SR // 20: SR // 10]), rms(y[SR // 20 + SR * 4 // 10: SR // 10 + SR * 4 // 10])
assert 40 < 20 * math.log10(r0 / r1) < 80, 20 * math.log10(r0 / r1)  # 0.4 s later: about 60 dB at brightness 1
# darker (low brightness) loses its highs sooner: second 100 ms is duller than the first
bright_hi = lambda v, t: sum(spectrum(v[int(t * SR): int(t * SR) + 4410], [3000, 4000, 5000]).values())  # noqa: E731
y = sfx.pluck({"freq": 220, "pluck": {"decay": 1.0, "brightness": 0.0}}, SR, 1.0, random.Random(0))
assert bright_hi(y, 0.3) < 0.3 * bright_hi(y, 0.0)
# position 0.5 combs out the even harmonics
y = sfx.pluck({"freq": 200, "pluck": {"decay": 2.0, "brightness": 1.0, "position": 0.5}}, SR // 2, 1.0, random.Random(0))
sp = spectrum(y[:8820], [200, 400, 600, 800])
assert sp[400] < 0.1 * sp[200] and sp[800] < 0.1 * sp[200], sp
r = sfx.render_layer({"wave": "pluck", "freq": "E4"}, random.Random(0), 1.0, 0)
assert abs(r[-1]) < 1e-3 and abs(r[0]) < 1e-3 and 0.55 < len(r) / SR < 0.65
for bad in ({"wave": "pluck", "freq": [[0, 200], [0.1, 400]]}, {"wave": "pluck", "freq": 10}, {"wave": "pluck", "freq": 440, "fm": {}},
            {"wave": "pluck", "pluck": {"brightness": 1.5}}, {"wave": "pluck", "pluck": {"decay": 0}},
            {"wave": "pluck", "pluck": {"position": 0.9}}, {"wave": "pluck", "pluck": {"damp": 1}}, {"wave": "sine", "pluck": {}}):
    rejects(bad, "pluck")
sfx.validate({"layers": [{"wave": "pluck", "freq": "C4", "pluck": {"decay": 1, "brightness": 0.3, "position": 0.2}, "gain_db": -3}]})
# the fundamental's level no longer depends on the seed (the one-period noise burst used to vary by ~23 dB)
for note in ("C5", "G5"):
    hz = sfx.note_hz(note)
    lv = [20 * math.log10(spectrum(sfx.pluck({"freq": note, "pluck": {"decay": 1.0, "brightness": 0.4}}, 4410, 1.0,
                                                random.Random(s))[:4410], [hz])[hz]) for s in range(30)]
    assert max(lv) - min(lv) < 4.0, (note, max(lv) - min(lv))
# decay is met at high pitches too (a dark C7 or C8 used to die in 7-50 ms whatever `decay` said): 0.5 s later, about 30 dB down
for note in ("C5", "C6", "C7", "C8"):
    for bright in (0.0, 0.5):
        y = sfx.pluck({"freq": note, "pluck": {"decay": 1.0, "brightness": bright}}, SR, 1.0, random.Random(2))
        w_ = SR // 20
        drop = 20 * math.log10(rms(y[SR // 10: SR // 10 + w_]) / (rms(y[SR * 6 // 10: SR * 6 // 10 + w_]) or 1e-9))
        assert 15 < drop < 45, (note, bright, drop)
print("ok pluck")

# --- mutate ---
import copy  # noqa: E402
import glob  # noqa: E402
import json  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
RECIPES = os.path.join(ROOT, "skills", "game-sfx", "recipes")
SFX = os.path.join(ROOT, "skills", "game-sfx", "scripts", "sfx.py")
recipes = {os.path.basename(p)[:-5]: sfx.load_patch(p) for p in sorted(glob.glob(os.path.join(RECIPES, "*.json")))}
AMOUNT = 0.3
LIM = 1 + AMOUNT + 1e-9


def within(a, b):  # a mutated number against its original, as a factor (equal zeros pass)
    return a == b == 0 or (a > 0 and b > 0 and 1 / LIM <= a / b <= LIM)


def pts(v):
    return [v] if isinstance(v, (int, float)) else [p[1] for p in v]


for name, patch in recipes.items():
    before = copy.deepcopy(patch)
    for seed in range(12):
        m = sfx.mutate_patch(patch, AMOUNT, seed)
        sfx.validate(m)  # still a legal patch
        assert m["layers"] and len(m["layers"]) == len(patch["layers"])
        for key in ("master", "vary", "expect", "duration", "key", "render", "name"):
            assert m.get(key) == patch.get(key), (name, key)
        for lo, lm in zip(patch["layers"], m["layers"]):
            assert lm.get("wave") == lo.get("wave")
            assert [r[0] for r in lm["modes"]] == [r[0] for r in lo["modes"]] if isinstance(lo.get("modes"), list) else lm.get("modes") == lo.get("modes")
            assert [q[0] for q in lm.get("partials", [])] == [q[0] for q in lo.get("partials", [])]  # ratios are identity
            assert lm.get("file") == lo.get("file") and lm.get("jitter") == lo.get("jitter")
            assert set(lm) - set(lo) <= {"gain_db"} and set(lo) <= set(lm), (name, set(lm) ^ set(lo))
            assert abs(lm["gain_db"] - lo.get("gain_db", 0)) <= AMOUNT * sfx.MUTATE_GAIN_DB + 1e-9
            for k in ("attack", "hold", "release"):  # times: positive factor in range, never negative
                if k in lo.get("env", {}):
                    assert lm["env"][k] >= 0 and within(lm["env"][k], lo["env"][k]), (name, k)
            if "freq" in lo and lm != lo and not lo.get("modes"):
                fo, fm_ = pts(lo["freq"]), pts(lm["freq"])
                assert all(1.0 <= v <= 0.45 * SR for v in fm_)
                if "modes" not in lo and lo.get("wave") != "noise":
                    assert all(within(a, b) for a, b in zip(fm_, fo)), (name, fo, fm_)
            for fo, fm_ in zip(lo.get("filters", []), lm.get("filters", [])):
                assert all(20 <= v <= 0.45 * SR for v in pts(fm_["cutoff"])), (name, fm_)
            if isinstance(lo.get("freq"), list):  # breakpoint times stay in order, equal times stay equal (instant steps)
                to, tm = [p[0] for p in lo["freq"]], [p[0] for p in lm["freq"]]
                assert tm == sorted(tm) and all((a == b) == (c == d) for a, b, c, d in zip(to, to[1:], tm, tm[1:])), (name, tm)
            assert lm.get("at", [0]) == sorted(lm.get("at", [0])) and len(lm.get("at", [0])) == len(lo.get("at", [0]))
        assert m == sfx.mutate_patch(patch, AMOUNT, seed), (name, "not deterministic")
    assert patch == before, (name, "mutate changed its input")
    assert sfx.mutate_patch(patch, AMOUNT, 1) != sfx.mutate_patch(patch, AMOUNT, 2), name
    if patch.get("duration"):  # a loop keeps its beat: `at` is not moved
        assert [ly.get("at") for ly in sfx.mutate_patch(patch, AMOUNT, 5)["layers"]] == [ly.get("at") for ly in patch["layers"]]
# stacked layers on the same beat stay on the same beat
walk = sfx.mutate_patch({"layers": [{"at": [0, 0.2, 0.5]}, {"wave": "noise", "at": [0, 0.2, 0.5]}]}, 0.5, 4)
assert walk["layers"][0]["at"] == walk["layers"][1]["at"] and walk["layers"][0]["at"][0] == 0
# a mode bank pushed over Nyquist keeps the layer as written (it would be silent)
edge = {"layers": [{"modes": [[25, 0, 0.3]], "freq": 780}]}
for seed in range(30):
    sfx.validate(sfx.mutate_patch(edge, 0.5, seed))
# the effect and pluck keys mutate and stay valid
fxp = {"layers": [{"wave": "pluck", "freq": "C4", "pluck": {"decay": 1, "brightness": 0.5, "position": 0.2},
                   "ring": {"freq": [[0, 200], [0.3, 500]], "mix": 0.5}, "crush": {"bits": 6, "rate": 8000},
                   "shape": {"type": "fold", "amount": 2}}]}
moved = set()
for seed in range(10):
    m = sfx.mutate_patch(fxp, 0.4, seed)
    sfx.validate(m)
    ml = m["layers"][0]
    assert ml["crush"]["bits"] == 6 and ml["shape"]["type"] == "fold", seed  # identity keys are never mutated
    moved.add(ml["pluck"]["position"])
assert len(moved) > 5 and 0.2 not in moved, moved
assert sfx.mutate_patch(fxp, 0.4, 0)["layers"][0]["freq"] != sfx.note_hz("C4")
# rendered, mutated sounds are finite, inside +-1 and end at zero
for name in ("coin_cartoon", "laser_retro", "glass_clink", "hit_cartoon"):
    for seed in (0, 1):
        x = sfx.render(sfx.mutate_patch(recipes[name], 0.2, seed), seed, True)
        assert max(map(abs, x)) <= 1.0 and abs(x[-1]) < 1e-3 and all(v == v for v in x), name
# distinct but related: 8 mutated lasers all differ, the average pitch sweep is still the laser's
xs = [sfx.render(sfx.mutate_patch(recipes["laser_retro"], 0.15, s), s, True) for s in range(8)]
assert len({tuple(x) for x in xs}) == 8
vs = [sfx.render(recipes["laser_retro"], s, True) for s in range(8)]
spread = lambda v: max(map(len, v)) - min(map(len, v))  # noqa: E731
assert spread(xs) > 2 * spread(vs) + 100, (spread(xs), spread(vs))  # mutate moves envelope times; vary only pitch and level
# stacked layers and held notes keep their relationship; a keyed patch keeps its notes and stays in key
def cents_between(a, b):
    return abs(1200 * math.log2(a / b))


for seed in range(40):
    rb = sfx.mutate_patch(recipes["robot_blip"], 0.3, seed)["layers"]
    assert rb[0]["freq"] == rb[1]["freq"], seed  # the lead keeps matching the modulated layer
    zf = sfx.mutate_patch(recipes["zap_fold"], 0.3, seed)["layers"]
    assert zf[1]["freq"] == zf[2]["freq"], seed
    c8 = sfx.mutate_patch(recipes["coin_8bit"], 0.3, seed)["layers"]
    for (t0, a), (t1, b) in zip(c8[0]["freq"], c8[1]["freq"]):  # triangle is an octave over the square, at every point
        assert cents_between(b / a, 2.0) < 3.0, (seed, a, b)  # 2637 vs 2 x 1319: within 3 cents
    f = sfx.mutate_patch(recipes["coin_retro"], 0.3, seed)["layers"][0]["freq"]
    assert f[0][1] == f[1][1] and f[0][0] < f[1][0] and f[1][0] == f[2][0] and f[1][1] != f[2][1], f  # held note stays flat
    cf = sfx.mutate_patch(recipes["coin_cartoon"], 0.3, seed)["layers"]
    for (_, a), (_, b) in zip(cf[0]["freq"], cf[1]["freq"]):  # the shimmer layer stays an octave over the bell
        assert cents_between(b / a, 2.0) < 3.0, (seed, a, b)
# a keyed modes layer keeps its pitch: size would move freq / size (glass C6 was off key in 27 of 50 variants at 0.15)
glass = {"key": "C major", "layers": [{"modes": "glass", "freq": "C6", "size": 1.0, "damping": 1.0}]}
for seed in range(50):
    gm = sfx.mutate_patch(glass, 0.15, seed)
    assert gm["layers"][0]["size"] == 1.0 and not sfx.key_warnings(gm), seed
assert any(sfx.mutate_patch(glass, 0.15, s)["layers"][0]["damping"] != 1.0 for s in range(5))  # damping is a decay: still mutates
assert any(sfx.mutate_patch({"layers": glass["layers"]}, 0.15, s)["layers"][0]["size"] != 1.0 for s in range(5))  # no key: size moves
kp = recipes["pluck_harp"]
assert "key" in kp
for seed in range(20):
    mp = sfx.mutate_patch(kp, 0.5, seed)
    assert [l["freq"] for l in mp["layers"]] == [sfx.note_hz(n) for n in ("C5", "E5", "G5", "C6")], seed
    assert sfx.key_warnings(mp) == sfx.key_warnings(kp)
    assert any(a["pluck"] != b["pluck"] for a, b in zip(mp["layers"], kp["layers"]))  # the rest still mutates
print("ok mutate (bounds, determinism, distinctness over all recipes)")

# every recipe, mutated at several amounts and seeds, renders and goes through the doctor (horse_gallop at 0.15 seed 9 crashed it)
import doctor  # noqa: E402
for name, patch in recipes.items():
    for amt, seed in ((0.15, 9), (0.3, 3), (0.5, 7)):
        x = sfx.render(sfx.mutate_patch(patch, amt, seed), seed, True)
        doctor.analyze(x, SR, patch.get("expect"), bool(patch.get("duration")))
for seed in range(10):  # the exact reported case: all ten seeds of horse_gallop at 0.15
    doctor.analyze(sfx.render(sfx.mutate_patch(recipes["horse_gallop"], 0.15, seed), seed, True), SR, None, True)
print("ok mutate x doctor over every recipe")

with tempfile.TemporaryDirectory() as tmp:
    def run(*a):
        return subprocess.run([sys.executable, SFX, *a], capture_output=True, encoding="utf-8", errors="replace")

    pj = os.path.join(tmp, "laser.json")
    shutil.copy(os.path.join(RECIPES, "laser_retro.json"), pj)
    r1 = run(pj, "-o", os.path.join(tmp, "a"), "--variants", "4", "--mutate", "0.15")
    r2 = run(pj, "-o", os.path.join(tmp, "b"), "--variants", "4", "--mutate", "0.15")
    assert r1.returncode == 0 and r2.returncode == 0, r1.stdout + r1.stderr
    wavs = sorted(os.listdir(os.path.join(tmp, "a")))
    assert wavs == [f"laser_retro_0{i}.wav" for i in range(1, 5)], wavs

    def read_abs(p):
        with open(p, "rb") as fh:
            return fh.read()

    def read(d, f):
        with open(os.path.join(tmp, d, f), "rb") as fh:
            return fh.read()
    assert [read("a", w) for w in wavs] == [read("b", w) for w in wavs]  # same seed, same bytes
    assert len({read("a", w) for w in wavs}) == 4
    r3 = run(pj, "-o", os.path.join(tmp, "c"), "--variants", "4")
    assert [read("c", w) for w in wavs] != [read("a", w) for w in wavs]  # mutate really changes the files
    # render.mutate in the patch is used; --mutate 0 turns it off again
    with open(pj, encoding="utf-8") as fh:
        p = json.load(fh)
    p["render"] = {"variants": 2, "mutate": 0.15}
    pj2 = os.path.join(tmp, "laser_m.json")
    with open(pj2, "w", encoding="utf-8") as fh:
        json.dump({**p, "name": "laser_retro"}, fh)
    run(pj2, "-o", os.path.join(tmp, "d"))
    assert [read("d", w) for w in wavs[:2]] == [read("a", w) for w in wavs[:2]]
    run(pj2, "-o", os.path.join(tmp, "e"), "--mutate", "0")
    assert [read("e", w) for w in wavs[:2]] == [read("c", w) for w in wavs[:2]]
    # --mutate-save: <name>_NN.json next to each WAV, the variant's own patch, valid, without vary/variants/mutate
    r = run(pj, "-o", os.path.join(tmp, "s"), "--variants", "3", "--mutate", "0.15", "--mutate-save", "--seed", "10")
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(os.listdir(os.path.join(tmp, "s"))) == [f"laser_retro_0{i}.{e}" for i in (1, 2, 3) for e in ("json", "wav")]
    base = sfx.load_patch(pj)
    for i in (1, 2, 3):
        saved = sfx.load_patch(os.path.join(tmp, "s", f"laser_retro_0{i}.json"))
        want = sfx.mutate_patch(base, 0.15, 10 + i - 1)
        assert saved["layers"] == want["layers"], i
        assert saved["name"] == f"laser_retro_0{i}" and "vary" not in saved and "render" not in saved
        assert saved["expect"] == base["expect"] and saved["master"] == base["master"]
        # and the saved patch renders (one shot, no vary): same length class as the variant's WAV
        x = sfx.render(saved)
        assert 0.8 < len(x) / (os.path.getsize(os.path.join(tmp, "s", f"laser_retro_0{i}.wav")) / 2 - 22) < 1.25
    assert run(pj, "-o", tmp, "--mutate-save").returncode == 1
    # --mutate-save never overwrites an input patch: default -o . with the source next to the output, and a batch
    src = os.path.join(tmp, "src")
    os.makedirs(src)
    for nm, stemname in (("hit", "hit"), ("hit_01", "hit")):
        with open(os.path.join(RECIPES, "hit.json"), encoding="utf-8") as fh:
            q = json.load(fh)
        q["name"] = stemname
        with open(os.path.join(src, nm + ".json"), "w", encoding="utf-8") as fh:
            json.dump(q, fh)
    before = read("src", "hit_01.json")
    r = run(os.path.join(src, "hit.json"), os.path.join(src, "hit_01.json"), "-o", src, "--variants", "2", "--mutate", "0.2", "--mutate-save")
    assert r.returncode == 1 and "overwrite" in r.stderr and read("src", "hit_01.json") == before, r.stderr
    r = run(os.path.join(src, "hit_01.json"), "-o", src, "--variants", "2", "--mutate", "0.2", "--mutate-save")
    assert r.returncode == 1 and "a patch you passed in" in r.stderr and read("src", "hit_01.json") == before, r.stderr
    # an existing, different <stem>.json that was not an input is somebody's edit: refused (nothing written); the same
    # deterministic command run twice is fine
    ed = os.path.join(tmp, "ed")
    os.makedirs(ed)
    shutil.copy(os.path.join(RECIPES, "hit.json"), os.path.join(ed, "hit.json"))
    with open(os.path.join(ed, "hit_01.json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write('{"layers": [{"wave": "sine"}]}\n')
    r = run(os.path.join(ed, "hit.json"), "-o", ed, "--variants", "2", "--mutate", "0.2", "--mutate-save")
    assert r.returncode == 1 and "differs" in r.stderr, r.stderr
    assert read("ed", "hit_01.json") == b'{"layers": [{"wave": "sine"}]}\n' and not os.path.exists(os.path.join(ed, "hit_02.json"))
    assert not os.path.exists(os.path.join(ed, "hit_01.wav"))  # refused before rendering anything
    os.remove(os.path.join(ed, "hit_01.json"))
    assert run(os.path.join(ed, "hit.json"), "-o", ed, "--variants", "2", "--mutate", "0.2", "--mutate-save").returncode == 0
    first = read("ed", "hit_01.json")
    assert run(os.path.join(ed, "hit.json"), "-o", ed, "--variants", "2", "--mutate", "0.2", "--mutate-save").returncode == 0
    assert read("ed", "hit_01.json") == first
    # render.mutate on a patch with no variants: the one-shot is the patch as written (not mutated); save needs variants
    with open(pj, encoding="utf-8") as fh:
        q = json.load(fh)
    q["render"] = {"mutate": 0.3}
    pj3 = os.path.join(tmp, "laser_os.json")
    with open(pj3, "w", encoding="utf-8") as fh:
        json.dump({**q, "name": "laser_retro"}, fh)
    run(pj3, "-o", os.path.join(tmp, "f"))
    run(pj, "-o", os.path.join(tmp, "g"))
    assert read("f", "laser_retro.wav") == read("g", "laser_retro.wav")
    r = run(pj, "-o", os.path.join(tmp, "h"), "--mutate", "0.3")
    assert "--mutate ignored" in r.stdout and read("h", "laser_retro.wav") == read("g", "laser_retro.wav")
    assert run(pj, "-o", os.path.join(tmp, "i"), "--mutate", "0.3", "--mutate-save").returncode == 1
    # round-robin sample lists: the saved patch keeps this variant's file only, and re-renders to the same WAV with --seed
    hd = os.path.join(tmp, "hd")
    shutil.copytree(os.path.join(RECIPES, "samples"), os.path.join(hd, "samples"))
    shutil.copy(os.path.join(RECIPES, "hoof_dirt_foley.json"), hd)
    r = run(os.path.join(hd, "hoof_dirt_foley.json"), "-o", os.path.join(hd, "o"), "--variants", "3", "--mutate", "0.1",
            "--mutate-save", "--seed", "4")
    assert r.returncode == 0, r.stdout + r.stderr
    for i in (1, 2, 3):
        sj = os.path.join(hd, "o", f"hoof_dirt_foley_0{i}.json")
        with open(sj, encoding="utf-8") as fh:
            saved = json.load(fh)
        assert all(isinstance(ly.get("file", ""), str) for ly in saved["layers"]), saved["layers"]
        assert run(sj, "-o", os.path.join(hd, "re"), "--seed", str(4 + i - 1)).returncode == 0
        assert all(ly["file"].endswith(f"_0{i}.wav") for ly in saved["layers"] if "file" in ly), saved["layers"]
        # the recipe has vary: the saved patch drops it, so the re-render is the same take within the vary pitch/level shift
        n1, n2 = (len(read_abs(os.path.join(hd, d, f"hoof_dirt_foley_0{i}.wav"))) for d in ("o", "re"))
        assert abs(n1 - n2) / n1 < 0.05, (n1, n2)
    # bad amounts
    assert run(pj, "-o", tmp, "--mutate", "1.5").returncode == 2
    p["render"] = {"mutate": 2}
    with open(pj2, "w", encoding="utf-8") as fh:
        json.dump(p, fh)
    r = run(pj2, "-o", tmp)
    assert r.returncode == 1 and "render.mutate" in r.stderr, r.stderr
print("ok mutate on the command line")

if __name__ == "__main__":
    print("test_dsp: all ok")
