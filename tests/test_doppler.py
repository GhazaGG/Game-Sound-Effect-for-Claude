"""Doppler: a layer moving past the listener bends pitch, level and brightness the physical way.  python tests/test_doppler.py"""
import glob
import json
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "skills", "game-sfx", "scripts"))
import sfx  # noqa: E402

SR, C = sfx.SR, 343.0


def errors(dop):
    try:
        sfx.validate({"layers": [{"wave": "sine", "env": {"hold": 1}, "doppler": dop}]})
        return ""
    except ValueError as e:
        return str(e)


assert errors({"speed": 30, "distance": 5, "pass": 1}) == ""
assert errors({"speed": 30, "distance": 5}) == ""  # pass defaults to 0
for bad, word in (({"distance": 5}, "speed"), ({"speed": 343, "distance": 5}, "speed"), ({"speed": -1, "distance": 5}, "speed"),
                  ({"speed": 30, "distance": 0}, "distance"), ({"speed": 30}, "distance"),
                  ({"speed": 30, "distance": 5, "pass": -1}, "pass"), ({"speed": 30, "distance": 5, "at": 1}, "unknown key 'at'")):
    assert word in errors(bad), (bad, errors(bad))
assert "doppler must be" in errors(30)


def hz(x, a, b):
    """Mean frequency from upward zero crossings between seconds a and b."""
    z = [i + x[i] / (x[i] - x[i + 1]) for i in range(int(a * SR), int(b * SR)) if x[i] <= 0 < x[i + 1]]
    return (len(z) - 1) * SR / (z[-1] - z[0])


def rms(x, a, b):
    s = x[int(a * SR):int(b * SR)]
    return math.sqrt(sum(v * v for v in s) / len(s))


v, d, f = 30.0, 5.0, 440.0
src = [math.sin(2 * math.pi * f * i / SR) for i in range(2 * SR)]
y = sfx.doppler(src, {"speed": v, "distance": d, "pass": 1.0})
lag = (math.hypot(d, v) - d) / C  # the cut travel time of the first sample, ~0.074 s


def expect_hz(tau):
    s = v * (tau - 1.0)
    cos = -s / math.hypot(d, s)  # toward the listener = positive
    return f * C / (C - v * cos)


# output time = emission time + (r - d) / c - lag; check early (approaching) and late (receding) windows
assert abs(y[0]) < 0.05 and abs(len(y) / SR - 2.0) < 0.1  # no leading silence
early, late = hz(y, 0.15 - lag, 0.35 - lag), hz(y, 1.75 - lag, 1.95 - lag)
assert abs(early - expect_hz(0.25 - 0.06)) < 3, early  # ~481 Hz
assert abs(late - expect_hz(1.85 - 0.06)) < 3, late   # ~405 Hz
assert 478 < early < 485 and 402 < late < 409, (early, late)
# loudest at the pass
peak = max(range(0, len(y) - 2205, 441), key=lambda i: rms(y, i / SR, i / SR + 0.05))
assert abs(peak / SR + 0.025 - (1.0 - lag)) < 0.06, peak / SR
assert rms(y, 0.98 - lag, 1.02 - lag) > 3 * rms(y, 0.1, 0.14)

# far away is duller: white noise about 120 m out vs. its closest point (output times are 0.45 s earlier: the cut lag)
rng = random.Random(1)
noise = [rng.uniform(-1, 1) for _ in range(4 * SR)]
far = sfx.doppler(noise, {"speed": 80, "distance": 20, "pass": 2.0})


def hf_ratio(x, a, b):  # first difference energy / energy: grows with brightness
    s = x[int(a * SR):int(b * SR)]
    return sum((s[i + 1] - s[i]) ** 2 for i in range(len(s) - 1)) / sum(v * v for v in s)


assert hf_ratio(far, 0.15, 0.45) < 0.7 * hf_ratio(far, 1.5, 1.6), (hf_ratio(far, 0.15, 0.45), hf_ratio(far, 1.5, 1.6))

# a patch with a doppler layer renders, also for every layer type that has one in a recipe
for p in glob.glob(os.path.join(HERE, "..", "skills", "game-sfx", "recipes", "*.json")):
    r = json.load(open(p, encoding="utf-8"))
    if any("doppler" in ly for ly in r["layers"]):
        sfx.validate(r)
print("ok doppler")
