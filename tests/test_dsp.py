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

if __name__ == "__main__":
    print("test_dsp: all ok")
