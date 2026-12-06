#!/usr/bin/env python3
"""Render a JSON sound patch to a game-ready WAV. Python 3.8+ stdlib only.

  python sfx.py patch.json|"dir/**/*.json" ... [-o OUT_DIR] [--variants N] [--seed S] [--png]
                           [--target mobile|console] [--ogg] [--godot] [--mirror-dirs] [--only a,b]
                           [--mutate AMOUNT [--mutate-save]]   (variants only: nudge the patch's numbers per variant)

Every render is followed by a doctor report (see doctor.py). Patch format: SKILL.md.
"""
import argparse
import cmath
import glob
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import doctor  # noqa: E402

SR = 44100
WAVES = ("sine", "triangle", "square", "saw", "noise")
FILTERS = ("lowpass", "highpass", "bandpass")

# Every key the engine reads. Anything else is a typo that would otherwise be silently ignored.
SCHEMA = {
    "patch": {"name", "description", "duration", "layers", "master", "vary", "expect", "render", "key"},
    "layer": {"wave", "freq", "duty", "detune_cents", "env", "filters", "drive", "gain_db", "at", "jitter",
              "fm", "partials", "vibrato", "file", "start", "length", "lead", "modes", "strike", "size", "damping"},
    "env": {"attack", "hold", "release", "curve"},
    "filter": {"type", "cutoff", "q"},
    "master": {"lufs", "peak_db", "highpass", "reverb", "limit_db"},
    "reverb": {"mix", "decay"},
    "jitter": {"time", "pitch", "gain_db"},
    "vary": {"pitch", "gain_db"},
    "render": {"variants"},
    "fm": {"ratio", "index"},
    "vibrato": {"rate", "depth"},
    "strike": {"hardness", "position"},
    "expect": {"duration", "centroid", "lufs", "lead_ms", "tail_ms", "peak_db", "crest_db", "low", "harsh", "air",
               "true_peak_db", "mmax", "attack_ms", "decay_ms", "hits", "pitch", "allow", "ref", "ref_distance"},
}
# Keys that must be a plain number (curves, notes and modal keys are checked on their own), and those that must be > 0.
NUMBERS = {"patch": {"duration"}, "layer": {"duty", "detune_cents", "drive", "gain_db", "start", "length"},
           "env": SCHEMA["env"], "filter": {"q"}, "master": {"lufs", "peak_db", "highpass", "limit_db"},
           "reverb": SCHEMA["reverb"], "jitter": SCHEMA["jitter"], "vary": SCHEMA["vary"], "fm": {"ratio"},
           "vibrato": {"rate"}}
POSITIVE = {"patch": {"duration"}, "layer": {"length"}, "filter": {"q"}, "reverb": {"decay"}}
MIN_ZERO = {"layer": {"start"}}
# v0.7 textures (code in the Textures section): render.loop = crossfade seamless loop
SCHEMA["render"] |= {"loop"}
SCHEMA["layer"] |= {"grains"}
SCHEMA["grains"] = {"rate", "shape", "freq", "length", "gain_db", "rise"}
SCHEMA["layer"] |= {"gust"}
SCHEMA["gust"] = {"rate", "cutoff", "gain_db"}
# v0.8: UCS file naming (code in the UCS section)
SCHEMA["patch"] |= {"ucs"}
SCHEMA["ucs"] = {"cat", "fx"}
SCHEMA["patch"] |= {"caption"}
SCHEMA["caption"] = {"text", "type"}
SCHEMA["layer"] |= {"doppler"}
SCHEMA["doppler"] = {"speed", "distance", "pass"}

# --- v0.7 Package Y (cheap DSP blocks + mutate): schema additions, kept apart from the tables above ---
WAVES = WAVES + ("pluck",)  # Karplus-Strong string; its own keys are in `pluck`
SCHEMA["render"].add("mutate")
SCHEMA["layer"].update({"pluck"})
SCHEMA["pluck"] = {"decay", "brightness", "position"}
SCHEMA["layer"].update({"crush", "ring", "shape"})
SCHEMA["crush"] = {"bits", "rate"}
SCHEMA["ring"] = {"freq", "mix"}
SCHEMA["shape"] = {"type", "amount"}
SHAPES = ("fold", "hard", "asym")


ALIASES = {"decay": "release", "sustain": "hold", "filter": "filters", "frequency": "freq", "pitch": "freq",
           "gain": "gain_db", "volume": "gain_db", "waveform": "wave", "type": "wave", "detune": "detune_cents",
           "files": "file", "loudness": "lufs", "peak": "peak_db", "hp": "highpass", "q_factor": "q", "freq": "cutoff",
           "rt60": "decay", "t60": "decay"}


# Modal materials: mode frequency ratios (x the layer's freq) and a decay constant d.
# Decay model (Klatzky, Pai & Krotkov 2000, "Perception of material from contact sounds", Presence 9(4);
# after Wildes & Richards 1980): a mode at f Hz falls by 1/e in d/f seconds, d = 1/(pi * tan(phi)), tan(phi) = the
# material's internal friction (loss factor). So T60 = 6.91 * d / f: higher modes die sooner, which is what makes a
# struck object sound like one material. In that paper's Experiment 4, half the listeners called a sound glass at
# log10(d) = 2.10 (d ~ 126) and steel at 2.65 (d ~ 450); rubber and wood sat near 0.46-0.50 (d ~ 3). Their stimuli were
# clamped-clamped bars struck at 0.61 of the length with d from 3 to 300, so the steel value is extrapolated past them.
# Ratios: the list John Bower compiled for the Csound manual, "Appendix: Modal Frequency Ratios"
# (https://csound.com/manual/misc/modalfreq/), unless noted.
MATERIALS = {
    # Csound/Bower "uniform wooden bar" (lower than ideal-beam ratios: thick wood shears). d = 10 is my choice, above the paper's
    # wood value (~3.2) and below wood's loss factor ~0.01 (d ~ 32): short enough for a knock, long enough to ring.
    "wood_bar": ((1, 2.572, 4.644, 6.984, 9.723, 12), 10),
    # Csound/Bower "red cedar wood plate": a thin board, e.g. a box side or a door panel. d as wood_bar (choice).
    "wood_plate": ((1, 1.47, 2.09, 2.56), 10),
    # Csound/Bower "uniform aluminum bar" (matches the free-free beam 1, 2.756, 5.404, 8.933). d = 450: Klatzky et al. steel (extrapolated, see above).
    "metal_bar": ((1, 2.756, 5.423, 8.988, 13.448, 18.68), 450),
    # Csound/Bower "pot lid": a measured metal dish, used as the plate (no free-plate table found that I could verify). d as metal_bar.
    "metal_plate": ((1, 3.2, 6.23, 6.27, 9.92, 14.15), 450),
    # Csound/Bower "wine glass": (n,0) bending modes of a cup shell. d = 126: Klatzky et al. glass.
    "glass": ((1, 2.32, 4.25, 6.63, 9.38), 126),
    # No measured ceramic table found: a mug or bowl is a cup shell too, so the wine-glass ratios (approximation).
    # d = 40 is my choice: between wood and glass (fired clay rings, but duller than glass).
    "ceramic": ((1, 2.32, 4.25, 6.63, 9.38), 40),
    # No plastic ratio table found: free-free beam ratios (a generic stiff object). d = 3 is my choice, deader than the
    # material: glassy plastics have loss factors ~0.01-0.05 (d ~ 6-30), but listeners hear d ~ 3 as rubber/wood, a dead "tock".
    "plastic": ((1, 2.756, 5.404, 8.933), 3),
}
MODE_GAIN_DB = -4  # per mode step down (mode k starts k * -4 dB); my choice, STK's ModalBar presets also fall 6-14 dB
MAX_T60 = 3.0  # s, after damping, for every mode: d / f gives a low metal mode 10 s+, longer than any game hit wants
MAX_MODES = 32


def mode_bank(layer, pitch):
    """[(Hz, linear gain, T60 s), ...] for a modal layer, after size, damping, strike position and the 0.45 * SR limit."""
    f0 = freq_hz(layer.get("freq", 440)) * pitch / layer.get("size", 1)
    damping = layer.get("damping", 1)
    spec = layer["modes"]
    if isinstance(spec, str):
        ratios, d = MATERIALS[spec]
        spec = [[r, MODE_GAIN_DB * k, 6.91 * d / (f0 * r)] for k, r in enumerate(ratios)]
    pos = layer.get("strike", {}).get("position")
    bank = []
    for k, (ratio, gdb, t60) in enumerate(spec[:MAX_MODES], 1):
        f = f0 * ratio
        if f >= 0.45 * SR:
            continue
        # Strike position: a simply supported beam's mode k has shape sin(pi k x), so a hit at x excites it by |sin(pi k pos)|.
        # Exact only for that beam; for plates and shells it is a rough "middle = low modes, edge = high modes" control.
        # Floor 0.1 (-20 dB): real objects never have perfect nodes.
        w = max(abs(math.sin(math.pi * k * pos)), 0.1) if pos is not None else 1.0
        bank.append((f, 10 ** (gdb / 20) * w, min(t60 / damping, MAX_T60)))
    return bank


def exciter(strike, rng):
    """Strike force pulse, area 1, 5 ms wide (soft mallet, hardness 0) down to 0.2 ms (hard, hardness 1), log-spaced.
    A wide pulse cannot excite modes above ~1/width, so softer = darker. Hard hits add a little contact noise.
    Gaussian, not a raised cosine: a 5 ms raised cosine has a spectral null at 400 Hz that silenced a 400 Hz mode.
    sigma = width / 6, so the pulse is -5 dB at 1/width Hz, -19 dB at 2/width, about -41 dB at 3/width (the Gaussian is cut at +-3 sigma)."""
    h = strike.get("hardness", 0.5)
    w = max(3, round(SR * 0.005 * 0.04 ** h))
    sig = w / 6
    ex = [math.exp(-0.5 * ((i + 0.5 - w / 2) / sig) ** 2) for i in range(w)]
    area = sum(ex)
    ex = [v / area for v in ex]
    nl = int(0.001 * SR)
    ex += [0.0] * max(0, nl - w)
    amp = 0.25 * h * h * 2 / w  # up to ~0.21 of the pulse peak (hardness 1), ~0.05 at 0.5
    for i in range(nl):
        ex[i] += amp * rng.uniform(-1, 1) * (1 - i / nl) ** 2
    return ex


def modal(bank, n, strike, rng):
    """Two-pole resonator per mode, y[i] = 2r cos(w) y[i-1] - r^2 y[i-2] + g x[i], r = exp(-6.91 / (T60 * SR)),
    driven by the strike; the sum is normalized to peak 1 so `gain_db` means the same as on other layers."""
    ex = exciter(strike, rng)
    ne = min(len(ex), n)
    out = [0.0] * n
    for f, gain, t60 in bank:
        w = 2 * math.pi * f / SR
        r = math.exp(-6.91 / (t60 * SR))
        c1, c2, g = 2 * r * math.cos(w), r * r, gain * math.sin(w)  # sin(w): a unit impulse rings at amplitude `gain`
        m = min(n, ne + int(t60 * SR * 4 / 3))  # stop at -80 dB: saves most of the work on short modes
        y1 = y2 = 0.0
        for i in range(ne):
            y1, y2 = c1 * y1 - c2 * y2 + g * ex[i], y1
            out[i] += y1
        for i in range(ne, m):
            y1, y2 = c1 * y1 - c2 * y2, y1
            out[i] += y1
    peak = max(map(abs, out), default=0) or 1.0
    return [v / peak for v in out]


NOTE_RE = re.compile(r"([A-Ga-g])([#b]?)(-?\d+)$")
SEMI = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_hz(v):
    """A number stays Hz; a scientific pitch name ("C6", "F#5", "Bb4", A4 = 440, equal temperament) becomes Hz."""
    if isinstance(v, str):
        m = NOTE_RE.match(v.strip())
        if not m:
            raise ValueError(f"bad note name {v!r} (use e.g. \"C6\", \"F#5\", \"Bb4\"; A4 = 440 Hz)")
        midi = 12 * (int(m[3]) + 1) + SEMI[m[1].upper()] + {"#": 1, "b": -1, "": 0}[m[2]]
        try:
            return 440.0 * 2 ** ((midi - 69) / 12)
        except OverflowError:
            raise ValueError(f"note {v!r} is out of range") from None
    return v


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def curve_error(spec, what):
    """None if `spec` is a number or [[t, value], ...] of numbers, else a message."""
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    if num(spec):
        return None
    if isinstance(spec, list) and spec and all(isinstance(p, list) and len(p) == 2 and num(p[0]) and num(p[1]) for p in spec):
        if any(b[0] < a[0] for a, b in zip(spec, spec[1:])):  # out of order, the curve silently holds one value
            return f"{what} breakpoints must be in time order (equal times = an instant step), got {spec!r}"
        return None
    return f"{what} must be a number or [[t, value], ...] breakpoints, got {spec!r}"


def freq_hz(spec):
    """A layer's `freq` (number, note name, or [[t, value], ...]) with note names turned into Hz."""
    if isinstance(spec, (list, tuple)):
        return [[pt[0], note_hz(pt[1])] if isinstance(pt, (list, tuple)) and len(pt) == 2 else pt for pt in spec]
    return note_hz(spec)


SCALES = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10), "major pentatonic": (0, 2, 4, 7, 9),
          "minor pentatonic": (0, 3, 5, 7, 10), "chromatic": tuple(range(12))}
SHARPS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
FLATS = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")


def parse_key(text):
    """"C major pentatonic", "C pentatonic" (= major pentatonic), "Am" (= A minor), "F#m pentatonic", "D" (= D major)
    -> (tonic 0-11, scale intervals). Scales: major, minor, major pentatonic, minor pentatonic, chromatic."""
    text = " ".join(text.split()) if isinstance(text, str) else text  # "C  major   pentatonic" is fine
    m = isinstance(text, str) and re.match(r"([A-Ga-g])([#b]?)(m?)(?:\s+(.+))?$", text)
    if not m:
        raise ValueError(f"bad key {text!r} (e.g. \"C major pentatonic\", \"Am\"; scales: {', '.join(SCALES)})")
    word = (m[4] or "").lower().strip()
    word = {"": "major", "pentatonic": "major pentatonic"}.get(word, word)
    if m[3]:  # "Am": minor, "Am pentatonic": minor pentatonic
        word = {"major": "minor", "major pentatonic": "minor pentatonic"}.get(word, word)
    if word not in SCALES:
        raise ValueError(f"unknown scale {word!r} in key {text!r} (use: {', '.join(SCALES)})")
    return (SEMI[m[1].upper()] + {"#": 1, "b": -1, "": 0}[m[2]]) % 12, SCALES[word]


def held_notes(layer):
    """{Hz: seconds that frequency is held} for a synth layer: a scalar for the whole layer, a breakpoint value
    across a flat segment, before the first point, and from the last point to the layer's end. Sweeps and
    zero-length steps hold nothing."""
    env = layer.get("env", {})
    length = max(env.get("attack", 0.002), 0.0005) + max(env.get("hold", 0.0), 0.0) + max(env.get("release", 0.1), 0.005)
    spec = layer.get("freq", 440)
    if "modes" in layer:  # sounds at freq / size; how long depends on the material, so count it as held
        size = layer.get("size", 1)
        return {spec / size: 1.0} if isinstance(spec, (int, float)) and isinstance(size, (int, float)) and size > 0 else {}
    if not isinstance(spec, (list, tuple)):
        return {spec: length}
    held = {}

    def add(v, t0, t1):
        if min(t1, length) > t0:
            held[v] = held.get(v, 0.0) + min(t1, length) - t0

    add(spec[0][1], 0.0, spec[0][0])
    for (t0, v0), (t1, v1) in zip(spec, spec[1:]):
        if v0 == v1:
            add(v0, t0, t1)
    add(spec[-1][1], spec[-1][0], length)
    return held


def key_warnings(patch):
    """Held notes (see held_notes; at least 20 ms) more than 30 cents off the patch's key."""
    if "key" not in patch:
        return []
    tonic, ivs = parse_key(patch["key"])
    key = " ".join(patch["key"].split())
    names = FLATS if re.match(r"[A-Ga-g]b|[Ff](?!#)", key) else SHARPS
    out, seen = [], {}
    vp = (patch.get("vary") or {}).get("pitch", 0)
    if isinstance(vp, (int, float)) and vp > 0.3:  # variants shift the whole sound by up to +-vary.pitch semitones
        out.append(f"{patch.get('name', '?')}: vary.pitch {vp:g} st moves variants up to {vp * 100:.0f}c off the scale "
                   "(keep it at 0.3 or less in a keyed pack)")
    for i, layer in enumerate(patch["layers"]):
        if layer.get("wave") in ("sample", "noise") or "grains" in layer:
            continue
        for hz, secs in sorted(held_notes(layer).items()):
            if not isinstance(hz, (int, float)) or hz <= 0 or secs < 0.02:  # shorter than 20 ms is a glide, not a note
                continue
            x = 69 + 12 * math.log2(hz / 440)
            n = min((n for n in range(round(x) - 6, round(x) + 7) if (n - tonic) % 12 in ivs), key=lambda n: abs(n - x))
            cents = (x - n) * 100
            if abs(cents) > 30:
                seen.setdefault((hz, n, cents), []).append(i)
    for (hz, n, cents), layers in seen.items():  # one WARN per distinct note, even when several layers hold it
        where = f"layer {layers[0]}" if len(layers) == 1 else f"layers {', '.join(map(str, layers))}"
        out.append(f"{patch.get('name', '?')}: {where} note {hz:g} Hz is {abs(cents):.0f}c {'above' if cents > 0 else 'below'} "
                   f"{names[n % 12]}{n // 12 - 1} (nearest note in {key})")
    return out


def modal_warnings(patch):
    """Modes layers whose fundamental (freq / size) is below 30 Hz: sub-audio rings read as dozens of hits and waste headroom."""
    out = []
    for i, layer in enumerate(patch["layers"]):
        f = layer.get("freq", 440)
        if "modes" in layer and isinstance(f, (int, float)) and f / layer.get("size", 1) < 30:
            out.append(f"{patch.get('name', '?')}: layer {i} modes fundamental {f / layer.get('size', 1):.1f} Hz (freq / size) "
                       "is below 30 Hz: sub-audio, the doctor reads it as many hits; raise freq or lower size")
    return out


def name_error(name):
    """None if `name` is safe as a file name on every OS (it becomes <out>/<name>.wav), else a message."""
    if not isinstance(name, str) or not name.strip():
        return f"must be a non-empty string, got {name!r}"
    bad = sorted({c for c in name if c in '\\/:*?"<>|' or ord(c) < 32})
    if bad:
        return f"{name!r} has {' '.join(map(repr, bad))}, which a file name cannot hold (use letters, digits, _ and -)"
    if name.split(".")[0].strip().lower() in WIN_DEVICES:
        return f"{name!r} is a reserved device name on Windows (con, prn, aux, nul, com1-9, lpt1-9), pick another"
    return None


WIN_DEVICES = {"con", "prn", "aux", "nul"} | {f"{d}{i}" for d in ("com", "lpt") for i in range(1, 10)}


def validate(patch):
    """Raise ValueError listing every unknown key or bad value, with a 'did you mean' hint."""
    import difflib
    if not isinstance(patch, dict) or "layers" not in patch:  # e.g. a manifest.json caught by a ** glob
        raise ValueError('not a patch: expected a JSON object with "layers"')
    errors = []

    def check(obj, kind, where):
        if not isinstance(obj, dict):
            errors.append(f"{where}: expected an object, got {type(obj).__name__}")
            return
        for key in obj:
            if key not in SCHEMA[kind]:
                hint = ALIASES.get(key) if ALIASES.get(key) in SCHEMA[kind] else None
                hint = hint or next(iter(difflib.get_close_matches(key, SCHEMA[kind], 1)), None)
                errors.append(f"{where}: unknown key {key!r}" + (f", did you mean {hint!r}?" if hint else
                                                                f" (allowed: {', '.join(sorted(SCHEMA[kind]))})"))
            elif kind == "patch" and key == "duration" and obj[key] is None:
                pass  # null = a one-shot (the SKILL.md template writes it)
            elif kind == "patch" and key == "duration" and obj[key] == 0:
                errors.append("patch.duration must be > 0 seconds for a loop; use null for a one-shot")
            elif key in NUMBERS.get(kind, ()) and not is_num(obj[key]):
                errors.append(f"{where}.{key} must be a number, got {obj[key]!r}")
            elif key in POSITIVE.get(kind, ()) and obj[key] <= 0:
                errors.append(f"{where}.{key} must be > 0, got {obj[key]!r}")
            elif key in MIN_ZERO.get(kind, ()) and obj[key] < 0:
                errors.append(f"{where}.{key} must be >= 0, got {obj[key]!r}")

    check(patch, "patch", "patch")
    if patch.get("name") not in (None, "") and (msg := name_error(patch["name"])):  # empty or null = use the file name
        errors.append(f"name: {msg}")
    if not (isinstance(patch.get("layers"), list) and patch["layers"]):
        errors.append(f"patch: 'layers' must be a non-empty list of layer objects, got {patch.get('layers')!r}")
    for name in ("master", "vary", "expect", "render"):
        if name in patch:
            check(patch[name], name, name)
    n = (patch.get("render") or {}).get("variants", 0) if isinstance(patch.get("render"), dict) else 0
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        errors.append(f"render.variants must be an integer >= 0, got {n!r}")
    mu = patch["render"].get("mutate", 0) if isinstance(patch.get("render"), dict) else 0
    if not (is_num(mu) and 0 <= mu <= 1):
        errors.append(f"render.mutate must be a number from 0 to 1 (0.1-0.2 is a family, 0.5+ is a different sound), got {mu!r}")
    if "key" in patch:
        try:
            parse_key(patch["key"])
        except ValueError as e:
            errors.append(f"key: {e}")
    pitch = (patch.get("expect") or {}).get("pitch") if isinstance(patch.get("expect"), dict) else None
    if pitch is not None and pitch not in doctor.PITCH_SHAPES:
        errors.append(f"expect.pitch must be one of {doctor.PITCH_SHAPES}, got {pitch!r}")
    ex = patch["expect"] if isinstance(patch.get("expect"), dict) else {}
    for k in sorted(set(ex) & SCHEMA["expect"] - {"pitch", "allow", "ref", "ref_distance"}):  # the rest are [lo, hi]
        r = ex[k]
        if not (isinstance(r, list) and len(r) == 2 and all(map(is_num, r)) and r[0] <= r[1]):
            errors.append(f"expect.{k} must be a range [lo, hi] of two numbers with lo <= hi, got {r!r}")
    if "ref" in ex and (not isinstance(ex["ref"], str) or not ex["ref"].strip()):
        errors.append("expect.ref must be a file path (relative to the patch file)")
    if "ref_distance" in ex and (isinstance(ex["ref_distance"], bool) or not isinstance(ex["ref_distance"], (int, float))
                                 or ex["ref_distance"] <= 0 or "ref" not in ex):
        errors.append("expect.ref_distance must be a number > 0 and needs expect.ref")
    allow = patch["expect"].get("allow", []) if isinstance(patch.get("expect"), dict) else []
    if not isinstance(allow, list):
        errors.append(f"expect.allow must be a list of ids: {', '.join(doctor.WARNS)}")
    for a in allow if isinstance(allow, list) else []:
        if a not in doctor.WARNS:
            hint = next(iter(difflib.get_close_matches(str(a), doctor.WARNS, 1)), None)
            errors.append(f"expect.allow: unknown id {a!r}" + (f", did you mean {hint!r}?" if hint else f" (allowed: {', '.join(doctor.WARNS)})"))
    if isinstance(patch.get("master"), dict) and "reverb" in patch["master"]:
        check(patch["master"]["reverb"], "reverb", "master.reverb")
        if isinstance(patch["master"]["reverb"], dict) and "decay" not in patch["master"]["reverb"]:
            errors.append('master.reverb needs "decay" (RT60 in seconds, e.g. 0.4)')
    for i, layer in enumerate(patch["layers"] if isinstance(patch.get("layers"), list) else []):
        where = f"layers[{i}]"
        check(layer, "layer", where)
        if not isinstance(layer, dict):
            continue
        for name in ("env", "jitter", "fm", "vibrato", "strike", "crush", "ring", "shape", "pluck"):
            if name in layer:
                check(layer[name], name, f"{where}.{name}")
        at = layer.get("at", [0])
        if not (isinstance(at, list) and at and all(is_num(t) and t >= 0 for t in at)):
            errors.append(f"{where}.at must be a list of start times in seconds (>= 0), e.g. [0, 0.25], got {at!r}")
        parts = layer.get("partials", [])
        if not (isinstance(parts, list) and all(isinstance(p, list) and len(p) in (2, 3) and all(map(is_num, p))
                                                and p[0] > 0 for p in parts)):
            errors.append(f"{where}.partials must be [[ratio, gain_db], ...] or [[ratio, gain_db, release_scale], ...] "
                          f"with ratio > 0, got {parts!r}")
        if not isinstance(layer.get("filters", []), list):
            errors.append(f"{where}.filters must be a list of filters, e.g. [{{\"type\": \"lowpass\", \"cutoff\": 2000}}], got {layer['filters']!r}")
        for j, flt in enumerate(layer.get("filters", []) if isinstance(layer.get("filters", []), list) else []):
            check(flt, "filter", f"{where}.filters[{j}]")
            if isinstance(flt, dict) and flt.get("type") not in FILTERS:
                errors.append(f"{where}.filters[{j}]: type must be one of {FILTERS}")
            if isinstance(flt, dict) and (msg := curve_error(flt.get("cutoff"), "cutoff")):
                errors.append(f"{where}.filters[{j}]: {msg} (Hz only, no note names)")
        try:
            if msg := curve_error(freq_hz(layer.get("freq", 440)), "freq"):
                errors.append(f"{where}: {msg}")
        except ValueError as ex:
            errors.append(f"{where}.freq: {ex}")
        for name, key in (("fm", "index"), ("vibrato", "depth")):
            if isinstance(layer.get(name), dict) and key in layer[name] and (msg := curve_error(layer[name][key], f"{name}.{key}")):
                errors.append(f"{where}.{msg}")
        if layer.get("wave", "sine") not in WAVES + ("sample",):
            errors.append(f"{where}: wave must be one of {WAVES + ('sample',)}")
        if not isinstance(layer.get("lead", False), bool):
            errors.append(f"{where}: lead must be true or false")
        if layer.get("wave") == "sample" and not layer.get("file"):
            errors.append(f"{where}: a sample layer needs 'file' (a path, or a list of paths for variants)")
        crop = [k for k in ("file", "start", "length") if k in layer]
        if crop and layer.get("wave") != "sample":  # else it silently renders a 440 Hz sine
            errors.append(f"{where}: {', '.join(map(repr, crop))} only work{'s' * (len(crop) == 1)} on a sample layer, "
                          'did you mean to add "wave": "sample"?')
        errors += modes_errors(layer, where)
        errors += fx_errors(layer, where)
        errors += doppler_errors(layer, where)
    errors += texture_errors(patch)
    errors += ucs_errors(patch)
    errors += caption_errors(patch)
    if errors:
        raise ValueError("invalid patch:\n  " + "\n  ".join(errors))


def modes_errors(layer, where):
    """Problems with a layer's modal keys (modes, strike, size, damping), as messages."""
    import difflib
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    out = []
    if "modes" not in layer:
        return [f"{where}: '{k}' only works on a layer with 'modes'" for k in ("strike", "size", "damping") if k in layer]
    spec = layer["modes"]
    if isinstance(spec, str):
        if spec not in MATERIALS:
            hint = next(iter(difflib.get_close_matches(spec, MATERIALS, 1)), None)
            out.append(f"{where}.modes: unknown material {spec!r}" + (f", did you mean {hint!r}?" if hint else
                                                                    f" (use: {', '.join(MATERIALS)})"))
    elif not (isinstance(spec, list) and spec and all(isinstance(m, list) and len(m) == 3 and all(map(num, m))
                                                      and m[0] > 0 and m[2] > 0 for m in spec)):
        out.append(f"{where}.modes: use a material ({', '.join(MATERIALS)}) or [[ratio, gain_db, t60_s], ...] "
                   f"with ratio > 0 and t60_s > 0, got {spec!r}")
    elif len(spec) > MAX_MODES:
        out.append(f"{where}.modes: at most {MAX_MODES} modes, got {len(spec)} (the quietest high ones add little)")
    clash = [k for k in ("wave", "partials", "fm", "vibrato", "detune_cents", "duty", "file") if k in layer]
    if clash:
        out.append(f"{where}: a 'modes' layer makes its own sound, remove {', '.join(map(repr, clash))}")
    try:
        f = freq_hz(layer.get("freq", 440))
    except ValueError:
        f = None  # already reported by the freq check
    if f is not None and not (num(f) and f > 0):
        out.append(f"{where}.freq: a 'modes' layer needs one fundamental > 0 (Hz or a note name, no sweep), got {f!r}")
    for k in ("size", "damping"):
        if k in layer and not (num(layer[k]) and layer[k] > 0):
            out.append(f"{where}.{k}: must be a number > 0, got {layer[k]!r}")
    if not out and num(f) and f > 0:
        lowest = f / layer.get("size", 1) * min(r for r in (MATERIALS[spec][0] if isinstance(spec, str) else [m[0] for m in spec]))
        if lowest >= 0.45 * SR:
            out.append(f"{where}: every mode is at or above {0.45 * SR:.0f} Hz (lowest {lowest:.0f} Hz), the layer would be "
                       "silent; lower freq or raise size")
    strike = layer.get("strike", {})
    v = strike.get("hardness", 0.5) if isinstance(strike, dict) else 0.5
    if not (num(v) and 0 <= v <= 1):
        out.append(f"{where}.strike.hardness: must be a number from 0 to 1, got {v!r}")
    v = strike.get("position", 0.5) if isinstance(strike, dict) else 0.5
    if not (num(v) and 0 < v < 1):  # the very ends are a node of every mode: all would sit on the 0.1 floor
        out.append(f"{where}.strike.position: must be a number between 0 and 1 (not 0 or 1, the ends are a node "
                   f"of every mode), got {v!r}")
    return out


def sample_curve(spec, n, scale=1.0):
    """A number, or [[t, value], ...] breakpoints (t in seconds). Equal t = instant step.
    Positive values interpolate in log space, so Hz sweeps sound even."""
    if isinstance(spec, (int, float)):
        return [spec * scale] * n
    pts = [(float(t), float(v) * scale) for t, v in spec]
    out, i = [], 0
    for s in range(n):
        t = s / SR
        while i + 1 < len(pts) and t >= pts[i + 1][0]:
            i += 1
        t0, v0 = pts[i]
        if i + 1 == len(pts) or t < t0:
            out.append(v0)
            continue
        t1, v1 = pts[i + 1]
        x = (t - t0) / (t1 - t0)
        out.append(v0 * (v1 / v0) ** x if v0 > 0 and v1 > 0 else v0 + (v1 - v0) * x)
    return out


def polyblep(p, dt):
    # Band-limits the waveform jump so square/saw don't alias into harshness.
    if p < dt:
        p /= dt
        return p + p - p * p - 1
    if p > 1 - dt:
        p = (p - 1) / dt
        return p * p + p + p + 1
    return 0.0


def oscillator(kind, freqs, duty, rng, fm=None):
    """fm = (ratio, index per sample): sine phase-modulated by a sine at ratio * freq."""
    out, ph, mph = [], 0.0, 0.0
    for s, f in enumerate(freqs):
        dt = min(max(f, 0.0) / SR, 0.5)
        if kind == "sine":
            v = math.sin(2 * math.pi * ph + (fm[1][s] * math.sin(2 * math.pi * mph) if fm else 0.0))
            if fm:
                mph = (mph + f * fm[0] / SR) % 1.0
        elif kind == "triangle":
            v = 4 * abs(ph - 0.5) - 1
        elif kind == "square":
            v = (1.0 if ph < duty else -1.0) + polyblep(ph, dt) - polyblep((ph - duty) % 1.0, dt)
        elif kind == "saw":
            v = 2 * ph - 1 - polyblep(ph, dt)
        else:
            v = rng.uniform(-1, 1)
        out.append(v)
        ph += dt
        if ph >= 1:
            ph -= 1
    return out


def svf(x, kind, cutoffs, q):
    """Zavalishin TPT state-variable filter; stable under fast cutoff sweeps."""
    k = 1.0 / q
    ic1 = ic2 = 0.0
    out = []
    for v0, fc in zip(x, cutoffs):
        g = math.tan(math.pi * min(max(fc, 10.0), 0.45 * SR) / SR)
        a1 = 1 / (1 + g * (g + k))
        a2 = g * a1
        a3 = g * a2
        v3 = v0 - ic2
        v1 = a1 * ic1 + a2 * v3
        v2 = ic2 + a2 * ic1 + a3 * v3
        ic1 = 2 * v1 - ic1
        ic2 = 2 * v2 - ic2
        if kind == "lowpass":
            out.append(v2)
        elif kind == "highpass":
            out.append(v0 - k * v1 - v2)
        else:
            out.append(k * v1)  # unity gain at center
    return out


def reverb(x, mix, decay, circular=False):
    """Small Schroeder room: 4 damped combs + 2 allpasses. `decay` = RT60 seconds.
    circular=True processes the buffer twice and keeps the second pass, so loops wrap their tail."""
    src = x + x if circular else x
    wet = [0.0] * len(src)
    for d in (1116, 1188, 1277, 1356):
        fb = 10 ** (-3 * d / (decay * SR))
        line, lp, i = [0.0] * d, 0.0, 0
        for s, v in enumerate(src):
            y = line[i]
            lp = y * 0.7 + lp * 0.3  # damping: tails get darker like real rooms
            line[i] = v + lp * fb
            i = (i + 1) % d
            wet[s] += y * 0.25
    for d in (556, 441):
        line, i = [0.0] * d, 0
        for s, v in enumerate(wet):
            y = line[i]
            line[i] = v + y * 0.5
            wet[s] = y - v * 0.5
            i = (i + 1) % d
    out = [(1 - mix) * a + mix * b for a, b in zip(src, wet)]
    return out[len(x):] if circular else out


_audio = {}


def load_audio(path):
    """Any audio file -> mono float list at SR. PCM WAV at SR is read natively; anything else needs ffmpeg."""
    if path not in _audio:
        _audio[path] = doctor.read_wav_at(path, SR)
    return _audio[path]


# --- v0.7 Package Y: per-layer effects (run right after the oscillator: shape, ring, crush, then filters, drive, envelope) ---

def fx_errors(layer, where):
    """Problems with a layer's effect keys (crush, ring, shape), as messages."""
    import difflib
    out = []
    pl = layer.get("pluck")
    if pl is not None and layer.get("wave") != "pluck":
        out.append(f'{where}: "pluck" settings only work on a pluck layer, add "wave": "pluck"')
    if layer.get("wave") == "pluck":
        clash = [k for k in ("fm", "vibrato", "detune_cents", "duty", "modes", "file") if k in layer]
        if clash:
            out.append(f"{where}: a pluck layer makes its own sound, remove {', '.join(map(repr, clash))}")
        try:
            f = freq_hz(layer.get("freq", 440))
        except ValueError:
            f = None  # already reported by the freq check
        if f is not None and not (is_num(f) and PLUCK_HZ[0] <= f <= PLUCK_HZ[1]):
            out.append(f"{where}.freq: a pluck layer needs one pitch from {PLUCK_HZ[0]} to {PLUCK_HZ[1]} Hz (a number or a note "
                       f"name, no sweep), got {f!r}")
    if isinstance(pl, dict):
        for k, lo, hi in (("decay", 0.02, 5.0), ("brightness", 0.0, 1.0), ("position", 0.0, 0.5)):
            v = pl.get(k, lo if k == "position" else 0.5)
            if not (is_num(v) and lo <= v <= hi):
                out.append(f"{where}.pluck.{k}: must be a number from {lo:g} to {hi:g}, got {v!r}")
    sh = layer.get("shape")
    if isinstance(sh, dict):
        if sh.get("type") not in SHAPES:
            hint = next(iter(difflib.get_close_matches(str(sh.get("type")), SHAPES, 1)), None)
            out.append(f"{where}.shape.type: must be one of {SHAPES}, got {sh.get('type')!r}" + (f", did you mean {hint!r}?" if hint else ""))
        a = sh.get("amount", 1)
        if not (is_num(a) and a >= 0):
            out.append(f"{where}.shape.amount: must be a number >= 0 (0 = no change, 1 = default, 5+ = extreme), got {a!r}")
    r = layer.get("ring")
    if isinstance(r, dict):
        try:
            fh = freq_hz(r["freq"]) if "freq" in r else None
            msg = curve_error(fh, "freq") if "freq" in r else "freq is required (the carrier, Hz or [[t, Hz], ...])"
        except ValueError as e:
            msg = str(e)
        if msg:
            out.append(f"{where}.ring: {msg}")
        elif not all(v > 0 for v in ([fh] if is_num(fh) else [p[1] for p in fh])):
            out.append(f"{where}.ring.freq: carrier frequencies must be > 0, got {r['freq']!r}")
        m = r.get("mix", 1)
        if not (is_num(m) and 0 <= m <= 1):
            out.append(f"{where}.ring.mix: must be a number from 0 (dry) to 1 (only the sidebands), got {m!r}")
    c = layer.get("crush")
    if isinstance(c, dict):
        b = c.get("bits", 16)
        if not (is_num(b) and 1 <= b <= 16 and b == int(b)):
            out.append(f"{where}.crush.bits: must be a whole number from 1 to 16, got {b!r}")
        r = c.get("rate", SR)
        if not (is_num(r) and 100 <= r <= SR):
            out.append(f"{where}.crush.rate: must be a number from 100 to {SR} Hz (the sample rate it holds each value at), got {r!r}")
    return out


def fx_crush(x, spec):
    """Bitcrusher + sample-rate reducer. Aliasing is the point: nothing band-limits the hold, so it folds back as
    inharmonic grit (that is the lo-fi sound; the doctor's `harsh` WARN will often say so, allow it in expect).
    bits: symmetric mid-tread quantizer relative to the layer's own peak: 2^bits - 1 levels from -peak to +peak (0 is a
    level, so silence stays silent and the layer still ends at zero; the top and bottom levels match, no DC is added).
    1 bit is the sign: a square wave at the layer's peak (0 stays 0). rate: hold each value for SR / rate samples (fractional steps average out)."""
    bits, rate = int(spec.get("bits", 16)), spec.get("rate", SR)
    peak = max(map(abs, x), default=0) or 1.0
    q = 2 ** (bits - 1) - 1  # levels -q .. q, step peak / q (bits 1: sign, below)
    if rate < SR:
        step, nxt, held, out = SR / rate, 0.0, 0.0, []
        for i, v in enumerate(x):
            if i >= nxt:
                held, nxt = v, nxt + step
            out.append(held)
        x = out
    if q == 0:
        return [math.copysign(peak, v) if v else 0.0 for v in x]
    return [round(v / peak * q) * peak / q for v in x]


PLUCK_HZ = (30, 8000)  # below 30 Hz the delay line is 1500+ samples of rumble; above 8 kHz it is under 6 samples long


def _ap_delay(w, eta):
    """Phase delay in samples at w rad/sample of the first-order allpass (eta + z^-1) / (1 + eta z^-1)."""
    z = cmath.exp(-1j * w)
    return -cmath.phase((eta + z) / (1 + eta * z)) / w


def pluck(layer, n, pitch, rng):
    """Karplus-Strong string, tuned: a delay line of N samples recirculating through a damping filter and a first-order
    allpass. The loop must last SR / f samples exactly; a plain integer delay is off by up to half a sample, which at
    C7 (21 samples) is +-24 cents. So N = whole samples, the damping filter's own delay is computed at f, and the allpass
    coefficient is bisected until the allpass phase delay at f makes up the remaining 0.5-1.5 samples, which gets the
    fundamental on pitch to a fraction of a cent.
    decay: seconds for the fundamental to fall 60 dB (the loop gain makes up what the damping filter takes from the
    fundamental, capped at 0.9999 so the loop stays below 1; when the filter alone would cost more than `decay` allows,
    which happens for dark high notes, the damping is eased just enough, so brightness is a minimum and a high note
    rings as long as asked, only brighter). brightness 0-1: the damping filter y = a x[n] + (1 - a) x[n-1], a = 0.5 + 0.5 b;
    0 is the classic KS two-point average (soft, high harmonics die first), 1 is no filter (the noise burst rings as is).
    position 0-0.5: where the string is plucked, as a fraction of its length; the excitation is combed so harmonics at
    multiples of 1/position vanish (0.5 = no even harmonics, hollow; small = thin, nasal). 0 = no comb.
    Excitation: white noise from `rng` (so it is deterministic per seed), mean removed. Output peak is 1."""
    spec = layer.get("pluck", {})
    f = min(max(freq_hz(layer.get("freq", 440)) * pitch, PLUCK_HZ[0]), PLUCK_HZ[1])
    decay, bright, pos = spec.get("decay", 0.6), spec.get("brightness", 0.5), spec.get("position", 0.0)
    a = 0.5 + 0.5 * bright
    w = 2 * math.pi * f / SR
    # The loop gain g stays under 1 (0.9999), so the damping filter alone must not cost the fundamental more than the
    # whole round-trip loss that `decay` asks for (10^(-3 / (f decay))): at 4 kHz a soft filter loses ~5% a trip and the
    # note died in 50 ms whatever `decay` said. Raise `a` (less damping) just far enough: brightness is a minimum.
    need = 10 ** (-3 / (f * decay)) / 0.9999
    mag = lambda a_: math.sqrt(a_ * a_ + (1 - a_) ** 2 + 2 * a_ * (1 - a_) * math.cos(w))  # noqa: E731
    if mag(a) < need:
        lo_a, hi_a = a, 1.0
        for _ in range(50):
            mid_a = (lo_a + hi_a) / 2
            lo_a, hi_a = (mid_a, hi_a) if mag(mid_a) < need else (lo_a, mid_a)
        a = hi_a
    z = a + (1 - a) * cmath.exp(-1j * w)
    tau_fir = -cmath.phase(z) / w
    want = SR / f - tau_fir  # samples the delay line + allpass must supply
    size = int(want - 0.5)
    lo, hi = -0.9, 0.9  # allpass delay falls as eta rises
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _ap_delay(w, mid) > want - size else (lo, mid)
    eta = (lo + hi) / 2
    g = min(0.9999, 10 ** (-3 / (f * decay)) / abs(z))
    line = [rng.uniform(-1, 1) for _ in range(size)]
    mean = sum(line) / size
    line = [v - mean for v in line]
    # A one-period noise burst has a random fundamental (about 23 dB between seeds), so some takes were loud and bright
    # and others quiet and thin. Replace the burst's fundamental by one of fixed size (the burst's rms) and random phase.
    re_ = sum(v * math.cos(2 * math.pi * i / size) for i, v in enumerate(line)) * 2 / size
    im_ = sum(v * math.sin(2 * math.pi * i / size) for i, v in enumerate(line)) * 2 / size
    rms = math.sqrt(sum(v * v for v in line) / size)
    ph = rng.uniform(0, 2 * math.pi)
    line = [v - re_ * math.cos(2 * math.pi * i / size) - im_ * math.sin(2 * math.pi * i / size)
            + rms * math.cos(2 * math.pi * i / size + ph) for i, v in enumerate(line)]
    k = round(pos * size)
    if k:
        line = [line[i] - line[i - k] for i in range(size)]
    out, i, fir_prev, ap_in, ap_out = [], 0, 0.0, 0.0, 0.0
    for _ in range(n):
        y = line[i]
        out.append(y)
        fir = a * y + (1 - a) * fir_prev
        fir_prev = y
        ap_out = eta * fir + ap_in - eta * ap_out
        ap_in = fir
        line[i] = g * ap_out
        i = i + 1 if i + 1 < size else 0
    peak = max(map(abs, out), default=0) or 1.0
    return [v / peak for v in out]


def fx_shape(x, spec):
    """Waveshaper, relative to the layer's own peak: the signal is scaled to +-(1 + amount) and run through a curve that
    stays inside +-1. fold: triangle wavefolder, the peak folds back instead of clipping (bright, metallic, FM-like; odd
    harmonics only); hard: clip at +-1 (like `drive` but a corner, not a tanh: harsher, more harmonics at the same
    amount); asym: tanh on the positive half, a half-height tanh on the negative one (even harmonics, warm to fuzzy).
    DC (asym, and fold of an off-centre wave, make it) is removed by a one-pole blocker, about 7 Hz, not by subtracting the
    mean: a mean taken over a decaying source leaves an offset over the tail and a step at the start. The blocker is not
    free of that either: a decaying source with asym 3 carries a smooth DC bump for about 23 ms. The result is scaled
    back to the input's peak, so `gain_db` means what it does on an unshaped layer. For a source without DC and above
    ~100 Hz, amount 0 leaves fold and hard unchanged to within a few percent (a DC input is blocked, like any DC); asym still rounds the peaks
    (tanh at +-1 is 0.76). `drive` stays the plain tanh."""
    kind, k = spec["type"], 1 + spec.get("amount", 1)
    peak = max(map(abs, x), default=0) or 1.0
    if kind == "fold":
        y = [2 / math.pi * math.asin(math.sin(math.pi / 2 * v / peak * k)) for v in x]
    elif kind == "hard":
        y = [max(-1.0, min(1.0, v / peak * k)) for v in x]
    else:
        y = [math.tanh(v / peak * k) if v >= 0 else 0.5 * math.tanh(2 * v / peak * k) for v in x]
    prev_in = prev_out = 0.0
    for i, v in enumerate(y):  # y[n] = x[n] - x[n-1] + R y[n-1]
        prev_out = v - prev_in + 0.999 * prev_out
        prev_in, y[i] = v, prev_out
    top = max(map(abs, y), default=0) or 1.0
    return [v * peak / top for v in y]


def fx_ring(x, spec, pitch):
    """Ring modulation: x * sin(carrier), mixed with the dry signal. A tone at f and a carrier at c leave f - c and f + c
    and nothing at f (mix 1): inharmonic, so robot, sci-fi, metallic. The carrier follows `pitch` like filter cutoffs do,
    so vary/jitter keep the relationship. Carriers above 0.45 * SR fold back (aliasing, as with any ring modulator here)."""
    mix = spec.get("mix", 1)
    car = sample_curve(freq_hz(spec["freq"]), len(x), pitch)
    ph, out = 0.0, []
    for v, f in zip(x, car):
        out.append((1 - mix) * v + mix * v * math.sin(2 * math.pi * ph))
        ph = (ph + f / SR) % 1.0
    return out


def render_layer(layer, rng, pitch, gain_db):
    partials = layer.get("partials")
    if partials:  # [[ratio, gain_db, release_scale?], ...]: additive/modal timbres (wood, bell, metal)
        base = {k: v for k, v in layer.items() if k != "partials"}
        outs = []
        for ratio, gdb, *scale in partials:
            env = dict(base.get("env", {}))
            env["release"] = env.get("release", 0.1) * (scale[0] if scale else 1)
            outs.append(render_layer({**base, "env": env, "gain_db": base.get("gain_db", 0) + gdb}, rng, pitch * ratio, gain_db))
        mix = [0.0] * max(map(len, outs))
        for o in outs:
            for i, v in enumerate(o):
                mix[i] += v
        return mix

    kind = layer.get("wave", "sine")
    if kind not in WAVES + ("sample",):
        raise ValueError(f"unknown wave {kind!r}, use one of {WAVES + ('sample',)}")
    if kind == "sample":  # a recording; pitch = playback rate, so higher is also shorter
        src = load_audio(layer["file"])
        src = src[int(layer.get("start", 0) * SR):]
        if "length" in layer:
            src = src[: int(layer["length"] * SR)]
        if len(src) < 2:
            raise ValueError(f"sample {os.path.basename(layer['file'])}: start {layer.get('start', 0)} s / length "
                             f"{layer.get('length', '-')} leave nothing to play (the file is {len(load_audio(layer['file'])) / SR:.3f} s)")
        x = []
        for i in range(int((len(src) - 1) / pitch)):  # linear interpolation: nearest-neighbour adds audible grit
            p = i * pitch
            k = int(p)
            x.append(src[k] + (src[k + 1] - src[k]) * (p - k))
        dur = len(x) / SR
        env = {"attack": 0.001, "hold": max(0.0, dur - 0.011), "release": 0.01, "curve": 1, **layer.get("env", {})}
    elif "modes" in layer:  # the T60s shape the decay; the env only guards the ends: hold 75%, fade the last 25% to 0
        bank = mode_bank(layer, pitch)
        if not bank:  # validation catches this at the written pitch; vary/jitter can still push it over
            print(f"WARN modes layer at {freq_hz(layer.get('freq', 440)) * pitch:.0f} Hz: every mode is at or above "
                  f"{0.45 * SR:.0f} Hz, the layer is silent", file=sys.stderr)
        ring = max((t for _, _, t in bank), default=0.05)
        env = {"attack": 0.0005, "hold": 0.75 * ring, "release": 0.25 * ring, "curve": 1, **layer.get("env", {})}
    elif kind == "pluck":  # the loop decays by itself; the env only guards the ends: hold 70% of `decay`, fade the last 30%
        t60 = layer.get("pluck", {}).get("decay", 0.6)
        env = {"attack": 0.0005, "hold": 0.7 * t60, "release": 0.3 * t60, "curve": 1, **layer.get("env", {})}
    else:
        env = layer.get("env", {})
    a = max(env.get("attack", 0.002), 0.0005)  # floor = no start click
    h = max(env.get("hold", 0.0), 0.0)
    r = max(env.get("release", 0.1), 0.005)
    curve = env.get("curve", 2.0)
    n = int((a + h + r) * SR)
    if kind == "sample":
        n = min(n, len(x))
        x = x[:n]
        r = max(0.005, n / SR - a - h)
    elif "modes" in layer:
        x = modal(bank, n, layer.get("strike", {}), rng)
    elif "grains" in layer:
        x = grains(layer["grains"], n, pitch, rng)
    else:
        x = synth(layer, kind, n, pitch, rng)

    # Package Y effects: right after the oscillator, so `filters` (and drive) tame what they add
    if "shape" in layer:
        x = fx_shape(x, layer["shape"])
    if "ring" in layer:
        x = fx_ring(x, layer["ring"], pitch)
    if "crush" in layer:
        x = fx_crush(x, layer["crush"])

    gust = gust_signal(layer["gust"], n, rng) if "gust" in layer else None
    for flt in layer.get("filters", []):
        if flt.get("type") not in FILTERS:
            raise ValueError(f"unknown filter {flt.get('type')!r}, use one of {FILTERS}")
        cut = sample_curve(flt["cutoff"], n, pitch)
        if gust and layer["gust"].get("cutoff"):
            cut = [c * 2 ** (0.5 * layer["gust"]["cutoff"] * v) for c, v in zip(cut, gust)]
        x = svf(x, flt["type"], cut, flt.get("q", 0.707))

    drive = layer.get("drive", 0)
    if drive:
        norm = math.tanh(1 + drive)
        x = [math.tanh(v * (1 + drive)) / norm for v in x]
    if gust and layer["gust"].get("gain_db"):
        x = [s * 10 ** (layer["gust"]["gain_db"] * (v - 1) / 40) for s, v in zip(x, gust)]

    g = 10 ** ((layer.get("gain_db", 0) + gain_db) / 20)
    ai, hi = a * SR, (a + h) * SR
    rn = max(n - hi, 1)
    for s in range(n):
        if s < ai:
            amp = s / ai
        elif s < hi:
            amp = 1.0
        else:
            amp = max(0.0, 1 - (s - hi) / rn) ** curve  # always lands on 0 = no end click
        x[s] *= amp * g
    if "doppler" in layer:
        x = doppler(x, layer["doppler"])
    return x


# --- v0.8 Doppler: a source moving in a straight line past the listener -----------------------------------------------
SPEED_OF_SOUND = 343.0  # m/s, air at 20 C


def doppler_errors(layer, where):
    d = layer.get("doppler")
    if d is None:
        return []
    if not isinstance(d, dict):
        return [f'{where}: doppler must be an object like {{"speed": 30, "distance": 5, "pass": 1.0}}, got {d!r}']
    out = [f"{where}.doppler: unknown key {k!r} (allowed: speed, distance, pass)" for k in d if k not in SCHEMA["doppler"]]
    v, dist, p = d.get("speed"), d.get("distance"), d.get("pass", 0)
    if not (is_num(v) and 0 < v < SPEED_OF_SOUND):
        out.append(f"{where}.doppler.speed: m/s, above 0 and below the speed of sound ({SPEED_OF_SOUND:g}), got {v!r}")
    if not (is_num(dist) and dist > 0):
        out.append(f"{where}.doppler.distance: the closest distance in m, above 0, got {dist!r}")
    if not (is_num(p) and p >= 0):
        out.append(f"{where}.doppler.pass: the second into the layer when the source is closest, 0 or more, got {p!r}")
    return out


def doppler(x, spec):
    """The layer as heard from `distance` m while it moves past at `speed` m/s, closest at `pass` s. Each output sample
    hears the source at its emission time tau, where t = tau + (r(tau) - distance) / c, read with linear interpolation: that is the physical pitch curve f*c/(c - v cos). The level follows
    distance / r, and a one-pole lowpass at 500 kHz*m / r dulls far sound. The travel time of the first sample is cut
    (a game sound starts when it is triggered), so the closest point is heard (r(0) - distance) / c before `pass`."""
    v, d, p = float(spec["speed"]), float(spec["distance"]), float(spec.get("pass", 0))
    n = len(x)
    if n < 2:
        return x

    def r(k):
        return math.hypot(d, v * (k / SR - p))
    arrive = [k + (r(k) - d) / SPEED_OF_SOUND * SR for k in range(n)]  # rising, since v < c
    out, k, lp = [], 0, 0.0
    for i in range(math.ceil(arrive[0]), int(arrive[-1])):
        while arrive[k + 1] <= i:
            k += 1
        frac = (i - arrive[k]) / (arrive[k + 1] - arrive[k])
        dist = r(k + frac)
        # ponytail: a rough fit (about 5 kHz at 100 m), not an air-absorption model; per-band ISO 9613-1 if it matters
        fc = 500000.0 / dist
        a = 1.0 if fc >= 20000 else 1 - math.exp(-2 * math.pi * fc / SR)
        lp += a * (x[k] + (x[k + 1] - x[k]) * frac - lp)
        out.append(lp * d / dist)
    return out


def synth(layer, kind, n, pitch, rng):
    if kind == "pluck":
        return pluck(layer, n, pitch, rng)
    freqs = sample_curve(layer.get("freq", 440), n, pitch)
    vib = layer.get("vibrato")
    if vib:
        depth = sample_curve(vib.get("depth", 0.5), n)
        freqs = [f * 2 ** (d * math.sin(2 * math.pi * vib.get("rate", 6) * s / SR) / 12)
                 for s, (f, d) in enumerate(zip(freqs, depth))]
    fm = layer.get("fm")
    fm = (fm.get("ratio", 2), sample_curve(fm.get("index", 1), n)) if fm else None
    cents = layer.get("detune_cents", 0)
    duty = layer.get("duty", 0.5)
    if cents and kind != "noise":
        up = oscillator(kind, [f * 2 ** (cents / 2400) for f in freqs], duty, rng, fm)
        dn = oscillator(kind, [f * 2 ** (-cents / 2400) for f in freqs], duty, rng, fm)
        x = [(u + d) * 0.5 for u, d in zip(up, dn)]
    else:
        x = oscillator(kind, freqs, duty, rng, fm)
    return x


# --- Textures (v0.7): "grains" layers, "gust" modulation, render.loop crossfade -------------------------------------
# Rain, wind, fire and water are not one sound but thousands of tiny ones over a noise floor that drifts. Sources:
# - Rain. Audiokinetic, "Generating Rain With Pure Synthesis" (https://www.audiokinetic.com/en/generating-rain-with-pure-synthesis/):
#   rain is millions of merging bubbles, so its spectrum is noise-like; a white-noise layer under a random-LFO EQ, plus
#   single drops from a sine with a pitch envelope. Farnell, Designing Sound, Practical 15 "Rain" (MIT Press code,
#   https://mitp-content-server.mit.edu/books/content/sectbyfn/books_pres_0/8375/designing_sound.zip/practical15.html):
#   dense impulse "spike rain" high-passed at 2 kHz, drops on water as entrained bubbles. A single drop lasts about
#   10-20 ms (https://github.com/747745124/Raindrop-Generator, after the DAFx paper "Computational Real-time Sound
#   Synthesis of Rain").
# - Bubbles (water, rain on water). Moss et al., "Sounding Liquids" (UNC TR09-012, https://techreports.cs.unc.edu/papers/09-012.pdf),
#   restating van den Doel 2005 (ACM TAP 2(4)): a bubble is a damped sine, A0 sin(2 pi f(t) t) e^(-beta0 t), Minnaert
#   f0 * r0 ~ 3 m/s, beta0 = pi f0 delta_tot, and the pitch rises as it nears the surface: f(t) = f0 (1 + xi beta0 t),
#   xi ~ 0.1 from van den Doel's listening test. delta_rad = sqrt(3 gamma p0 / (rho c^2)) = 0.0138 for air in water
#   (gamma 1.4, p0 101325 Pa, rho 998 kg/m3, c 1497 m/s: my arithmetic). Thermal damping needs a constant the paper
#   does not give in numbers, so it is left out: bubbles ring a little long (my simplification). At 2 kHz that gives
#   T60 = 6.91 / beta0 = 80 ms, close to the 0.08 s decay of Farnell's bubble (Designing Sound in SuperCollider, fig 35.8,
#   https://en.wikibooks.org/wiki/Designing_Sound_in_SuperCollider/Print_version).
# - Running water. Same SuperCollider book, fig 36.4: random sine blips at 170 per second (Dust.kr(170)), pitches
#   exponentially random in 800-2000 Hz, each rising.
# - Fire. Same book, figs 34.3-34.12 (after Farnell, Practical 11 "Fire"): crackles = white-noise bursts 20-30 ms long
#   with a linear decay, at random times; hiss = white noise high-passed at 1 kHz, its level wandering at about 1 Hz
#   (LFNoise2.kr(1), raised to the 4th power); lapping/roar = noise band-passed at 30 Hz, driven into clipping.
#   Mix: crackles 0.1, hiss 0.3, lapping 0.6.
# - Wind. Farnell, Practical 18 "Wind" (https://mitp-content-server.mit.edu/books/content/sectbyfn/books_pres_0/8375/designing_sound.zip/practical18.html):
#   one wind-speed signal drives everything: a 0.1 Hz oscillator plus gusts (noise low-passed at 0.5 Hz) and squalls
#   (noise low-passed at 3 Hz). Body: noise band-passed at 800 Hz, q 1. Doorway whistles: band-pass at 400 and 200 Hz,
#   q 40. Wires: band-pass q 60, centre swept 600-1000 Hz by the wind speed.
# Choices of mine (not from the sources): the event shapes below are the generic set those designs share, rates and
# ranges in the recipes are tuned by measurement only (awaiting an ear check), the gust signal is smoothed value noise.


def loop_crossfade(patch):
    """render.loop in samples: true = min(0.5 s, duration / 4) (my choice), a number = that many seconds, else 0."""
    v = (patch.get("render") or {}).get("loop", False)
    if v is False or not patch.get("duration"):
        return 0
    return int((min(0.5, patch["duration"] / 4) if v is True else v) * SR)


def crossfade_loop(events, n, xf):
    """Mix events into n + xf samples (anything later is cut), then fold the last xf samples over the first with an
    equal-power crossfade (sin/cos: constant power for uncorrelated noise). The wrap reads sample n - 1 then what was
    sample n, so the seam is as continuous as the texture itself; non-periodic textures loop without a click or a dip."""
    total = n + xf
    buf = [0.0] * total
    for s, x in events:
        # A long layer is a bed: it must cover 0 to duration + crossfade, or the seam dips, gaps or cuts it. One that
        # sits wholly between the crossfade and the end never touches the seam (a one-shot swell): fine.
        end = s + len(x)
        if len(x) > n // 2 and not (s == 0 and end >= total) and not (s >= xf and end <= n):
            print(f"WARN render.loop: a layer from {s / SR:.2f} s to {end / SR:.2f} s does not cover 0 to duration + "
                  f"crossfade ({total / SR:.2f} s): the loop dips, gaps or cuts it at the seam. For a bed, start it at 0 "
                  "and lengthen its env hold; keep a one-shot swell between the crossfade and the end", file=sys.stderr)
        for i, v in enumerate(x[: max(0, total - s)]):
            buf[s + i] += v
    head, tail = buf[:n], buf[n:]
    # Equal power keeps uncorrelated noise even, but content that lines up across the seam (a steady tone or hum in
    # phase) would swell by up to +3 dB: above a correlation of 0.5 the fade is linear (equal gain) instead. Content in
    # anti-phase cancels with either law; nothing a fade can fix (SKILL.md: whole periods for tones).
    hh, tt = sum(v * v for v in head[:xf]), sum(v * v for v in tail)
    corr = sum(a * b for a, b in zip(head, tail)) / math.sqrt(hh * tt) if hh and tt else 0.0
    for i in range(xf):
        if corr > 0.5:
            a = (i + 0.5) / xf
            head[i] = head[i] * a + tail[i] * (1 - a)
        else:
            a = 0.5 * math.pi * (i + 0.5) / xf
            head[i] = head[i] * math.sin(a) + tail[i] * math.cos(a)
    return head


def gust_errors(gust, where):
    import difflib
    if not isinstance(gust, dict):
        return [f"{where}: expected an object, got {type(gust).__name__}"]
    out = []
    for key in gust:
        if key not in SCHEMA["gust"]:
            hint = next(iter(difflib.get_close_matches(key, SCHEMA["gust"], 1)), None)
            out.append(f"{where}: unknown key {key!r}" + (f", did you mean {hint!r}?" if hint else
                                                        f" (allowed: {', '.join(sorted(SCHEMA['gust']))})"))
        elif not (is_num(gust[key]) and (gust[key] > 0 if key == "rate" else gust[key] >= 0)):
            out.append(f"{where}.{key}: must be a number {'> 0' if key == 'rate' else '>= 0'}, got {gust[key]!r}")
    return out


GRAIN_SHAPES = ("click", "noise", "ping", "chirp")
MAX_GRAIN_RATE = 2000  # events/s; my choice: 20000 noise bursts took 8 s per second of sound, 1e12 never finished
DELTA_RAD = 0.0138  # bubble radiation damping, air in water (see the notes above)


def pick(spec, rng):
    """A number, or [lo, hi]: log-uniform between them (even spread in pitch and in duration ratios)."""
    return spec if is_num(spec) else spec[0] * (spec[1] / spec[0]) ** rng.random()


def grains(g, n, pitch, rng):
    """n samples of Poisson-timed micro-events (rain drops, crackles, bubbles). Events follow the `rate` curve
    exactly, however fast it moves (thinning, see below).
    Shapes, each event at a random level down to -gain_db dB:
      click  one sample, random sign: the layer's filters give it its colour (sparks, ticks)
      noise  white-noise burst, linear decay over `length` (fire crackle, drop on a hard surface)
      ping   decaying sine at `freq`, T60 = `length` (drip, small resonant tick)
      chirp  van den Doel bubble: sine at `freq` rising as f (1 + rise * beta t), beta = pi f DELTA_RAD,
             e^(-beta t) decay to -60 dB, or a faster one reaching -60 dB at `length` if that is shorter (water)
    noise and click start at full level on purpose (a crackle's crack); ping and chirp start at 0; all end at or near 0.
    `freq` (Hz, x the layer pitch) and `length` (s) take a number or [lo, hi] (log-uniform per event)."""
    rate = sample_curve(g["rate"], n)
    shape, spread, xi = g.get("shape", "noise"), g.get("gain_db", 6), g.get("rise", 0.1)
    fspec, lspec = g.get("freq", [800, 2000]), g.get("length", 0.02)
    out = [0.0] * n
    rmax = max(rate, default=0)
    if rmax <= 0:
        return out
    curve = not is_num(g["rate"])
    t = 0.0
    while True:
        # Thinning (Lewis & Shedler 1979): candidates at the peak rate, each kept with probability rate(t) / peak, an
        # exact Poisson process for any rate curve. A constant rate keeps every candidate and skips the extra draw.
        t += -math.log(1.0 - rng.random()) / rmax
        s = int(t * SR)
        if s >= n:
            return out
        if curve and rng.random() * rmax >= rate[s]:
            continue
        amp = 10 ** (-rng.uniform(0, spread) / 20)
        if shape == "click":
            out[s] += amp if rng.random() < 0.5 else -amp
        elif shape == "noise":
            m = min(max(1, int(pick(lspec, rng) * SR)), n - s)
            k = amp / m
            for i in range(m):
                out[s + i] += (amp - k * i) * rng.uniform(-1, 1)
        elif shape == "ping":
            w = 2 * math.pi * min(pick(fspec, rng) * pitch, 0.45 * SR) / SR
            m = min(int(pick(lspec, rng) * SR), n - s)
            q = math.exp(-6.91 / max(m, 1))
            c1, c2 = 2 * q * math.cos(w), q * q
            y1, y2 = amp * q * math.sin(w), 0.0  # y[i] = amp q^i sin(w i): starts at 0, no click
            for i in range(1, m):
                out[s + i] += y1
                y1, y2 = c1 * y1 - c2 * y2, y1
        else:  # chirp
            # at -60 dB (beta t = 6.91) the pitch has risen to f0 (1 + 6.91 rise): keep that under 0.45 SR (no aliasing)
            f0 = min(pick(fspec, rng) * pitch, 0.45 * SR / (1 + 6.91 * xi))
            beta = math.pi * f0 * DELTA_RAD
            m = int(6.91 / beta * SR)
            kd = math.exp(-beta / SR)
            if "length" in g:  # shorter than the ring: decay faster, so it still ends at -60 dB (no cut, no click)
                lm = max(1, int(pick(lspec, rng) * SR))
                if lm < m:
                    m, kd = lm, math.exp(-6.91 / lm)
            m = min(m, n - s)
            ph, dec = 0.0, amp
            dw, ddw = 2 * math.pi * f0 / SR, 2 * math.pi * f0 * xi * beta / (SR * SR)
            for i in range(m):
                out[s + i] += dec * math.sin(ph)
                ph += dw + ddw * i
                dec *= kd


def gust_signal(gust, n, rng):
    """n samples of slow random movement in [-1, 1]: value noise, a new random target every 1 / rate s, joined by
    cosine curves (smooth, no corners). A stand-in for Farnell's low-passed-noise gusts (my choice of method).
    The layer uses it as cutoff x 2^(cutoff / 2 * v) and level 10^(gain_db * (v - 1) / 40): `cutoff` octaves of total
    swing around the written cutoff, and the level moving between -gain_db and 0 dB, both from the same gust.
    Limits (ponytail: fine for beds, upgrade to low-passed noise if they show): the knots sit on a regular grid, so the
    gust turns every 1 / rate s exactly (no long lulls or quick squalls like real wind, one rate only where Farnell
    sums three), and the grid starts at each layer's own start: layers sharing a gust but starting at different `at`
    times get the same shape shifted in time, not the same moment of wind."""
    step = SR / gust.get("rate", 0.3)
    rng = random.Random(gust["seed"]) if "seed" in gust else rng  # render() sets the seed per patch seed and rate
    pts = [rng.uniform(-1, 1) for _ in range(int(n / step) + 2)]
    out = []
    for i in range(n):
        k, x = divmod(i / step, 1.0)
        a, b = pts[int(k)], pts[int(k) + 1]
        out.append(a + (b - a) * (1 - math.cos(math.pi * x)) / 2)
    return out


def texture_errors(patch):
    """Problems with the v0.7 texture keys (render.loop, grains), as messages."""
    import difflib
    out = []
    for i, layer in enumerate(patch["layers"] if isinstance(patch.get("layers"), list) else []):
        if isinstance(layer, dict) and "gust" in layer:
            out += gust_errors(layer["gust"], f"layers[{i}].gust")
        if not isinstance(layer, dict) or "grains" not in layer:
            continue
        where, g = f"layers[{i}].grains", layer["grains"]
        if not isinstance(g, dict):
            out.append(f"{where}: expected an object, got {type(g).__name__}")
            continue
        for key in g:
            if key not in SCHEMA["grains"]:
                hint = next(iter(difflib.get_close_matches(key, SCHEMA["grains"], 1)), None)
                out.append(f"{where}: unknown key {key!r}" + (f", did you mean {hint!r}?" if hint else
                                                            f" (allowed: {', '.join(sorted(SCHEMA['grains']))})"))
        if "rate" not in g:
            out.append(f"{where}: needs \"rate\" (events per second, a number or [[t, value], ...])")
        elif msg := curve_error(g["rate"], "rate"):
            out.append(f"{where}.{msg}")
        elif min([g["rate"]] if is_num(g["rate"]) else [v for _, v in g["rate"]]) < 0:
            out.append(f"{where}.rate: events per second must be >= 0, got {g['rate']!r}")
        elif max([g["rate"]] if is_num(g["rate"]) else [v for _, v in g["rate"]]) > MAX_GRAIN_RATE:
            out.append(f"{where}.rate: at most {MAX_GRAIN_RATE} events per second (denser is plain noise, and slow to "
                       f"render: use a noise layer), got {g['rate']!r}")
        if g.get("shape", "noise") not in GRAIN_SHAPES:
            hint = next(iter(difflib.get_close_matches(str(g["shape"]), GRAIN_SHAPES, 1)), None)
            out.append(f"{where}.shape: unknown shape {g['shape']!r}" + (f", did you mean {hint!r}?" if hint else
                                                                        f" (use: {', '.join(GRAIN_SHAPES)})"))
        for k in ("freq", "length"):
            v = g.get(k, 1)
            if not ((is_num(v) and v > 0) or (isinstance(v, list) and len(v) == 2 and all(map(is_num, v)) and 0 < v[0] <= v[1])):
                out.append(f"{where}.{k}: must be a number > 0 or a range [lo, hi] with 0 < lo <= hi, got {v!r}")
        for k in ("gain_db", "rise"):
            if k in g and not (is_num(g[k]) and g[k] >= 0):
                out.append(f"{where}.{k}: must be a number >= 0, got {g[k]!r}")
        clash = [k for k in ("wave", "freq", "partials", "fm", "vibrato", "detune_cents", "duty", "file", "modes") if k in layer]
        if clash:
            out.append(f"layers[{i}]: a 'grains' layer makes its own sound, remove {', '.join(map(repr, clash))} "
                       "(grain pitch is grains.freq)")
    r = patch.get("render")
    loop = r.get("loop", False) if isinstance(r, dict) else False
    if loop is not False:
        dur = patch.get("duration")
        if not (loop is True or (is_num(loop) and loop > 0)):
            out.append(f"render.loop must be true (crossfade min(0.5 s, duration / 4)) or a crossfade in seconds > 0, got {loop!r}")
        elif not is_num(dur) or dur <= 0:
            out.append("render.loop needs a fixed patch \"duration\" (the loop length in seconds)")
        elif is_num(loop) and loop is not True and loop > dur / 2:
            out.append(f"render.loop crossfade {loop:g} s must be at most half the duration ({dur / 2:g} s)")
    return out


# --- v0.7 Package Y: mutate ---
MUTATE_GAIN_DB = 12  # gains move by up to amount * 12 dB: 0.15 -> +-1.8 dB


def mutate_patch(patch, amount, seed):
    """A copy of `patch` with its numbers nudged by up to +-`amount` (ChipTone's Mutate), the same for the same seed.

    How it differs from `vary` and `jitter`: those only move the pitch (+-semitones), the level (dB) and, for jitter,
    the hit times of the finished sound; the timbre never changes. Mutate rewrites the patch itself before it is
    rendered: frequencies and sweep targets, filter cutoffs and q, envelope times and curve, fm index, vibrato, drive,
    detune, duty, partial and mode gains and decays, mode size and damping, strike hardness and position, pluck, crush,
    ring and shape settings, layer gains and the `at` times. So variants differ in how they sound (brighter, longer, a
    different sweep), not just how high or loud. Use both: mutate for the character, vary for the final pitch/level.

    Scales: frequencies, times, cutoffs, q, rates and sizes are multiplied by a factor in [1 / (1 + amount), 1 + amount]
    (log scale, so 0.15 is -13%..+15%, never negative); gains move by +-amount * 12 dB; 0..1 values (duty, mix, hardness,
    position, brightness) by +-amount * 0.5 (duty by +-amount * 0.4), clamped. Times share a patch-wide factor (60%) with
    a per-value one (40%). Frequencies (notes, sweep points, ring carriers) share a patch-wide factor (70%) and add 30%
    that depends only on the value's pitch class: equal values and octaves of one another on different layers move
    together exactly (stacked layers stay in unison or octaves, `lead` stays on its note), and equal breakpoints inside
    a sweep stay equal (a held note is not turned into a glide). Other curves (cutoff, fm index, vibrato depth) also keep
    equal values equal. `at` times scale together, patch-wide, and not at all in a loop (patch.duration), so layers stay
    in sync and a loop's seam stays put (a loop layer's own breakpoint times do scale).

    Never changed: wave, layer count, which keys exist, partial and mode ratios, fm ratio, sample files, strike counts,
    `at` order, `duration`, `master`, `vary`, `expect`, `key`, `render`, per-layer `jitter`. Frequencies stay in 1 Hz..0.45 * SR
    (pluck: 30..8000, cutoffs 20 Hz..0.45 * SR); envelopes still end at zero because the renderer ends every layer at 0.
    A layer that would become invalid (e.g. every mode above Nyquist) keeps its original values. A patch with a `key`
    keeps every frequency as written (notes, sweeps, ring carriers, a modes layer's `size`): the rest still mutates, so a keyed pack stays in key.
    crush bits and shape type are not mutated (only crush rate and shape amount are); crush acts as a gate on decaying
    sources, see SKILL.md."""
    import copy
    rng = random.Random(f"mutate/{seed}")
    lg = math.log(1 + amount)
    tg = rng.uniform(-1, 1)  # one draw for every time in the patch

    def mul(shared=None, share=0.6):  # factor in [1/(1+amount), 1+amount]
        u = rng.uniform(-1, 1)
        return math.exp(lg * (u if shared is None else share * shared + (1 - share) * u))

    def tmul():
        return math.exp(lg * (0.6 * tg + 0.4 * rng.uniform(-1, 1)))

    def add(v, scale, lo, hi):
        return min(hi, max(lo, v + rng.uniform(-1, 1) * amount * scale))

    def curve(spec, lo=-math.inf, hi=math.inf, factor=None):
        """A number or [[t, value], ...]. Equal values get equal factors (a held note stays held, not a slide); `factor(v)`
        overrides how a value is scaled (frequencies, see fmul)."""
        if is_num(spec):
            return min(hi, max(lo, spec * (factor(spec) if factor else mul())))
        shared, memo = rng.uniform(-1, 1), {}
        ts = tuple(t for t, _ in spec)  # the same breakpoint times scale the same on every layer (stacked layers stay in step)
        if ts not in tmemo:
            tmemo[ts] = tmul()
        tf = tmemo[ts]
        if factor is None:
            factor = lambda v: memo.setdefault(v, mul(shared))  # noqa: E731
        return [[t * tf, min(hi, max(lo, v * factor(v)))] for t, v in spec]

    tmemo = {}
    fphase = rng.uniform(0, 2 * math.pi)
    fg = rng.uniform(-1, 1)  # one frequency draw for every note in the patch

    def fmul(v):
        """Frequency factor: 70% patch-wide, 30% a smooth function of the value's pitch class (so the same value, or an octave of it, on
        another layer or segment moves exactly with it: stacked layers stay unison/octave, held notes stay held).
        A keyed patch keeps its notes: no frequency moves."""
        if keyed or v <= 0:
            return 1.0
        return math.exp(lg * (0.7 * fg + 0.3 * math.sin(2 * math.pi * (math.log2(v) % 1) + fphase)))

    keyed = "key" in patch
    out = copy.deepcopy(patch)
    loop = bool(out.get("duration"))
    at_scale = math.exp(math.log(1 + amount / 2) * tg)
    for i, layer in enumerate(out["layers"]):
        orig = copy.deepcopy(layer)
        if "freq" in layer:
            hz = freq_hz(layer["freq"])
            lo, hi = (PLUCK_HZ if layer.get("wave") == "pluck" else (1.0, 0.45 * SR))
            layer["freq"] = curve(hz, lo, hi, fmul)
        layer["gain_db"] = layer.get("gain_db", 0) + rng.uniform(-1, 1) * amount * MUTATE_GAIN_DB
        env = layer.get("env")
        if env:
            for k in ("attack", "hold", "release"):
                if k in env:
                    env[k] = env[k] * tmul()
            if "curve" in env:
                env["curve"] = min(8.0, max(0.3, env["curve"] * mul()))
        for flt in layer.get("filters", []):
            flt["cutoff"] = curve(flt["cutoff"], 20.0, 0.45 * SR)
            if "q" in flt:
                flt["q"] = min(max(flt["q"], 30.0), max(min(flt["q"], 0.3), flt["q"] * mul()))  # stays in 0.3..30 (or where it was)
        for k in ("drive", "detune_cents"):
            if k in layer:
                layer[k] = layer[k] * mul()
        if "duty" in layer:
            layer["duty"] = add(layer["duty"], 0.4, 0.05, 0.95)
        if isinstance(layer.get("fm"), dict) and "index" in layer["fm"]:
            layer["fm"]["index"] = curve(layer["fm"]["index"])
        vib = layer.get("vibrato")
        if isinstance(vib, dict):
            if "rate" in vib:
                vib["rate"] = vib["rate"] * mul()
            if "depth" in vib:
                vib["depth"] = curve(vib["depth"])
        for p in layer.get("partials", []):
            p[1] = p[1] + rng.uniform(-1, 1) * amount * MUTATE_GAIN_DB
            if len(p) > 2:
                p[2] = p[2] * mul()
        if "modes" in layer:
            for k in ("size", "damping"):  # size moves the fundamental (freq / size): a keyed patch keeps it
                if k in layer and not (keyed and k == "size"):
                    layer[k] = layer[k] * mul()
            if isinstance(layer["modes"], list):
                for m in layer["modes"]:
                    m[1] = m[1] + rng.uniform(-1, 1) * amount * MUTATE_GAIN_DB
                    m[2] = m[2] * mul()
            st = layer.get("strike")
            if isinstance(st, dict):
                if "hardness" in st:
                    st["hardness"] = add(st["hardness"], 0.5, 0.0, 1.0)
                if "position" in st:
                    st["position"] = add(st["position"], 0.5, 0.05, 0.95)
        pl = layer.get("pluck")
        if isinstance(pl, dict):
            if "decay" in pl:
                pl["decay"] = min(5.0, max(0.02, pl["decay"] * mul()))
            if "brightness" in pl:
                pl["brightness"] = add(pl["brightness"], 0.5, 0.0, 1.0)
            if pl.get("position"):
                pl["position"] = add(pl["position"], 0.5, 0.01, 0.5)
        if isinstance(layer.get("crush"), dict) and "rate" in layer["crush"]:
            layer["crush"]["rate"] = min(SR, max(100.0, layer["crush"]["rate"] * mul()))
        if isinstance(layer.get("ring"), dict):
            layer["ring"]["freq"] = curve(freq_hz(layer["ring"]["freq"]), 1.0, 0.45 * SR, fmul)
            if "mix" in layer["ring"]:
                layer["ring"]["mix"] = add(layer["ring"]["mix"], 0.5, 0.0, 1.0)
        if isinstance(layer.get("doppler"), dict):  # a pass at another speed and distance; validate below keeps it under c
            for k in ("speed", "distance"):
                if k in layer["doppler"]:
                    layer["doppler"][k] = layer["doppler"][k] * mul()
        if isinstance(layer.get("shape"), dict) and "amount" in layer["shape"]:
            layer["shape"]["amount"] = layer["shape"]["amount"] * mul()
        at = layer.get("at")
        if at and not loop and at == sorted(at):
            layer["at"] = [t * at_scale for t in at]
        try:
            validate({"layers": [layer]})
        except ValueError:  # e.g. a mode bank pushed over Nyquist: keep this layer as written
            out["layers"][i] = orig
    return out


def render(patch, seed=0, variant=False, index=0, lead=False):
    """`index` picks the variant's file when a sample layer lists several (round-robin).
    lead=True: only the layers marked "lead", same timing, no master stage (the doctor's pitch source)."""
    rng = random.Random(seed)
    vary = patch.get("vary", {}) if variant else {}
    master = patch.get("master", {})
    gpitch = 2 ** (rng.uniform(-1, 1) * vary.get("pitch", 0) / 12)

    events = []
    for layer in patch["layers"]:
        if lead and not layer.get("lead"):
            continue
        if isinstance(layer.get("file"), list):
            layer = {**layer, "file": layer["file"][index % len(layer["file"])]}
        if "gust" in layer:  # one gust per rate (1 and 1.0 alike, via :g), like Farnell's single wind speed
            layer = {**layer, "gust": {**layer["gust"], "seed": f"{seed}/gust/{float(layer['gust'].get('rate', 0.3)):g}"}}
        j = layer.get("jitter", {})
        for t in layer.get("at", [0]):
            # Same draw for every layer firing at the same time, so stacked layers move together.
            jr = random.Random(f"{seed}/{t}")
            dt, dp, dg = jr.uniform(-1, 1), jr.uniform(-1, 1), jr.uniform(-1, 1)
            start = max(0.0, t + dt * j.get("time", 0))
            p = gpitch * 2 ** (dp * j.get("pitch", 0) / 12)
            events.append((int(start * SR), render_layer(layer, rng, p, dg * j.get("gain_db", 0))))

    fixed = patch.get("duration")
    rv = master.get("reverb")
    n = int(fixed * SR) if fixed else max(s + len(x) for s, x in events) + (int(rv["decay"] * SR) if rv else 0)
    xf = loop_crossfade(patch)
    if xf:
        buf = crossfade_loop(events, n, xf)
    else:
        buf = [0.0] * n
        for s, x in events:
            for i, v in enumerate(x if fixed else x[: max(0, n - s)]):
                buf[(s + i) % n] += v  # fixed duration = loop: tails wrap to the start

    if lead:
        return buf
    return finish(buf, master, bool(fixed), -rng.uniform(0, vary.get("gain_db", 0)))


def limit(x, ceiling, look=0.001, release=0.05):
    """Peak limiter: gain ramps down over `look` s before an over, recovers over `release` s."""
    if max((abs(v) for v in x), default=0) <= ceiling:
        return x
    n, w = len(x), max(1, int(look * SR))
    g = [min(1.0, ceiling / abs(v)) if v else 1.0 for v in x]
    for i in range(n - 2, -1, -1):  # backward: start reducing `w` samples early, no step = no click
        g[i] = min(g[i], g[i + 1] + 1.0 / w)
    rel = 1 - math.exp(-1 / (release * SR))
    for i in range(1, n):  # forward: smooth recovery
        g[i] = min(g[i], g[i - 1] + (1 - g[i - 1]) * rel)
    return [v * gi for v, gi in zip(x, g)]


def finish(buf, master, fixed=False, extra_db=0.0):
    """Master stage: high-pass, room, tail trim, loudness/peak normalize, end fade."""
    n = len(buf)
    rv = master.get("reverb")
    hp = [master.get("highpass", 20)] * (2 * n if fixed else n)
    buf = svf(buf + buf, "highpass", hp, 0.707)[n:] if fixed else svf(buf, "highpass", hp, 0.707)  # kills DC + rumble
    if rv:
        buf = reverb(buf, rv.get("mix", 0.15), rv["decay"], circular=fixed)

    peak = max(abs(v) for v in buf) or 1.0
    if not fixed:  # trim tail below -60 dB, before measuring loudness
        end = max((i for i, v in enumerate(buf) if abs(v) > peak * 1e-3), default=0)
        buf = buf[: end + 1]

    ceiling = 10 ** (master.get("peak_db", -1.0) / 20)
    gain = ceiling / peak
    if "lufs" in master:
        # Sharp transients (real hoofbeats: crest 20+ dB) can't reach the target under the ceiling,
        # so allow up to `limit_db` of peak limiting instead of leaving the sound quiet.
        gain = min(gain * 10 ** (master.get("limit_db", 6) / 20), 10 ** ((master["lufs"] - doctor.loudness(buf, SR)) / 20))
    gain *= 10 ** (extra_db / 20)
    buf = limit([v * gain for v in buf], ceiling)
    tp = doctor.true_peak(buf)
    if tp > ceiling:  # the limiter sees samples; reconstruction between them can still overshoot
        buf = [v * ceiling / tp for v in buf]

    if fixed:
        return buf  # seamless loop: end flows into start, a fade would make a gap
    fade = min(int(0.005 * SR), len(buf))
    for i in range(fade):
        buf[len(buf) - 1 - i] *= i / fade
    return buf


def write_wav(path, x, loop=False):
    """16-bit mono WAV. loop=True adds a smpl chunk looping the whole file, which Godot ("Detect From WAV"),
    Unreal and Unity read as loop points, so the engine loops it without extra setup."""
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(struct.pack("<h", int(round(max(-1.0, min(1.0, v)) * 32767))) for v in x))
    if loop:
        # manufacturer, product, sample period (ns), MIDI unity note, pitch fraction, SMPTE format/offset,
        # 1 loop, no sampler data; then the loop: id, type 0 (forward), start, end (inclusive), fraction, infinite
        body = struct.pack("<9I", 0, 0, round(1e9 / SR), 60, 0, 0, 0, 1, 0) + struct.pack("<6I", 0, 0, 0, len(x) - 1, 0, 0)
        with open(path, "r+b") as f:
            f.seek(0, 2)
            f.write(b"smpl" + struct.pack("<I", len(body)) + body)
            size = f.tell() - 8
            f.seek(4)
            f.write(struct.pack("<I", size))


_no_ffmpeg = []


def write_ogg(wav, loop=False):
    """Vorbis copy next to `wav` (same stem). Missing ffmpeg only warns: the WAV is the deliverable. Returns the path or None."""
    ogg = os.path.splitext(wav)[0] + ".ogg"
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-c:a", "libvorbis", "-q:a", "5", ogg],
                           capture_output=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        if not _no_ffmpeg:  # once per run
            print("WARN --ogg: ffmpeg not found (https://ffmpeg.org), wrote WAV only")
            _no_ffmpeg.append(1)
        return None
    if r.returncode:
        print(f"WARN --ogg: ffmpeg failed for {wav}: {r.stderr.strip()}")
        return None
    if loop:
        print(f"  note: {os.path.basename(ogg)} has no loop points; set the loop flag on the OGG import in your engine")
    return ogg


def write_godot(out, name, files):
    """<name>.tres: Godot 4 AudioStreamRandomizer over `files` (res:// paths from the nearest project.godot above `out`)."""
    root = godot_root(out)
    ext = [f'[ext_resource type="AudioStream" path="res://{os.path.relpath(os.path.realpath(f), root).replace(os.sep, "/")}" id="{i}"]'
           for i, f in enumerate(files, 1)]
    streams = [f'stream_{i}/stream = ExtResource("{i + 1}")\nstream_{i}/weight = 1.0' for i in range(len(files))]
    # variation is baked into the files, so no random pitch/volume; mode 0 = PLAYBACK_RANDOM_NO_REPEATS
    lines = [f'[gd_resource type="AudioStreamRandomizer" load_steps={len(files) + 1} format=3]', "", *ext, "",
             "[resource]", "playback_mode = 0", "random_pitch = 1.0", "random_volume_offset_db = 0.0",
             f"streams_count = {len(files)}", *streams]
    path = os.path.join(out, name + ".tres")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {path}")


def godot_root(out):
    d = os.path.realpath(out)  # on-disk letter case on Windows: Godot warns on mismatches
    while not os.path.exists(os.path.join(d, "project.godot")):
        if os.path.dirname(d) == d:
            sys.exit(f"--godot: no project.godot found above {os.path.realpath(out)}; write into a Godot project")
        d = os.path.dirname(d)
    return d


# --- v0.8 UCS naming ---
# Universal Category System (public domain, universalcategorysystem.com), v8.2.1, the final list. Its file name is
# CatID_FXName_CreatorID_SourceID(_UserData): "_" only between blocks, the CatID exactly as listed (case too),
# FXName preferably under 25 characters (UCS Filenaming Convention.pdf). Variants use UserData: ..._01.
UCS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ucs_catids.tsv")
UCS_FX_MAX = 25
_ucs = {}


def ucs_catids():
    """{CatID: (Category, SubCategory)} from ucs_catids.tsv, read once."""
    if not _ucs:
        with open(UCS_FILE, encoding="utf-8") as f:
            for line in f:
                if line.strip() and not line.startswith("#"):
                    cat, category, sub = line.rstrip("\n").split("\t")[:3]
                    _ucs[cat] = (category, sub)
    return _ucs


def ucs_block_error(text, what):
    """None if `text` can be one block of a UCS file name, else a message."""
    if not isinstance(text, str) or not text.strip():
        return f"{what} must be a non-empty string"
    if "_" in text:
        return f"{what} {text!r} must not contain '_': UCS uses it only between the blocks of the name"
    msg = name_error(text)
    return f"{what}: {msg}" if msg else None


def ucs_errors(patch):
    import difflib
    u = patch.get("ucs")
    if u is None:
        return []
    if not isinstance(u, dict):
        return [f'ucs must be an object like {{"cat": "UIClick", "fx": "Button Click"}}, got {u!r}']
    errs = [f"ucs: unknown key {k!r} (allowed: cat, fx)" for k in u if k not in SCHEMA["ucs"]]
    cats, cat = ucs_catids(), u.get("cat")
    if not isinstance(cat, str) or not cat:
        errs.append("ucs.cat must be a CatID from the UCS list, e.g. \"UIClick\" (see ucs_catids.tsv)")
    elif cat not in cats:
        same = next((c for c in cats if c.lower() == cat.lower()), None)
        hint = same or next(iter(difflib.get_close_matches(cat, cats, 1)), None)
        errs.append(f"ucs.cat: unknown CatID {cat!r}" + (f", did you mean {hint!r}?" if hint else " (see ucs_catids.tsv)")
                    + (" UCS asks for the exact case." if same else ""))
    if "fx" not in u:
        errs.append("ucs needs fx: a short title for the file name, e.g. \"Button Click\"")
    elif msg := ucs_block_error(u["fx"], "ucs.fx"):
        errs.append(msg)
    return errs


def ucs_warnings(patch):
    fx = (patch.get("ucs") or {}).get("fx")
    if isinstance(fx, str) and len(fx) > UCS_FX_MAX:
        return [f"ucs.fx {fx!r} is {len(fx)} characters; UCS prefers under {UCS_FX_MAX}"]
    return []


def ucs_arg(text):
    """--ucs CREATOR:SOURCE -> (creator, source)."""
    creator, _, source = text.partition(":")
    for block, what in ((creator, "CREATOR"), (source, "SOURCE")):
        if msg := ucs_block_error(block, what):
            raise argparse.ArgumentTypeError(f"{msg} (write --ucs CREATOR:SOURCE, e.g. --ucs GG:MyGame)")
    return creator, source


# --- v0.8 captions ---------------------------------------------------------------------------------------------------
# Text for non-speech sounds (XAG 104, gameaccessibilityguidelines.com): only sounds that matter, under ~40 characters,
# mixed case; the game shows them in brackets and lets players toggle each type apart from subtitles.
CAPTION_TYPES = ("gameplay", "ui", "ambient")
CAPTION_MAX = 40
CAPTION_COLS = ["key", "caption", "type", "duration_s", "loop"]


def caption_errors(patch):
    c = patch.get("caption")
    if c is None:
        return []
    if not isinstance(c, dict):
        return [f'caption must be an object like {{"text": "coin chimes", "type": "gameplay"}}, got {c!r}']
    errs = [f"caption: unknown key {k!r} (allowed: text, type)" for k in c if k not in SCHEMA["caption"]]
    text = c.get("text")
    if not isinstance(text, str) or not text.strip():
        errs.append('caption.text must be a short description of the sound, e.g. "coin chimes"')
    elif "[" in text or "]" in text:
        errs.append(f"caption.text {text!r}: leave out the brackets, the captions file adds them")
    if c.get("type", "gameplay") not in CAPTION_TYPES:
        errs.append(f"caption.type must be one of {', '.join(CAPTION_TYPES)}, got {c.get('type')!r}")
    return errs


def caption_warnings(patch):
    text = (patch.get("caption") or {}).get("text")
    if not isinstance(text, str):
        return []
    out = []
    if len(text) > CAPTION_MAX:
        out.append(f"caption.text {text!r} is {len(text)} characters; captions read best under {CAPTION_MAX}")
    if text.isupper():
        out.append(f"caption.text {text!r} is in capitals; mixed case reads more easily")
    return out


def write_captions(out, key, patch, seconds):
    """Add or replace this sound's row in <out>/captions.csv; other rows are kept."""
    import csv
    path = os.path.join(out, "captions.csv")
    rows = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8", newline="") as f:
            rows = {r["key"]: r for r in csv.DictReader(f)}
    c = patch["caption"]
    rows[key] = {"key": key, "caption": f"[{c['text'].strip()}]", "type": c.get("type", "gameplay"),
                 "duration_s": f"{seconds:.2f}", "loop": "true" if patch.get("duration") else "false"}
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, CAPTION_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows[k] for k in sorted(rows))


def load_patch(path):
    """Read and validate a patch; sample files become absolute path lists (relative to the patch)."""
    with open(path, encoding="utf-8") as f:
        patch = json.load(f)
    validate(patch)
    here = os.path.dirname(os.path.abspath(path))
    for layer in patch["layers"]:
        if "freq" in layer:
            layer["freq"] = freq_hz(layer["freq"])
        if "file" in layer:
            files = layer["file"] if isinstance(layer["file"], list) else [layer["file"]]
            layer["file"] = [os.path.join(here, f) for f in files]
    return patch


TARGETS = {"mobile": 0, "console": -6}  # dB vs the patch's loudness ladder; Sony ASWG-R001: -18 LUFS mobile, -24 console


def retarget(patch, target):
    """Shift master.lufs (or master.peak_db when the patch is peak-normalized) and expect.lufs by the platform offset."""
    off = TARGETS[target]
    m = patch.get("master", {})
    key, default = ("lufs", 0) if "lufs" in m else ("peak_db", -1.0)
    patch["master"] = {**m, key: m.get(key, default) + off}
    if "lufs" in patch.get("expect", {}):
        patch["expect"] = {**patch["expect"], "lufs": [v + off for v in patch["expect"]["lufs"]]}


def expand(patterns):
    """Paths and globs (incl. **) -> {file: mirror base or None}; Windows shells do not expand globs.
    A glob's base is its non-wildcard folder (p/**/coin*.json -> p), so --mirror-dirs does not depend on what matched."""
    out, seen = {}, set()
    for pat in patterns:
        is_glob = glob.has_magic(pat) and not os.path.exists(pat)  # boss[1].json is a file name
        hits = sorted(glob.glob(pat, recursive=True)) if is_glob else [pat]
        base = pat
        while is_glob and glob.has_magic(base):
            base = os.path.dirname(base)
        base = os.path.abspath(base) if is_glob else None
        if any(map(os.path.isdir, hits)) and not any(map(os.path.isfile, hits)):
            sys.exit(f"{pat!r} is a folder, pass a glob like {pat.rstrip('/' + os.sep)}/**/*.json")
        if not hits:
            sys.exit(f"no patch matches {pat!r}")
        for h in hits:
            if os.path.isdir(h):
                continue
            key = os.path.normcase(os.path.abspath(h))  # overlapping globs must not render a patch twice
            if key not in seen:
                seen.add(key)
                out[h] = base
    return out


def only_match(path, only):
    """The --only entry this patch answers to (file stem, else its "name"), or None. Reads only the name, so an
    unrelated broken patch is not a problem."""
    stem = os.path.splitext(os.path.basename(path))[0]
    if stem in only:
        return stem
    try:
        with open(path, encoding="utf-8") as f:
            name = json.load(f).get("name")
    except (OSError, ValueError, AttributeError):
        return None
    return name if name in only else None


def run_patch(path, args, out):
    """Load, render and report one patch. Returns {name, variants, lufs, pitch, counts, failed} or None if it did not load."""
    if args.only:
        hit = only_match(path, args.only)
        if not hit:
            return {"skip": True}
        args.only_hit.add(hit)
    try:
        patch = load_patch(path)
        if args.target:
            retarget(patch, args.target)
    except (ValueError, OSError) as e:
        print(f"{path}: {e}", file=sys.stderr)
        return None
    name = patch.get("name") or os.path.splitext(os.path.basename(path))[0]
    nvar = args.variants if args.variants is not None else patch.get("render", {}).get("variants", 0)
    mut = args.mutate if args.mutate is not None else patch.get("render", {}).get("mutate", 0)
    if mut and not nvar:  # mutate makes variants; the patch as written is the one-shot, so it is never mutated
        if args.mutate is not None:
            print(f"WARN {name}: --mutate ignored, a one-shot patch is rendered as written (add --variants N)")
        mut = 0
    if args.mutate_save and not mut:
        print(f"{path}: --mutate-save needs --mutate AMOUNT and variants (--variants N, or render.variants in the patch)", file=sys.stderr)
        return None
    key_warn = key_warnings(patch) + modal_warnings(patch) + ucs_warnings(patch) + caption_warnings(patch)
    for w in key_warn:
        print("WARN " + w)
    godot = args.godot
    if godot and not nvar:
        if not args.batch:
            sys.exit("--godot needs --variants N (or render.variants in the patch)")
        key_warn.append(f"{name}: --godot skipped, a one-shot patch has no variant set (use render.variants or --variants)")
        print("WARN " + key_warn[-1])
        godot = False
    if godot:
        godot_root(out)  # fail before rendering
    os.makedirs(out, exist_ok=True)

    base = name
    if args.ucs:
        if "ucs" not in patch:
            print(f'{path}: --ucs needs a "ucs" block in the patch, e.g. "ucs": {{"cat": "UIClick", "fx": "Button Click"}} '
                  "(CatIDs: ucs_catids.tsv)", file=sys.stderr)
            return None
        base = "_".join([patch["ucs"]["cat"], patch["ucs"]["fx"], *args.ucs])
    jobs = [(f"{base}_{i + 1:02d}", args.seed + i, True, i) for i in range(nvar)] or [(base, args.seed, False, 0)]
    for stem, *_ in jobs:  # two patches writing the same file would silently overwrite each other
        key = os.path.normcase(os.path.abspath(os.path.join(out, stem + ".wav")))
        if key in args.written_by:
            print(f"{path}: would overwrite {key}, already written by {args.written_by[key]} (rename one patch or use --mirror-dirs)",
                  file=sys.stderr)
            return None
    if args.mutate_save:  # the saved <stem>.json must never replace a patch we were given or another file of this run
        for stem, *_ in jobs:
            jkey = os.path.normcase(os.path.abspath(os.path.join(out, stem + ".json")))
            if jkey in args.inputs or jkey in args.written_by:
                print(f"{path}: --mutate-save would overwrite {jkey}, "
                      f"{'a patch you passed in' if jkey in args.inputs else 'already written by ' + args.written_by[jkey]} "
                      "(use another -o folder)", file=sys.stderr)
                return None
        saved = {}  # what would be written; an existing different file is somebody's edit, never replaced
        for stem, seed, _, index in jobs:
            saved[stem] = mutated_text(mutate_patch(patch, mut, seed), patch, stem, out, mut, seed, index)
            target = os.path.join(out, stem + ".json")
            if os.path.exists(target):
                with open(target, encoding="utf-8", newline="") as f:
                    if f.read() != saved[stem]:
                        print(f"{path}: --mutate-save would replace {target}, which differs from what would be written "
                              "(move or delete it, or use another -o folder)", file=sys.stderr)
                        return None
        for stem, *_ in jobs:
            args.written_by[os.path.normcase(os.path.abspath(os.path.join(out, stem + ".json")))] = path
    for stem, *_ in jobs:
        args.written_by[os.path.normcase(os.path.abspath(os.path.join(out, stem + ".wav")))] = path
    ref = None
    if (patch.get("expect") or {}).get("ref"):
        try:  # the ref is read locally, relative to the patch file
            rpath = os.path.normcase(os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(path)), patch["expect"]["ref"])))
            cache = args.__dict__.setdefault("ref_cache", {})  # one decode + analysis per batch for a shared ref
            ref = cache.get(rpath) or cache.setdefault(rpath, doctor.ref_load(rpath))
        except SystemExit as e:
            print(f"{path}: expect.ref: {e}", file=sys.stderr)
            return None
    res = {"name": name, "variants": len(jobs) if nvar else 1, "lufs": [], "pitch": None, "dist": [],
           "counts": {"OK": 0, "WARN": 0, "FAIL": 0}, "failed": False}
    res["counts"]["WARN"] += len(key_warn)
    written, longest = [], 0
    for stem, seed, variant, index in jobs:
        vp = mutate_patch(patch, mut, seed) if mut else patch  # only the numbers change: duration, expect, leads and modes do not
        if mut:  # a mutated note can drift off the scale: say so per variant (only what the original did not already say)
            for w in key_warnings(vp):
                if w not in key_warn:
                    print(f"WARN {stem}: {w}")
                    res["counts"]["WARN"] += 1
        x = render(vp, seed, variant, index)
        wav = os.path.join(out, stem + ".wav")
        if args.mutate_save:
            with open(os.path.join(out, stem + ".json"), "w", encoding="utf-8", newline="\n") as f:
                f.write(saved[stem])
        loop = bool(patch.get("duration"))
        write_wav(wav, x, loop)
        longest = max(longest, len(x) / SR)
        written.append((args.ogg and write_ogg(wav, loop)) or wav)
        expect = dict(patch.get("expect") or {})
        if ref:
            expect["ref"] = ref
        if variant and "lufs" in expect:  # variants are deliberately up to vary.gain_db quieter
            lo, hi = expect["lufs"]
            expect["lufs"] = [lo - patch.get("vary", {}).get("gain_db", 0), hi]
        lead = render(vp, seed, variant, index, lead=True) if any(ly.get("lead") for ly in patch["layers"]) else None
        metrics, issues = doctor.analyze(x, SR, expect, loop, pitch_x=lead)
        print(doctor.report(wav, metrics, issues))
        if args.png:
            doctor.write_png(x, SR, os.path.join(out, stem + ".png"), ref=(metrics["ref_power"], ref) if "ref_power" in metrics else None)
        for level, _ in issues:
            res["counts"][level] = res["counts"].get(level, 0) + 1
        res["failed"] |= any(level == "FAIL" for level, _ in issues)
        res["lufs"].append(metrics.get("lufs"))
        if "ref_distance" in metrics:
            res["dist"].append(metrics["ref_distance"])
        if res["pitch"] is None and metrics.get("pitch") and not any("modes" in ly for ly in patch["layers"]):  # tracker misreads inharmonic modes
            res["pitch"] = metrics["pitch"] + (f" {metrics['pitch_st']:+.1f} st" if "pitch_st" in metrics else "")
    if godot:
        if args.ogg and any(w.endswith(".wav") for w in written):
            print("WARN --godot --ogg: some variants fell back to WAV, so the .tres mixes formats")
        write_godot(out, base, written)
    if args.captions:
        if "caption" in patch:
            write_captions(out, base, patch, longest)
        else:
            print(f"  note: {name} has no caption, so captions.csv has no row for it")
    return res


def mutated_text(mutated, original, stem, out, amount, seed, index=0):
    """The text of <stem>.json (written next to <stem>.wav): the mutated patch, so a variant you like can be kept and edited. It renders the same
    timbre, but one-shot and without `vary` (the variant's random pitch/level shift is not part of the patch), so its
    pitch and level can differ from the WAV by up to vary.pitch / vary.gain_db. Sample paths are written relative to `out`;
    a round-robin list keeps only this variant's file (`index`). Noise, pluck excitation and jitter come from the seed, so
    render the saved patch with `--seed <seed>` (in its description) to get the same sound."""
    import copy
    p = copy.deepcopy(mutated)
    p["name"] = stem
    p["description"] = f"{original.get('description', original.get('name', ''))} (mutate {amount:g}, seed {seed}: render with --seed {seed})".strip()
    p.pop("vary", None)
    p["render"] = {k: v for k, v in (p.get("render") or {}).items() if k not in ("variants", "mutate")}
    if not p["render"]:
        del p["render"]
    for layer in p["layers"]:
        if "file" in layer:
            files = layer["file"] if isinstance(layer["file"], list) else [layer["file"]]
            files = [files[index % len(files)]]
            try:
                files = [os.path.relpath(f, out).replace(os.sep, "/") for f in files]
            except ValueError:  # another drive: keep the absolute path
                pass
            layer["file"] = files[0] if len(files) == 1 else files
    return json.dumps(p, indent=2) + "\n"


def summary(results):
    """One line per sound plus a total."""
    lines, tot = ["", "summary"], {"OK": 0, "WARN": 0, "FAIL": 0}
    w = max(len(r["name"]) for r in results)
    for r in results:
        lv = [v for v in r["lufs"] if v is not None]
        c = r["counts"]
        mean = f"{sum(lv) / len(lv):.1f}" if lv else "-"
        for k in tot:
            tot[k] += c.get(k, 0)
        dist = f"  ref {sum(r['dist']) / len(r['dist']):.1f}" if r.get("dist") else ""
        lines.append(f"  {r['name']:<{w}}  x{r['variants']:<3} {mean:>6} LUFS  "
                     f"{r['pitch'] or 'pitch -':<18} {c['OK']} OK {c['WARN']} WARN {c['FAIL']} FAIL{dist}")
    lines.append(f"total: {len(results)} sound{'s' * (len(results) != 1)}, {tot['OK']} OK {tot['WARN']} WARN {tot['FAIL']} FAIL")
    return "\n".join(lines)


def main():
    sys.stdout.reconfigure(errors="replace")  # paths may hold characters a Windows console cannot print
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("patch", nargs="+", help="patch files or globs (** works): sfx/patches/**/*.json")
    ap.add_argument("-o", "--out", default=".")
    ap.add_argument("--variants", type=lambda s: int(s) if int(s) >= 0 else ap.error("--variants must be 0 or more"), help="render N randomized variants (play at random, never the same twice in a row); overrides the patch's render.variants")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--mutate", type=lambda s: float(s) if 0 <= float(s) <= 1 else ap.error("--mutate must be from 0 to 1"),
                    metavar="AMOUNT", help="per variant, nudge the patch's numbers by up to +-AMOUNT (0.1-0.2 = a family of related sounds); overrides render.mutate")
    ap.add_argument("--mutate-save", action="store_true", help="with --mutate: also write each mutated patch as <name>_NN.json next to its WAV")
    ap.add_argument("--png", action="store_true", help="also write a spectrogram PNG per file")
    ap.add_argument("--ogg", action="store_true", help="also write <name>.ogg (Vorbis, needs ffmpeg)")
    ap.add_argument("--godot", action="store_true", help="with --variants: also write <name>.tres (AudioStreamRandomizer)")
    ap.add_argument("--target", choices=TARGETS, help="platform loudness: mobile = patch as written, console = 6 dB quieter")
    ap.add_argument("--mirror-dirs", action="store_true", help="keep each patch's sub-folder (relative to the inputs' common folder) under -o")
    ap.add_argument("--ucs", type=ucs_arg, metavar="CREATOR:SOURCE",
                    help="name files the UCS way, CatID_FXName_CREATOR_SOURCE(_NN), from each patch's ucs block")
    ap.add_argument("--captions", action="store_true",
                    help="also add each patch's caption to captions.csv in the output folder (key = file base name)")
    ap.add_argument("--only", type=lambda s: [n.strip() for n in s.split(",") if n.strip()], help="render only these patch names (comma list)")
    args = ap.parse_args()

    bases = expand(args.patch)
    paths = list(bases)
    if args.mirror_dirs:  # plain file paths share their common folder; globs use their own fixed prefix
        lits = [os.path.dirname(os.path.abspath(p)) for p, b in bases.items() if b is None]
        try:
            lit_base = os.path.commonpath(lits) if lits else None
        except ValueError:
            sys.exit("--mirror-dirs: the patches are on different drives, so there is no common folder to mirror")
    outs = {}
    for path, base in bases.items():
        outs[path] = args.out
        if args.mirror_dirs:
            outs[path] = os.path.normpath(os.path.join(args.out, os.path.relpath(os.path.dirname(os.path.abspath(path)), base or lit_base)))
    args.batch = len(paths) > 1
    args.written_by = {}
    args.inputs = {os.path.normcase(os.path.abspath(p)) for p in paths}
    args.only_hit = set()
    if args.godot and args.batch:  # every output folder must sit in a Godot project, checked before anything renders
        problems = []
        for out in dict.fromkeys(outs.values()):
            try:
                godot_root(out)
            except SystemExit as ex:
                problems.append(str(ex))
        if problems:
            sys.exit("\n".join(problems))
    results, bad = [], False
    for path in paths:
        out = outs[path]
        try:
            r = run_patch(path, args, out)
        except Exception as ex:  # a render-time error (missing sample, ...) must not end the batch
            print(f"{path}: {ex}", file=sys.stderr)
            r = None
        if r is None:
            bad = True
        elif not r.get("skip"):
            results.append(r)
            bad |= r["failed"]
    for miss in sorted(set(args.only or ()) - args.only_hit):
        print(f"--only: no patch named {miss!r}", file=sys.stderr)
        bad = True
    if len(results) + bad > 1 and results:
        print(summary(results))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
