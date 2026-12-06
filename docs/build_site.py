"""Rebuild the demo page's data from the real scripts:  python docs/build_site.py

Measures examples/*.wav with doctor.analyze, renders the doctor-loop walkthrough and the
mutate variants with sfx.py, cuts a seam clip (last 1 s + first 1 s) per loop, and writes
spectrogram PNGs plus docs/demo/data.json. Run it after recipes or examples change."""
import glob
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "game-sfx", "scripts")
sys.path.insert(0, SCRIPTS)
import doctor  # noqa: E402
import sfx  # noqa: E402

RECIPES = os.path.join(ROOT, "skills", "game-sfx", "recipes")
EXAMPLES = os.path.join(ROOT, "examples")
DEMO = os.path.join(ROOT, "docs", "demo")

# Page order and style label; the recipes themselves don't record a style.
STYLE = {
    "coin_cartoon": "cartoon", "jump_cartoon": "cartoon", "hit_cartoon": "cartoon", "horse_gallop_cartoon": "cartoon",
    "coin_retro": "retro", "jump_retro": "retro", "laser_retro": "retro", "powerup_retro": "retro",
    "explosion_retro": "retro", "coin_8bit": "retro", "ui_error": "retro",
    "hoof_dirt_foley": "grounded", "chest_knock_wood": "grounded", "metal_drop": "grounded", "glass_clink": "grounded",
    "rain_loop": "texture", "wind_loop": "texture", "fire_loop": "texture", "stream_loop": "texture",
    "robot_blip": "sci-fi", "zap_fold": "sci-fi",
    "pluck_harp": "any", "ui_click": "any", "ui_confirm": "any", "whoosh_swing": "any", "flyby_drone": "grounded",
    "hit": "placeholder", "horse_gallop": "placeholder",
}

# The doctor loop for one coin. Steps 1-3 are patches in docs/demo/walkthrough, step 4 is the recipe.
WALK = [
    ("coin_iter1", "First try: one square wave held at B5. The doctor flags it flat, and the pitch doesn't rise like a pickup should.",
     '+ "wave": "square", "freq": 988\n+ "env": {"attack": 0, "hold": 0.5, "release": 0}'),
    ("coin_iter2", "Give it a shape: a 1 ms attack and a 450 ms decay. Crest is fixed, but a lone sine is dull and still doesn't rise.",
     '- "wave": "square"\n+ "wave": "sine"\n- "env": {"attack": 0, "hold": 0.5, "release": 0}\n+ "env": {"attack": 0.001, "hold": 0.09, "release": 0.45, "curve": 3}'),
    ("coin_iter3", "Jump a fifth after 90 ms and add FM for a bell tone. Every check passes now.",
     '- "freq": 988\n+ "freq": [[0, 988], [0.09, 988], [0.09, 1480]]\n+ "fm": {"ratio": 3, "index": [[0, 2.5], [0.4, 0.3]]}'),
    ("coin_cartoon", "The doctor passed step 3, but by ear it was thin and dry. Add an octave shimmer, a noise sparkle on the second note and a small room.",
     '+ layer: sine an octave up, partials [1, 2.01], -12 dB\n+ layer: noise sparkle at 0.09 s, 7-12 kHz, -22 dB\n+ "master": {"highpass": 200, "reverb": {"mix": 0.18, "decay": 0.6}}'),
]
VARIANT_OF, N_VARIANTS, MUTATE, SEED = "coin_cartoon", 8, 0.15, 7
NAIVE_DESC = "A raw sine beep at full scale, the kind of sound an agent writes when it can't hear."
SEAM_S = 1.0


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def peaks(x, n=120):
    step = max(1, len(x) // n)
    pk = [max((abs(v) for v in x[i * step:(i + 1) * step]), default=0.0) for i in range(n)]
    top = max(pk) or 1.0
    return [round(v / top, 3) for v in pk]


def measure(wav, png, expect=None):
    """Doctor metrics, findings, waveform peaks and a spectrogram PNG for one file."""
    x, sr, _ = doctor.read_wav(wav)
    loop = bool(doctor.wav_loop(wav))
    m, issues = doctor.analyze(x, sr, expect=dict(expect or {}), loop=loop)
    doctor.write_png(x, sr, png)
    pitch = f"{m['pitch']} {round(m['pitch_st'], 1) or 0.0:+.1f} st" if m.get("pitch") not in (None, "polyphonic") else (m.get("pitch") or "untracked")
    return {"src": rel(wav), "png": rel(png), "dur": round(m["duration"], 3), "lufs": round(m["lufs"], 1),
            "peak": round(m["peak_db"], 1), "crest": round(m["crest_db"], 1), "centroid": round(m["centroid"]),
            "pitch": pitch, "loop": loop, "issues": [list(i) for i in issues], "peaks": peaks(x)}


def seam_clip(wav, out):
    """The last SEAM_S seconds followed by the first SEAM_S: the wrap point sits in the middle."""
    x, sr, _ = doctor.read_wav(wav)
    k = int(SEAM_S * sr)
    clip = list(x[-k:]) + list(x[:k])
    sfx.write_wav(out, clip)
    return {"src": rel(out), "dur": round(len(clip) / sr, 3), "peaks": peaks(clip)}


def run_sfx(patches, out, *extra):
    """sfx.py exits 1 when the doctor FAILs a render; the walkthrough expects that, so only files are checked."""
    subprocess.run([sys.executable, os.path.join(SCRIPTS, "sfx.py"), *patches, "-o", out, *extra],
                   capture_output=True, text=True)


def fresh(*parts):
    path = os.path.join(DEMO, *parts)
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path)
    return path


def main():
    names = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(RECIPES, "*.json"))}
    if names != set(STYLE):
        sys.exit(f"STYLE table and recipes differ: {sorted(names ^ set(STYLE))}")
    png_dir, var_dir, seam_dir = fresh("png"), fresh("variants"), fresh("seams")
    walk_dir = os.path.join(DEMO, "walkthrough")
    for old in glob.glob(os.path.join(walk_dir, "*.wav")) + glob.glob(os.path.join(walk_dir, "*.png")):
        os.remove(old)
    sounds = {}
    for name in STYLE:
        patch_path = os.path.join(RECIPES, name + ".json")
        patch = json.load(open(patch_path, encoding="utf-8"))
        wav = os.path.join(EXAMPLES, name + ".wav")
        if not os.path.exists(wav):
            sys.exit(f"missing {rel(wav)}: render the recipe into examples/ first")
        s = measure(wav, os.path.join(png_dir, name + ".png"), patch.get("expect"))
        s.update(style=STYLE[name], desc=patch.get("description", ""), patch=rel(patch_path))
        if s["loop"]:
            s["seam"] = seam_clip(wav, os.path.join(seam_dir, name + ".wav"))
        sounds[name] = s
    coin_expect = json.load(open(os.path.join(RECIPES, "coin_cartoon.json"), encoding="utf-8")).get("expect")
    sounds["naive_beep"] = measure(os.path.join(EXAMPLES, "naive_beep.wav"), os.path.join(png_dir, "naive_beep.png"), coin_expect)
    sounds["naive_beep"]["desc"] = NAIVE_DESC

    iters = [os.path.join(walk_dir, i + ".json") for i, _, _ in WALK[:-1]]
    run_sfx(iters, walk_dir)
    for path in iters:
        stem = os.path.splitext(os.path.basename(path))[0]
        wav = os.path.join(walk_dir, stem + ".wav")
        if not os.path.exists(wav):
            sys.exit(f"sfx.py did not render {rel(wav)}")
        sounds[stem] = measure(wav, os.path.join(walk_dir, stem + ".png"), json.load(open(path, encoding="utf-8")).get("expect"))

    run_sfx([os.path.join(RECIPES, VARIANT_OF + ".json")], var_dir,
            "--variants", str(N_VARIANTS), "--mutate", str(MUTATE), "--seed", str(SEED))
    variants = [f"{VARIANT_OF}_{i:02d}" for i in range(1, N_VARIANTS + 1)]
    for v in variants:
        wav = os.path.join(var_dir, v + ".wav")
        if not os.path.exists(wav):
            sys.exit(f"sfx.py did not render {rel(wav)}")
        # no pitch check: without the lead layers rendered alone the chord reads as a wrong pitch (sfx.py has them)
        sounds[v] = measure(wav, os.path.join(var_dir, v + ".png"), {k: w for k, w in coin_expect.items() if k != "pitch"})

    version = json.load(open(os.path.join(ROOT, ".claude-plugin", "plugin.json"), encoding="utf-8"))["version"]
    data = {"version": version, "recipes": list(STYLE),
            "walkthrough": [{"id": i, "note": note, "diff": diff} for i, note, diff in WALK],
            "variants": variants, "sounds": sounds}
    with open(os.path.join(DEMO, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"wrote {rel(os.path.join(DEMO, 'data.json'))}: {len(STYLE)} recipes, {len(sounds)} sounds")


if __name__ == "__main__":
    main()
