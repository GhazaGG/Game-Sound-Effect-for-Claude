# Site redesign (lab notebook) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace `index.html` with a lab-notebook page that shows the doctor loop, every recipe with its spectrogram and patch, seamless loops, mutate variants, and star CTAs.

**Architecture:** `docs/build_site.py` (stdlib Python) measures `examples/*.wav` with `doctor.analyze`, renders the walkthrough and variants with `sfx.py`, cuts loop seam clips, writes PNGs and `docs/demo/data.json`. `index.html` stays a single hand-written file that fetches `data.json` once and builds the demo sections with plain JS.

**Tech Stack:** Python 3.8+ stdlib, the repo's `sfx.py` / `doctor.py`, plain HTML/CSS/JS, `<audio>` elements, GitHub REST API for the star count.

## Global Constraints

- Spec: `docs/superpowers/specs/2026-12-06-site-redesign-design.md`.
- Colours: paper `#f6f4ee`, ink `#1a1a1a`, accent `#b0402a` (FAIL marks and "new" tags only). Serif headings (Georgia stack), system sans body, monospace for numbers, file names and labels. Sharp corners, 1px rules, no shadows, glows, gradients or emoji.
- Works at 360px wide; visible focus rings; respects `prefers-reduced-motion`.
- Loading the page downloads no WAV; audio is fetched on first play.
- One sound plays at a time.
- No user project data in the repo (memory rule): only generic demo assets.
- Tests are plain assert scripts run as `python tests/<file>.py`, like `tests/test_recipes.py`.
- One commit per task step that says "Commit", message ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

---

### Task 1: Walkthrough patches, build script, data check

**Files:**
- Create: `docs/demo/walkthrough/coin_iter1.json`, `coin_iter2.json`, `coin_iter3.json`
- Create: `docs/build_site.py`
- Create: `tests/test_site.py`
- Generated (committed separately): `docs/demo/data.json`, `docs/demo/png/*.png`, `docs/demo/walkthrough/*.wav|png`, `docs/demo/variants/*`, `docs/demo/seams/*`

**Interfaces:**
- Produces `docs/demo/data.json`:
  ```
  {"version": "0.7.0",
   "recipes": [name, ...],                       // page order
   "walkthrough": [{"id", "note", "diff"}, ...], // 4 steps, last id "coin_cartoon"
   "variants": ["coin_cartoon_01", ...],         // 8
   "sounds": {id: {"src", "png", "dur", "lufs", "peak", "crest", "centroid",
                   "pitch", "loop", "issues": [[level, msg], ...], "peaks": [120 floats 0..1],
                   // recipes only:
                   "style", "desc", "patch",
                   // loop recipes only:
                   "seam": {"src", "dur", "peaks"}}}}
  ```
  All paths are repo-relative with forward slashes.

- [ ] **Step 1: Write the data check (fails: no data.json yet)**

`tests/test_site.py`:
```python
"""The demo page's data covers every recipe and points at files that exist.  python tests/test_site.py"""
import glob
import json
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
data = json.load(open(os.path.join(ROOT, "docs", "demo", "data.json"), encoding="utf-8"))
recipes = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(ROOT, "skills", "game-sfx", "recipes", "*.json"))}
assert set(data["recipes"]) == recipes, f"page vs recipes differ: {set(data['recipes']) ^ recipes}"
ids = data["recipes"] + [w["id"] for w in data["walkthrough"]] + data["variants"] + ["naive_beep"]
for i in ids:
    assert i in data["sounds"], f"{i} has no sound entry"
assert len(data["walkthrough"]) == 4 and data["walkthrough"][-1]["id"] == "coin_cartoon"
assert len(data["variants"]) == 8
for i, s in data["sounds"].items():
    for f in [s["src"], s["png"], s.get("patch"), (s.get("seam") or {}).get("src")]:
        assert f is None or os.path.exists(os.path.join(ROOT, f)), f"{i}: missing {f}"
    assert len(s["peaks"]) == 120, i
    assert s["loop"] == bool(s.get("seam")), f"{i}: loop without seam clip or the reverse"
print(f"site data ok: {len(data['recipes'])} recipes, {len(data['sounds'])} sounds")
```

- [ ] **Step 2: Run it, expect FileNotFoundError on data.json**

Run: `python tests/test_site.py`

- [ ] **Step 3: Write the three walkthrough patches**

`docs/demo/walkthrough/coin_iter1.json`:
```json
{"name": "coin_iter1", "description": "First try: one square wave held at B5.",
 "layers": [{"wave": "square", "freq": 988, "env": {"attack": 0.0, "hold": 0.5, "release": 0.0}}],
 "master": {"lufs": -16, "peak_db": -1},
 "expect": {"pitch": "rising", "duration": [0.4, 1.2], "centroid": [1200, 6000]}}
```
`coin_iter2.json`:
```json
{"name": "coin_iter2", "description": "A sine with a fast attack and a decaying release.",
 "layers": [{"wave": "sine", "freq": 988, "env": {"attack": 0.001, "hold": 0.09, "release": 0.45, "curve": 3}}],
 "master": {"lufs": -16, "peak_db": -1},
 "expect": {"pitch": "rising", "duration": [0.4, 1.2], "centroid": [1200, 6000]}}
```
`coin_iter3.json`:
```json
{"name": "coin_iter3", "description": "Two notes up a fifth, FM for a bell tone.",
 "layers": [{"wave": "sine", "lead": true, "freq": [[0, 988], [0.09, 988], [0.09, 1480]],
             "fm": {"ratio": 3, "index": [[0, 2.5], [0.4, 0.3]]},
             "env": {"attack": 0.001, "hold": 0.09, "release": 0.45, "curve": 3}}],
 "master": {"lufs": -16, "peak_db": -1},
 "expect": {"pitch": "rising", "duration": [0.4, 1.2], "centroid": [1200, 6000]}}
```
(Verified by a trial render: iter1 WARN flat + FAIL pitch, iter2 FAIL pitch + FAIL centroid, iter3 OK.)

- [ ] **Step 4: Write `docs/build_site.py`**

```python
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
    "pluck_harp": "any", "ui_click": "any", "ui_confirm": "any",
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
    pitch = f"{m['pitch']} {m['pitch_st']:+.1f} st" if m.get("pitch") not in (None, "polyphonic") else (m.get("pitch") or "untracked")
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
        sounds[v] = measure(wav, os.path.join(var_dir, v + ".png"), coin_expect)

    version = json.load(open(os.path.join(ROOT, ".claude-plugin", "plugin.json"), encoding="utf-8"))["version"]
    data = {"version": version, "recipes": list(STYLE),
            "walkthrough": [{"id": i, "note": note, "diff": diff} for i, note, diff in WALK],
            "variants": variants, "sounds": sounds}
    with open(os.path.join(DEMO, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"wrote {rel(os.path.join(DEMO, 'data.json'))}: {len(STYLE)} recipes, {len(sounds)} sounds")


if __name__ == "__main__":
    main()
```

- [ ] **Step 5: Run the build, then the check**

Run: `python docs/build_site.py && python tests/test_site.py`
Expected: `wrote docs/demo/data.json: 26 recipes, 39 sounds` then `site data ok: 26 recipes, 39 sounds`.
Then compare doctor verdicts with the shipped ones: `python -c "import json;d=json.load(open('docs/demo/data.json'));[print(k,[l for l,_ in s['issues']]) for k,s in d['sounds'].items()]"`. Every recipe should be `['OK']`; walkthrough iter1-3 as in Step 3; naive_beep FAIL. If a recipe shows a `poly` or `untracked` WARN only because `analyze` ran without the lead-layer pitch signal, drop `pitch` from that call's expect (doctor.py CLI semantics) and note it in the commit.

- [ ] **Step 6: Commit the script, patches and check**

```bash
git add docs/build_site.py docs/demo/walkthrough/*.json tests/test_site.py
git commit -m "Site build script: doctor data, walkthrough, variants and seam clips for the demo page"
```

- [ ] **Step 7: Commit the generated assets**

```bash
git add docs/demo
git commit -m "Demo assets generated by docs/build_site.py"
```

---

### Task 2: Page shell, shared player, static sections, star CTA

**Files:**
- Modify (full rewrite): `index.html`

**Interfaces:**
- Produces, inside the page script: `$(sel, root)`, `$$(sel, root)`, `D` (the loaded data), `player(s, opts) -> HTMLElement` where `s` has `src, dur, peaks` and `opts = {loop, label, compact, mark}` (`mark`: 0..1 position of a vertical seam line), `stopAll()`, `docTable(s, prev) -> HTML string`, `esc(str)`, and empty containers `#compare`, `#walk`, `#rec`, `#loopsBox`, `#var` (class `demo`) that later tasks fill from functions `buildCompare()`, `buildWalk()`, `buildRecipes()`, `buildLoops()`, `buildVariants()`. Task 2 defines these as no-ops so the page runs.

- [ ] **Step 1: Write the new `index.html`**

```html
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>game-sfx · game sound effects your AI agent can check</title>
<meta name="description" content="A Claude Code skill for game SFX. Claude can't hear, so game-sfx gives it a doctor: loudness, clicks, pitch and a spectrogram it can read. Hear every recipe, the doctor loop, seamless loops and variants in your browser.">
<meta name="theme-color" content="#f6f4ee">
<meta property="og:type" content="website">
<meta property="og:title" content="game-sfx · an AI can't hear, this lets it measure">
<meta property="og:description" content="Play every recipe, watch the doctor loop fix a coin sound step by step, and hear seamless loops and variants.">
<meta property="og:image" content="https://raw.githubusercontent.com/GhazaGG/Game-Sound-Effect-for-Claude/main/docs/img/coin_cartoon.png">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' fill='%231a1a1a'/%3E%3Cpath d='M6 16h3M11 11v10M16 7v18M21 11v10M26 14v4' stroke='%23f6f4ee' stroke-width='2.5'/%3E%3C/svg%3E">
<style>
:root{--paper:#f6f4ee;--sheet:#fffdf8;--ink:#1a1a1a;--ink2:#4a4944;--dim:#85837a;--rule:#d9d5ca;--acc:#b0402a;--warn:#8a5a00;--ok:#2f6b3a;
  --serif:Georgia,"Times New Roman",serif;--sans:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;--mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 var(--sans)}
.wrap{max-width:920px;margin:0 auto;padding:0 20px}
a{color:var(--ink);text-underline-offset:3px}
:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
button{font:inherit;color:inherit;cursor:pointer}
code,.m{font-family:var(--mono)}
nav{display:flex;justify-content:space-between;align-items:center;gap:12px 20px;flex-wrap:wrap;padding:16px 0;border-bottom:1px solid var(--ink);font:13px var(--mono)}
nav .links{display:flex;gap:18px;align-items:center;flex-wrap:wrap}
nav a{text-decoration:none}nav a:hover{text-decoration:underline}
.brand{font-weight:700}.brand span{font-weight:400;color:var(--dim)}
.star{display:inline-flex;align-items:center;gap:8px;background:var(--ink);color:var(--paper)!important;text-decoration:none!important;font:600 13px var(--mono);padding:7px 12px;border:1px solid var(--ink)}
.star:hover{background:var(--acc);border-color:var(--acc)}
.star b{font-weight:400;border-left:1px solid currentColor;padding-left:8px}.star b:empty{display:none}
.hero{padding:60px 0 44px}
h1,h2{font-family:var(--serif);font-weight:400;letter-spacing:-.01em}
h1{font-size:clamp(2.1rem,5.5vw,3.4rem);line-height:1.08;margin:0 0 18px;max-width:14em}
.lede{font-size:1.12rem;color:var(--ink2);max-width:36em;margin:0 0 28px}
.install{display:flex;align-items:stretch;max-width:580px;border:1px solid var(--ink);background:var(--sheet)}
.install code{flex:1;font-size:14px;padding:11px 14px;overflow-x:auto;white-space:nowrap;scrollbar-width:none}
.install code span,pre span{color:var(--dim)}
.btn{background:var(--ink);color:var(--paper);border:0;font:600 13px var(--mono);padding:0 16px}
.btn:hover{background:var(--acc)}
.facts{display:flex;flex-wrap:wrap;gap:4px 26px;margin:20px 0 0;padding:0;list-style:none;font:13px var(--mono);color:var(--ink2)}
section{border-top:1px solid var(--ink);padding:40px 0 48px}
.sec{font:12px var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--dim);margin:0 0 4px}
.new{color:var(--acc)}
h2{font-size:clamp(1.6rem,4vw,2rem);line-height:1.15;margin:0 0 8px}
.sub{color:var(--ink2);max-width:42em;margin:0 0 24px}
figure{margin:0;border:1px solid var(--ink);background:var(--sheet);padding:12px}
figure img{display:block;width:100%;height:auto}
figcaption{font:italic 14px/1.45 var(--serif);color:var(--ink2);margin-top:8px}
figcaption b{font:600 12px var(--mono);color:var(--ink)}
table{width:100%;border-collapse:collapse;font:13px/1.45 var(--mono)}
th{text-align:left;font-weight:400;color:var(--dim);border-bottom:1px solid var(--ink);padding:5px 8px 5px 0}
td{border-bottom:1px solid var(--rule);padding:6px 8px 6px 0;vertical-align:top}
td.chg{background:#f3e3c4}
.FAIL{color:var(--acc);font-weight:700}.WARN{color:var(--warn);font-weight:700}.OK{color:var(--ok);font-weight:700}
.pl{display:flex;align-items:center;gap:10px;margin:10px 0}
.play{flex:none;width:34px;height:34px;border:1px solid var(--ink);background:var(--sheet);display:grid;place-items:center;padding:0}
.play:hover,.playing>.play{background:var(--ink);color:var(--paper)}
.play svg{width:12px;height:12px;fill:currentColor}
.play .i2{display:none}.playing>.play .i1{display:none}.playing>.play .i2{display:block}
.wave{flex:1;height:34px;min-width:60px;cursor:pointer}
.wave canvas{display:block;width:100%;height:100%}
.t{font:12px var(--mono);color:var(--dim);min-width:3.6em;text-align:right}
.compact{margin:0}.compact .wave{display:none}
pre{background:var(--sheet);border:1px solid var(--ink);padding:12px 14px;overflow-x:auto;font:13px/1.6 var(--mono);margin:0 0 14px}
.flow{font:14px var(--mono);border:1px solid var(--ink);background:var(--sheet);padding:12px 14px;margin:0 0 22px;overflow-x:auto;white-space:nowrap}
.caps{display:grid;grid-template-columns:150px 1fr;gap:0;margin:0}
.caps dt{font:600 13px var(--mono);padding:9px 12px 9px 0;border-bottom:1px solid var(--rule)}
.caps dd{margin:0;padding:8px 0;border-bottom:1px solid var(--rule);color:var(--ink2)}
@media(max-width:560px){.caps{grid-template-columns:1fr}.caps dt{border:0;padding-bottom:0}}
.cta{display:flex;flex-wrap:wrap;align-items:center;gap:12px 18px;border:1px solid var(--ink);background:var(--sheet);padding:14px 16px;margin-top:28px}
.cta p{margin:0;flex:1;min-width:220px;color:var(--ink2)}
.notice{font:13px var(--mono);color:var(--acc)}
footer{border-top:1px solid var(--ink);padding:22px 0 56px;color:var(--dim);font:13px var(--mono);display:flex;flex-wrap:wrap;gap:8px 24px;justify-content:space-between}
footer a{color:var(--ink2)}
/*SECTION-CSS*/
</style>
</head>
<body>
<div class="wrap">
<nav>
  <a class="brand" href="#top">game-sfx <span id="ver">v0.7.0</span></a>
  <span class="links"><a href="#loop">Doctor loop</a><a href="#recipes">Recipes</a><a href="#how">How it works</a><a href="#install">Install</a>
  <a class="star" href="https://github.com/GhazaGG/Game-Sound-Effect-for-Claude">★ Star <b></b></a></span>
</nav>

<header class="hero" id="top">
  <h1>An AI can't hear. game-sfx lets it measure.</h1>
  <p class="lede">Ask an agent for a coin sound and you get a beep that clicks, buzzes and runs too long, because it has no way to listen. game-sfx is a Claude Code skill that renders the sound, measures it like a mixing engineer would, draws a spectrogram Claude can read, and fixes what the numbers show.</p>
  <div class="install"><code><span>/plugin marketplace add</span> GhazaGG/Game-Sound-Effect-for-Claude</code><button class="btn" id="copy">Copy</button></div>
  <ul class="facts"><li><span id="nrec">26</span> recipes</li><li>pure Python stdlib</li><li>no API key, works offline</li><li>Unity · Godot · Unreal · Phaser</li></ul>
</header>

<section id="ab">
  <p class="sec">§1 · Same request, two results</p>
  <h2>"A coin pickup sound."</h2>
  <p class="sub">Left, what an agent usually writes. Right, the same request with game-sfx. Each figure is the spectrogram Claude reads; the table is the doctor's report.</p>
  <div class="demo" id="compare"></div>
</section>

<section id="loop">
  <p class="sec">§2 · The doctor loop <span class="new">· new</span></p>
  <h2>Render, measure, fix, repeat</h2>
  <p class="sub">One coin sound from first draft to final, four steps. Every step below was rendered by <code>sfx.py</code> and checked by <code>doctor.py</code>; the patches are a reconstruction of the steps, not a recorded session.</p>
  <div class="demo" id="walk"></div>
  <div class="cta"><p>Step 4 is the part no metric catches: the doctor passed step 3, the ear asked for more. If that's the kind of loop you want your agent to run, a star helps other people find it.</p><a class="star" href="https://github.com/GhazaGG/Game-Sound-Effect-for-Claude">★ Star on GitHub <b></b></a></div>
</section>

<section id="recipes">
  <p class="sec">§3 · Recipes</p>
  <h2>Every recipe, playable</h2>
  <p class="sub">Each sound is a small JSON patch you can copy and edit. Open a row to see the spectrogram and the patch.</p>
  <div class="demo" id="rec"></div>
</section>

<section id="loops">
  <p class="sec">§4 · Seamless loops <span class="new">· new</span></p>
  <h2>Loops with no click at the seam</h2>
  <p class="sub">Ambience has to repeat for minutes. These play on repeat; "seam" plays the last second followed by the first, so you can listen right at the wrap point (the line in the middle). The doctor checks it too.</p>
  <div class="demo" id="loopsBox"></div>
</section>

<section id="variants">
  <p class="sec">§5 · Variants <span class="new">· new</span></p>
  <h2>Never the same coin twice</h2>
  <p class="sub">Picking up eight coins with one file sounds like a machine gun. <code>--mutate 0.15</code> nudges the patch's numbers per variant, so one recipe gives a family of related sounds for the game's random container.</p>
  <div class="demo" id="var"></div>
</section>

<section id="how">
  <p class="sec">§6 · How it works</p>
  <h2>A doctor in the loop</h2>
  <p class="flow">ask → patch.json → render → doctor → fix ↺ → WAV · OGG · Godot .tres</p>
  <dl class="caps">
    <dt>Synth</dt><dd>Band-limited oscillators, FM, a Karplus-Strong pluck and modal bars. Envelopes always end at zero, loudness is matched in LUFS.</dd>
    <dt>Doctor</dt><dd>Peak, true peak, LUFS, crest, brightness, harsh and aliasing energy, pitch direction, attack, decay, hit count and loop seams, plus a spectrogram PNG.</dd>
    <dt>CC0 foley</dt><dd>Finds free recordings on Freesound, cuts the cleanest single hits and layers impact, surface texture and a small room.</dd>
    <dt>Textures</dt><dd>Grain clouds and gusts for rain, wind, fire and water, rendered as seamless loops.</dd>
    <dt>Effects</dt><dd>Bitcrush, wavefold and other shapers, ring modulation and reverb, per layer.</dd>
    <dt>Mutate</dt><dd>One patch becomes a set of related variants, loudness-matched for random playback.</dd>
    <dt>Your game</dt><dd>Detects the engine, reads the project and writes a sound bible so every sound feels like the same game.</dd>
  </dl>
</section>

<section id="install">
  <p class="sec">§7 · Install</p>
  <h2>Two commands in Claude Code</h2>
<pre><span>/plugin marketplace add</span> GhazaGG/Game-Sound-Effect-for-Claude
<span>/plugin install</span> game-sfx@game-sfx</pre>
  <p class="sub">Then ask in plain words: <em>"make a coin pickup sound for my platformer, with 4 variants."</em> You get game-ready WAV files, and OGG or a Godot randomizer when you ask. Other agents that read the Agent Skills format can use it too; see the <a href="https://github.com/GhazaGG/Game-Sound-Effect-for-Claude#readme">README</a>.</p>
  <div class="cta"><p>Free and MIT licensed. If it saved you from raw beeps, a star is how others find it.</p><a class="star" href="https://github.com/GhazaGG/Game-Sound-Effect-for-Claude">★ Star on GitHub <b></b></a></div>
</section>

<footer>
  <span>MIT licensed. Sounds you make with it are yours.</span>
  <span><a href="https://github.com/GhazaGG/Game-Sound-Effect-for-Claude">Source</a> · <a href="https://github.com/GhazaGG/Game-Sound-Effect-for-Claude/discussions">Share a patch</a> · <a href="https://github.com/GhazaGG/Game-Sound-Effect-for-Claude/issues">Report a sound</a></span>
</footer>
</div>

<script>
const $=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const ICON='<svg viewBox="0 0 12 12" aria-hidden="true"><path class="i1" d="M2 1v10l9-5z"/><g class="i2"><rect x="2" y="1" width="3" height="10"/><rect x="7" y="1" width="3" height="10"/></g></svg>';
const REPO="GhazaGG/Game-Sound-Effect-for-Claude";
let D=null,current=null;

function stopAll(){if(current){current.pause();current=null}}

// One player per sound. Audio is created on first play, so loading the page fetches no WAV.
function player(s,o={}){
  const el=document.createElement("div");el.className="pl"+(o.compact?" compact":"");
  const name=o.label||s.src.split("/").pop();
  el.innerHTML=`<button class="play" aria-label="Play ${esc(name)}">${ICON}</button><div class="wave" tabindex="0" role="slider" aria-label="Seek ${esc(name)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><canvas></canvas></div><span class="t">${s.dur.toFixed(2)}s</span>`;
  const cv=$("canvas",el),wave=$(".wave",el);let a=null,pos=0,raf=0;
  const at=()=>a?a.currentTime:pos;
  const draw=()=>{
    const d=devicePixelRatio||1,w=cv.clientWidth*d,h=cv.clientHeight*d;if(!w)return;
    cv.width=w;cv.height=h;const g=cv.getContext("2d"),n=Math.floor(w/(3*d)),prog=at()/s.dur;
    for(let i=0;i<n;i++){const v=s.peaks[Math.floor(i/n*s.peaks.length)]||0,bh=Math.max(1.5*d,v*h);
      g.fillStyle=i/n<prog?"#1a1a1a":"#c9c4b6";g.fillRect(i*3*d,(h-bh)/2,2*d,bh)}
    if(o.mark!=null){g.fillStyle="#b0402a";g.fillRect(Math.round(o.mark*w)-d,0,2*d,h)}
    wave.setAttribute("aria-valuenow",Math.round(prog*100));
  };
  const tick=()=>{draw();if(a&&!a.paused)raf=requestAnimationFrame(tick)};
  const ensure=()=>{if(a)return a;a=new Audio(s.src);a.loop=!!o.loop;a.currentTime=pos;
    a.onpause=()=>{el.classList.remove("playing");cancelAnimationFrame(raf);draw()};
    a.onended=()=>{a.currentTime=0;el.classList.remove("playing");draw()};return a};
  const ctl={pause:()=>a&&a.pause(),play:()=>{stopAll();ensure();if(a.ended)a.currentTime=0;a.play();el.classList.add("playing");current=ctl;tick()}};
  $(".play",el).onclick=()=>a&&!a.paused?(a.pause(),current=null):ctl.play();
  const seek=f=>{f=Math.min(Math.max(f,0),.999);pos=f*s.dur;if(a)a.currentTime=pos;draw()};
  wave.onclick=e=>{const r=wave.getBoundingClientRect();seek((e.clientX-r.left)/r.width)};
  wave.onkeydown=e=>{const k={ArrowRight:.05,ArrowLeft:-.05}[e.key];if(k!=null){e.preventDefault();seek(at()/s.dur+k)}
    else if(e.key===" "||e.key==="Enter"){e.preventDefault();$(".play",el).click()}};
  new ResizeObserver(draw).observe(cv);
  el.ctl=ctl;return el;
}

// Doctor report as a table. `prev` marks the cells that changed since the previous step.
const ROWS=[["length","dur",v=>v.toFixed(2)+" s"],["peak","peak",v=>v.toFixed(1)+" dBFS"],["loudness","lufs",v=>v.toFixed(1)+" LUFS"],
  ["crest","crest",v=>v.toFixed(1)+" dB"],["brightness","centroid",v=>v+" Hz"],["pitch","pitch",v=>v]];
function docTable(s,prev){
  const rows=ROWS.map(([lab,k,f])=>`<tr><td>${lab}</td><td${prev&&prev[k]!==s[k]?' class="chg"':""}>${esc(f(s[k]))}</td></tr>`).join("");
  const iss=s.issues.map(([lv,msg])=>`<tr><td class="${lv}">${lv}</td><td>${esc(msg)}</td></tr>`).join("");
  return `<table><tr><th>metric</th><th>value</th></tr>${rows}<tr><th colspan="2">findings</th></tr>${iss}</table>`;
}

function buildCompare(){}
function buildWalk(){}
function buildRecipes(){}
function buildLoops(){}
function buildVariants(){}

fetch("docs/demo/data.json").then(r=>{if(!r.ok)throw r.status;return r.json()}).then(d=>{
  D=d;$("#ver").textContent="v"+d.version;$("#nrec").textContent=d.recipes.length;
  buildCompare();buildWalk();buildRecipes();buildLoops();buildVariants();
}).catch(()=>$$(".demo").forEach(x=>x.innerHTML=`<p class="notice">The demos couldn't load here. Listen on <a href="https://github.com/${REPO}">GitHub</a>.</p>`));

fetch("https://api.github.com/repos/"+REPO).then(r=>r.json()).then(j=>{
  if(Number.isFinite(j.stargazers_count))$$(".star b").forEach(b=>b.textContent=j.stargazers_count)}).catch(()=>{});

$("#copy").onclick=e=>navigator.clipboard.writeText("/plugin marketplace add "+REPO).then(()=>{
  e.target.textContent="Copied";setTimeout(()=>e.target.textContent="Copy",1500)}).catch(()=>{});
</script>
</body>
</html>
```

- [ ] **Step 2: Check it in a browser**

Run: `python -m http.server 8765` in the repo root, open `http://localhost:8765/`. Expected: paper page, all static sections, star buttons show a number, no console errors, demo sections empty. Rename `docs/demo/data.json` temporarily to see the notice in all five demo boxes, then rename it back.

- [ ] **Step 3: Commit**

```bash
git add index.html
git commit -m "Demo page: lab-notebook shell, shared player, static sections and star CTAs"
```

---

### Task 3: §1 comparison and §3 recipe table

**Files:** Modify `index.html` (replace `function buildCompare(){}` and `function buildRecipes(){}`; insert CSS at `/*SECTION-CSS*/`).

**Interfaces:** Consumes `D`, `player`, `docTable`, `esc`, `$`, `$$`.

- [ ] **Step 1: CSS (insert before `/*SECTION-CSS*/`)**

```css
.ab{display:grid;grid-template-columns:1fr 1fr;gap:20px}
@media(max-width:720px){.ab{grid-template-columns:1fr}}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 14px}
.chip{background:var(--sheet);border:1px solid var(--rule);font:12px var(--mono);padding:5px 10px}
.chip[aria-pressed=true]{background:var(--ink);color:var(--paper);border-color:var(--ink)}
.rec{border-top:1px solid var(--ink)}
.row{display:grid;grid-template-columns:auto minmax(150px,1fr) 90px 64px 84px;gap:12px;align-items:center;padding:8px 0;border-bottom:1px solid var(--rule);font:13px var(--mono)}
.row .nm{background:none;border:0;padding:0;text-align:left;font:600 13px var(--mono);text-decoration:underline;text-decoration-color:var(--rule);text-underline-offset:4px}
.row .nm[aria-expanded=true]{color:var(--acc)}
.row .ds{grid-column:2/-1;font:14px/1.45 var(--sans);color:var(--ink2);margin-top:-6px}
.row .st,.row .ln,.row .lu{color:var(--ink2)}
.detail{display:grid;grid-template-columns:1.2fr 1fr;gap:16px;padding:14px 0 18px;border-bottom:1px solid var(--rule)}
.detail pre{max-height:320px;margin:0}
.detail .cp{margin-top:8px;padding:7px 12px}
@media(max-width:720px){.row{grid-template-columns:auto 1fr auto}.row .st,.row .lu{display:none}.detail{grid-template-columns:1fr}}
```

- [ ] **Step 2: JS**

```js
function buildCompare(){
  const side=(id,label,cap)=>{const s=D.sounds[id],c=document.createElement("div");
    c.innerHTML=`<figure><img src="${s.png}" alt="Spectrogram of ${id}" loading="lazy" width="400" height="248"><figcaption><b>Fig. 1${label}</b> · ${esc(cap)}</figcaption></figure><div class="pv"></div>${docTable(s)}`;
    $(".pv",c).replaceWith(player(s,{label:id}));return c};
  const box=$("#compare");box.className="demo ab";
  box.append(side("naive_beep","a","What an agent usually writes: a full-scale beep, flat and clipped."),
             side("coin_cartoon","b","coin_cartoon with game-sfx: a two-note FM bell that decays to silence."));
}

function buildRecipes(){
  const box=$("#rec"),styles=["all",...new Set(D.recipes.map(n=>D.sounds[n].style))];
  box.innerHTML=`<div class="chips" role="group" aria-label="Filter by style">${styles.map((s,i)=>`<button class="chip" aria-pressed="${!i}" data-s="${s}">${s}</button>`).join("")}</div><div class="rec"></div>`;
  const list=$(".rec",box);
  for(const n of D.recipes){const s=D.sounds[n],row=document.createElement("div");
    row.className="row";row.dataset.style=s.style;
    row.innerHTML=`<span class="pv"></span><button class="nm" aria-expanded="false">${n}</button><span class="st">${s.loop?"loop · ":""}${s.style}</span><span class="ln">${s.dur.toFixed(2)}s</span><span class="lu">${s.lufs.toFixed(1)} LUFS</span><span class="ds">${esc(s.desc)}</span>`;
    $(".pv",row).replaceWith(player(s,{label:n,compact:true,loop:s.loop}));
    $(".t",row).remove();
    const nm=$(".nm",row);let det=null;
    nm.onclick=async()=>{const open=nm.getAttribute("aria-expanded")==="true";nm.setAttribute("aria-expanded",!open);
      if(open){det.hidden=true;return}
      if(!det){det=document.createElement("div");det.className="detail";
        det.innerHTML=`<figure><img src="${s.png}" alt="Spectrogram of ${n}" width="400" height="248"><figcaption><b>${n}</b> · what Claude reads. Top: amplitude. Below: log-frequency spectrogram, 50 Hz to 22 kHz.</figcaption></figure><div><pre>loading…</pre><button class="btn cp">Copy patch</button></div>`;
        row.after(det);
        const txt=await fetch(s.patch).then(r=>r.text()).catch(()=>"couldn't load "+s.patch);
        $("pre",det).textContent=txt;
        $(".cp",det).onclick=e=>navigator.clipboard.writeText(txt).then(()=>{e.target.textContent="Copied";setTimeout(()=>e.target.textContent="Copy patch",1500)})}
      det.hidden=false};
    list.append(row)}
  $(".chips",box).onclick=e=>{const b=e.target.closest(".chip");if(!b)return;
    $$(".chip",box).forEach(c=>c.setAttribute("aria-pressed",c===b));
    $$(".row",box).forEach(r=>{const hide=b.dataset.s!=="all"&&r.dataset.style!==b.dataset.s;r.hidden=hide;
      const d=r.nextElementSibling;if(d&&d.classList.contains("detail")&&hide){d.hidden=true;$(".nm",r).setAttribute("aria-expanded","false")}})};
}
```

- [ ] **Step 3: Browser check** — both §1 players play and seek, tables show FAIL/WARN for naive_beep and OK for coin; §3 lists 26 rows, filter chips work, a row opens to figure + JSON, Copy patch works, only one sound plays at a time.

- [ ] **Step 4: Commit** — `git commit -am "Demo page: §1 comparison with doctor tables, §3 recipe table with spectrogram and patch"`

---

### Task 4: §2 doctor-loop stepper

**Files:** Modify `index.html` (replace `function buildWalk(){}`; CSS before `/*SECTION-CSS*/`).

- [ ] **Step 1: CSS**

```css
.steps{display:flex;border:1px solid var(--ink);margin:0 0 16px;overflow-x:auto}
.steps button{flex:1;min-width:110px;background:var(--sheet);border:0;border-right:1px solid var(--ink);padding:10px 12px;text-align:left;font:12px var(--mono)}
.steps button:last-child{border-right:0}
.steps button[aria-selected=true]{background:var(--ink);color:var(--paper)}
.steps .v{display:block;font-weight:700;margin-top:2px}
.stepbody{display:grid;grid-template-columns:1.1fr 1fr;gap:20px}
.stepbody .note{font:17px/1.5 var(--serif);margin:0 0 12px}
@media(max-width:720px){.stepbody{grid-template-columns:1fr}}
```

- [ ] **Step 2: JS**

```js
function buildWalk(){
  const box=$("#walk"),W=D.walkthrough;
  const verdict=s=>s.issues.some(i=>i[0]==="FAIL")?"FAIL":s.issues.some(i=>i[0]==="WARN")?"WARN":"OK";
  box.innerHTML=`<div class="steps" role="tablist" aria-label="Doctor loop steps">${W.map((w,i)=>{const v=verdict(D.sounds[w.id]);
    return `<button role="tab" aria-selected="${!i}" data-i="${i}">step ${i+1}<span class="v ${v}">${v}</span></button>`}).join("")}</div><div class="stepbody" role="tabpanel"></div>`;
  const body=$(".stepbody",box);
  const show=i=>{const w=W[i],s=D.sounds[w.id],prev=i?D.sounds[W[i-1].id]:null;
    $$(".steps button",box).forEach((b,j)=>b.setAttribute("aria-selected",j===i));
    body.innerHTML=`<div><figure><img src="${s.png}" alt="Spectrogram of step ${i+1}" width="400" height="248"><figcaption><b>Fig. 2.${i+1}</b> · ${esc(w.id)}${i===W.length-1?" (the shipped recipe)":""}</figcaption></figure><div class="pv"></div></div><div><p class="note">${esc(w.note)}</p><pre>${esc(w.diff).replace(/^(\+.*)$/gm,"<b>$1</b>").replace(/^(-.*)$/gm,"<span>$1</span>")}</pre>${docTable(s,prev)}</div>`;
    $(".pv",body).replaceWith(player(s,{label:"step "+(i+1)}))};
  $(".steps",box).onclick=e=>{const b=e.target.closest("button");if(b){stopAll();show(+b.dataset.i)}};
  $(".steps",box).onkeydown=e=>{const k={ArrowRight:1,ArrowLeft:-1}[e.key];if(!k)return;
    const i=(+document.activeElement.dataset.i+k+W.length)%W.length;$$(".steps button",box)[i].focus();show(i)};
  show(0);
}
```

- [ ] **Step 3: Browser check** — four tabs labelled FAIL/FAIL/OK/OK (or as the data says), each shows its figure, note, diff and table with changed cells highlighted; arrow keys move between tabs; playing then switching tabs stops the sound.

- [ ] **Step 4: Commit** — `git commit -am "Demo page: §2 doctor loop, four steps with spectrogram, diff and report"`

---

### Task 5: §4 loops and §5 variants

**Files:** Modify `index.html` (replace `function buildLoops(){}` and `function buildVariants(){}`; CSS before `/*SECTION-CSS*/`).

- [ ] **Step 1: CSS**

```css
.loops{display:grid;gap:0;border-top:1px solid var(--ink)}
.lp{display:grid;grid-template-columns:200px 1fr 1fr;gap:14px;align-items:center;padding:12px 0;border-bottom:1px solid var(--rule)}
.lp h3{margin:0;font:600 13px var(--mono)}.lp small{display:block;font:12px var(--mono);color:var(--dim)}
.lp .pl{margin:0}.lp .lab{font:11px var(--mono);color:var(--dim);margin-bottom:2px}
@media(max-width:720px){.lp{grid-template-columns:1fr}}
.vbtns{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 16px}
.vbtns .btn{padding:10px 14px}
.vgrid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}
.vgrid figure{padding:8px}.vgrid figure.on{outline:2px solid var(--acc)}
.vgrid figcaption{font-size:12px}
@media(max-width:560px){.vgrid{grid-template-columns:repeat(2,1fr)}}
```

- [ ] **Step 2: JS**

```js
function buildLoops(){
  const box=$("#loopsBox");box.className="demo loops";
  for(const n of D.recipes.filter(n=>D.sounds[n].loop)){const s=D.sounds[n],v=s.issues[0][0],r=document.createElement("div");r.className="lp";
    r.innerHTML=`<div><h3>${n}</h3><small>${s.dur.toFixed(1)} s · doctor <span class="${v}">${v}</span></small></div><div><div class="lab">on repeat</div><span class="a"></span></div><div><div class="lab">seam: last 1 s → first 1 s</div><span class="b"></span></div>`;
    $(".a",r).replaceWith(player(s,{label:n+" on repeat",loop:true}));
    $(".b",r).replaceWith(player(s.seam,{label:n+" seam",mark:.5}));
    box.append(r)}
}

let seqTimer=0;
function buildVariants(){
  const box=$("#var"),V=D.variants,one=D.sounds[V[0].replace(/_\d+$/,"")];
  box.innerHTML=`<div class="vbtns"><button class="btn" data-m="same">▶ One file ×8</button><button class="btn" data-m="vary">▶ 8 variants, shuffled</button></div><div class="vgrid"></div>`;
  const grid=$(".vgrid",box);
  V.forEach(id=>{const s=D.sounds[id],f=document.createElement("figure");f.dataset.id=id;
    f.innerHTML=`<img src="${s.png}" alt="Spectrogram of ${id}" loading="lazy" width="400" height="248"><figcaption><b>${id.slice(-2)}</b> · ${s.lufs.toFixed(1)} LUFS · ${esc(s.pitch)}</figcaption><span class="pv"></span>`;
    $(".pv",f).replaceWith(player(s,{label:id,compact:true}));grid.append(f)});
  const run=list=>{stopAll();clearTimeout(seqTimer);let i=0;
    const step=()=>{$$("figure",grid).forEach(f=>f.classList.toggle("on",f.dataset.id===list[i-1]));
      if(i>=list.length){$$("figure",grid).forEach(f=>f.classList.remove("on"));return}
      const a=new Audio(D.sounds[list[i]]?.src||one.src);a.play();i++;seqTimer=setTimeout(step,420)};step()};
  $(".vbtns",box).onclick=e=>{const b=e.target.closest("button");if(!b)return;
    if(b.dataset.m==="same")run(Array(8).fill("coin_cartoon"));
    else{const l=[...V];for(let i=l.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[l[i],l[j]]=[l[j],l[i]]}run(l)}};
}
```

Note: `run(Array(8).fill("coin_cartoon"))` plays `D.sounds.coin_cartoon.src`; the 8 shuffled variants are a permutation, so none repeats back to back.

- [ ] **Step 3: Browser check** — six loop rows; "on repeat" keeps playing past the end; seam clip shows a red line at the middle and plays 2 s; "One file ×8" is eight identical hits, "8 variants" lights each figure as it plays; compact variant players play single files.

- [ ] **Step 4: Commit** — `git commit -am "Demo page: §4 seamless loops with seam clips, §5 mutate variants"`

---

### Task 6: Final verification, README pointer, memory

**Files:** Modify `README.md` (one line, if wording changed), memory file `pending-v07-release-and-site.md`.

- [ ] **Step 1:** Run `python tests/test_site.py` and `python tests/test_recipes.py`; both pass.
- [ ] **Step 2:** Browser at 1280px and 360px: screenshot both, no horizontal scroll at 360px, console free of errors, keyboard Tab reaches every play button, seek slider and step tab.
- [ ] **Step 3:** Network panel on fresh load: no `.wav` requests until a play button is pressed.
- [ ] **Step 4:** README line 178 still describes the page; update to "every recipe playable, the doctor loop step by step, seamless loops and variants" and commit: `git commit -am "README: describe the redesigned demo page"`.
- [ ] **Step 5:** Ask the user to review the page, then merge only with their OK.
