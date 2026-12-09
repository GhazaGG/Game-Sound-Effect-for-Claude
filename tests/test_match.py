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


if __name__ == "__main__":
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for name, fn in tests:
        fn()
        print("ok", name)
    print(f"{len(tests)} passed")
