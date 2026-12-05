"""Package Y: per-layer effects, pluck and mutate.  python tests/test_dsp.py"""
import math
import os
import random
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
    assert len(set(y)) <= 2 ** bits, (bits, len(set(y)))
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
        assert abs(sum(y) / len(y)) < 1e-9, (kind, amt, "DC")
    if kind != "asym":  # asym at 0 still rounds the peaks (tanh(1) = 0.76)
        z = sfx.fx_shape(t, {"type": kind, "amount": 0})
        assert max(abs(a - b) for a, b in zip(t, z)) < 0.02, (kind, "amount 0 changed the signal")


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
assert sum(1 for v in hard_n if abs(v) > 0.999) > 0.5 * len(hard_n)  # clipped flat for most of the wave
r = sfx.render_layer(layer(shape={"type": "asym", "amount": 2}), random.Random(0), 1.0, 0)
assert abs(r[-1]) < 1e-3 and abs(r[0]) < 1e-3
for bad in ({}, {"type": "fuzz"}, {"type": "fold", "amount": -1}, {"type": "fold", "amt": 2}, {"type": "flod"}):
    rejects({"shape": bad}, "shape")
sfx.validate({"layers": [{"shape": {"type": "asym", "amount": 2}}]})
print("ok shape")

if __name__ == "__main__":
    print("test_dsp: all ok")
