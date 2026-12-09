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


def test_prominence():
    size = 1024
    sine = [math.sin(2 * math.pi * 1000 * i / SR) for i in range(size * 4)]
    rng = random.Random(2)
    noise = [rng.uniform(-1, 1) for _ in range(size * 4)]
    _, ms = match.frames(sine, SR)
    _, mn = match.frames(noise, SR)
    _, mb = match.frames(recipe("whoosh_swing")[1], SR)  # narrow band-passed noise is still noise
    assert match.prominence(ms[2]) > 30, match.prominence(ms[2])
    assert match.prominence(mn[2]) < 12, match.prominence(mn[2])
    assert max(match.prominence(m) for m in mb[5:40]) < 14, [round(match.prominence(m)) for m in mb[5:40]]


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
    env, start = match.env_from(x, SR)
    assert start < 0.01, start
    assert abs(env["attack"] / 0.05 - 1) < 0.3, env
    assert abs(env["release"] / 0.3 - 1) < 0.3, env
    assert 1.5 <= env["curve"] <= 3, env


def test_reverb_found_only_when_there():
    import json
    import sfx
    whoosh = json.load(open(os.path.join(HERE, "..", "skills", "game-sfx", "recipes", "whoosh_swing.json")))
    wet = sfx.render({**whoosh, "master": {"reverb": {"mix": 0.25, "decay": 1.0}}})
    rv = match.analyze(wet, SR)["reverb"]
    assert rv and 1.0 / 1.6 < rv["decay"] < 1.0 * 1.6, rv
    # a wet impact has no knee, but its tail T60 follows the room
    a = match.analyze(render([{"modes": "wood_plate", "freq": 300}], master={"reverb": {"mix": 0.3, "decay": 1.2}}), SR)
    assert 1.2 / 1.6 < a["tail"] < 1.2 * 1.6, a["tail"]
    for name in ("glass_clink", "whoosh_swing"):  # dry
        assert match.analyze(recipe(name)[1], SR)["reverb"] is None, name
    metal = render([{"modes": "metal_bar", "freq": 500, "strike": {"hardness": 0.9}}])  # fast high modes, long fundamental
    assert match.analyze(metal, SR)["reverb"] is None


def test_analyze_draft():
    import sfx
    a = match.analyze(recipe("glass_clink")[1], SR)
    assert a["material"][0] == "glass" and a["hits"] and len(a["hits"]) == 1, a["material"]
    sfx.validate(a["draft"])
    assert any("modes" in ly for ly in a["draft"]["layers"])
    assert sfx.render(a["draft"])
    w = match.analyze(recipe("whoosh_swing")[1], SR)
    sfx.validate(w["draft"])
    assert not any("modes" in ly for ly in w["draft"]["layers"]), w["draft"]
    assert any(ly.get("wave") == "noise" and ly["filters"][0]["type"] == "bandpass" for ly in w["draft"]["layers"])
    assert all(isinstance(line, str) for line in w["lines"]) and any("[" in line for line in w["lines"])
    assert not any(line.startswith("whistle") for line in w["lines"]), w["lines"]  # band-passed noise has no whistle
    tone = render([{"wave": "sine", "freq": 480, "env": {"attack": 0.05, "hold": 0.15, "release": 0.1}},  # a swing's tone
                   {"wave": "noise", "env": {"attack": 0.05, "hold": 0.1, "release": 0.15},
                    "filters": [{"type": "bandpass", "cutoff": 900, "q": 1}], "gain_db": -6}])
    lines = [line for line in match.analyze(tone, SR)["lines"] if line.startswith("whistle")]
    assert lines and "~4" in lines[0], match.analyze(tone, SR)["lines"]  # ~470-490 Hz


def test_addresses_and_scales():
    p, _ = recipe("whoosh_swing")
    assert match.get(p, "0.filters.0.cutoff.1") == 2000
    q = match.put(p, "0.filters.0.cutoff.1", 1500)
    assert match.get(q, "0.filters.0.cutoff.1") == 1500 and match.get(p, "0.filters.0.cutoff.1") == 2000
    assert match.get(match.put(p, "0.strike.hardness", 0.3), "0.strike.hardness") == 0.3  # missing keys are made
    for kind, x0 in (("log", 0.12), ("db", -6.0), ("unit", 0.4)):
        u = match.encode(x0 * 1.3 if kind != "db" else x0 + 3, kind, x0)
        assert abs(match.decode(u, kind, x0) - (x0 * 1.3 if kind != "db" else x0 + 3)) < 1e-9
    free = match.free_params(p)
    names = [a for a, _ in free]
    assert "0.filters.0.q" in names and "0.filters.0.cutoff.1" in names, names
    assert not any(n.split(".")[-1] in ("freq", "at") for n in names) and len(free) <= 10, names
    chest = [a for a, _ in match.free_params(recipe("chest_knock_wood")[0])]
    assert "0.gain_db" not in chest and "1.gain_db" in chest and "2.gain_db" in chest, chest  # gains relative to layer 0
    # a whoosh with an air layer and a room: the cap must cut envelope details, not the air's level or the reverb
    p2 = {**p, "layers": p["layers"] + [{"wave": "noise", "env": {"attack": 0.04, "hold": 0.01, "release": 0.3, "curve": 6},
                                         "filters": [{"type": "highpass", "cutoff": 6400}], "gain_db": -12}],
          "master": {**p["master"], "reverb": {"mix": 0.06, "decay": 1.2}}}
    w = [a for a, _ in match.free_params(p2)]
    assert {"1.gain_db", "master.reverb.mix", "master.reverb.decay", "0.env.release", "1.env.release"} <= set(w), w
    assert len(w) == 10, w


def test_distance():
    p, x = recipe("whoosh_swing")
    t = match.Target(x, SR)
    assert match.distance(x, SR, t) < 1, match.distance(x, SR, t)
    import sfx
    y = sfx.render(match.put(p, "0.env.release", 0.36))
    assert match.distance(y, SR, t) > match.distance(x, SR, t) + 1
    assert match.check(x, SR, t) < 1 and match.check(y, SR, t) > match.check(x, SR, t)


def test_fit_recovers():
    p, x = recipe("chest_knock_wood")
    start = match.put(match.put(match.put(p, "1.gain_db", -14), "0.strike.hardness", 0.2), "0.damping", 2.0)
    t = match.Target(x, SR)
    r = match.fit_patches([start], t, budget=120)[0]
    assert r["end"] < 3 and r["end"] < r["start"], (r["start"], r["end"])
    for key in ("freq", "modes", "at"):
        assert [ly.get(key) for ly in r["patch"]["layers"]] == [ly.get(key) for ly in start["layers"]], key
    a = match.fit_patches([start], t, budget=16)[0]["end"]
    assert a == match.fit_patches([start], t, budget=16)[0]["end"]  # the noise seed is fixed


def test_free_params_edges():
    noenv = {"name": "t", "layers": [{"wave": "noise", "filters": [{"type": "bandpass", "cutoff": [[0, 500], [0.2, 2000]]}]},
                                     {"wave": "noise", "filters": [{"type": "lowpass", "cutoff": 900}]}]}
    names = [a for a, _ in match.free_params(noenv)]
    assert "0.filters.0.cutoff.1" in names and "1.env.release" in names, names  # no env = defaults, not a tick
    p, _ = recipe("glass_clink")
    kinds = dict(match.free_params(p, ["0.strike.position", "master.peak_db", "0.damping"]))
    assert kinds == {"0.strike.position": "unit", "master.peak_db": "db", "0.damping": "log"}, kinds
    for bad in ("0.env.relase", "2.filters.0", "2.env.hold"):  # typo, a whole filter, a log value of 0
        try:
            match.free_params({**p, "layers": p["layers"][:2] + [{**p["layers"][2], "env": {**p["layers"][2]["env"], "hold": 0}}]}, [bad])
        except SystemExit:
            continue
        raise AssertionError(bad)


def test_fit_cli_names_and_silence():
    import json
    import shutil
    import sfx
    import tempfile
    import wave
    d = tempfile.mkdtemp()
    try:
        p, x = recipe("whoosh_swing")
        ex = os.path.join(d, "ex.wav")
        with wave.open(ex, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(b"".join(int(max(-1, min(1, v)) * 32767).to_bytes(2, "little", signed=True) for v in x))
        for n in ("a", "b"):  # two copies of one draft: same "name" inside
            with open(os.path.join(d, n + ".json"), "w") as f:
                json.dump(p, f)
        match.main(["fit", os.path.join(d, "a.json"), os.path.join(d, "b.json"), "--ref", ex, "--budget", "24", "-o", d])
        out = [f for f in os.listdir(d) if f.endswith("_fit.json")]
        assert len(out) == 1 and out[0] in ("a_fit.json", "b_fit.json"), out
        fitted = json.load(open(os.path.join(d, out[0])))
        sfx.validate(fitted)
        assert fitted["expect"]["ref"] == "ex.wav", fitted["expect"]
        silent = os.path.join(d, "silent.wav")
        with wave.open(silent, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(b"\0\0" * 4410)
        for argv in (["analyze", silent], ["fit", os.path.join(d, "a.json"), "--ref", silent]):
            try:
                match.main(argv)
            except SystemExit as e:
                assert "silent" in str(e.code), e.code
                continue
            raise AssertionError(argv)
    finally:
        shutil.rmtree(d)


if __name__ == "__main__":
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for name, fn in tests:
        fn()
        print("ok", name)
    print(f"{len(tests)} passed")
