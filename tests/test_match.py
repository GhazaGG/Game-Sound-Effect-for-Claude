"""match.py: analyse an example sound, fit patches to it.  python tests/test_match.py"""
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "skills", "game-sfx", "scripts"))
import match  # noqa: E402

SR = 44100


def bursts(times, length=1.0, width=0.005, seed=1):
    rng = random.Random(seed)
    x = [0.0] * int(length * SR)
    for t in times:
        for i in range(int(t * SR), int((t + width) * SR)):
            x[i] = rng.uniform(-0.8, 0.8)
    return x


def test_onsets():
    want = [0.1, 0.35, 0.5]
    got = match.onsets(bursts(want), SR)
    assert len(got) == 3, got
    assert all(abs(a - b) < 0.01 for a, b in zip(got, want)), got


def test_flatness():
    size = 1024
    sine = [math.sin(2 * math.pi * 1000 * i / SR) for i in range(size * 4)]
    rng = random.Random(2)
    noise = [rng.uniform(-1, 1) for _ in range(size * 4)]
    _, ms = match.frames(sine, SR)
    _, mn = match.frames(noise, SR)
    assert match.flatness(ms[2]) < 0.1, match.flatness(ms[2])
    assert match.flatness(mn[2]) > 0.5, match.flatness(mn[2])


def render(layers, **patch):
    import sfx
    p = {"name": "t", "layers": layers, **patch}
    sfx.validate(p)
    return sfx.render(p)


def test_one_mode_measured():
    x = render([{"modes": [[1, 0, 0.5]], "freq": 700, "strike": {"hardness": 0.5}}])
    trk = match.tracks(x, SR)
    top = trk[0]
    assert abs(top["f"] / 700 - 1) < 0.01, top
    assert abs(top["t60"] / 0.5 - 1) < 0.15, top


def test_material_named():
    for mat, hz in (("metal_bar", 500), ("glass", 880), ("wood_plate", 300), ("plastic", 600)):
        x = render([{"modes": mat, "freq": hz, "strike": {"hardness": 0.8}}])
        f0, modes = match.modes_from_tracks(match.tracks(x, SR))
        assert abs(f0 / hz - 1) < 0.02, (mat, f0)
        name = match.closest_material(f0, modes)[0]
        assert name == mat, (mat, name, modes)


def recipe(name):
    import json
    import sfx
    p = json.load(open(os.path.join(HERE, "..", "skills", "game-sfx", "recipes", name + ".json")))
    return p, sfx.render(p)


def test_whoosh_band():
    import sfx
    p, x = recipe("whoosh_swing")  # bandpass q 2, cutoff 300 -> 2000 (0.12 s) -> 500 (0.3 s)
    true = sfx.sample_curve(p["layers"][0]["filters"][0]["cutoff"], len(x))
    band = match.noise_band(x, SR)
    assert band["type"] == "bandpass", band
    assert len(band["cutoff"]) >= 3, band  # up, then down
    for t, hz in band["cutoff"]:  # each point is the true cutoff at its own time (the quiet ends are not tracked)
        want = true[min(len(true) - 1, int(t * SR))]
        assert want / 1.35 < hz < want * 1.35, (t, hz, want, band)
    assert 1.5 <= band["q"] <= 2.7, band


def test_env_from():
    import sfx
    x = sfx.render({"name": "t", "layers": [{"wave": "noise", "env": {"attack": 0.05, "hold": 0.1, "release": 0.3, "curve": 2}}]})
    env = match.env_from(x, SR)
    assert abs(env["attack"] / 0.05 - 1) < 0.3, env
    assert abs(env["release"] / 0.3 - 1) < 0.3, env
    assert 1.5 <= env["curve"] <= 3, env


if __name__ == "__main__":
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for name, fn in tests:
        fn()
        print("ok", name)
    print(f"{len(tests)} passed")
