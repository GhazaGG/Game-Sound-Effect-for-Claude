<div align="center">

# 🔊 game-sfx

**Game sound effects your AI agent can actually design.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-3776AB.svg?logo=python&logoColor=white)](#install)
[![Zero dependencies](https://img.shields.io/badge/synth-zero%20dependencies-brightgreen.svg)](#privacy--network)
[![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-D97757.svg)](#install)
[![Live demo](https://img.shields.io/badge/%F0%9F%8E%A7-listen%20to%20the%20demo-ff8a4c.svg)](https://ghazagg.github.io/Game-Sound-Effect-for-Claude/)
[![skills.sh](https://www.skills.sh/b/GhazaGG/Game-Sound-Effect-for-Claude)](https://www.skills.sh/ghazagg/game-sound-effect-for-claude)
[![Engines](https://img.shields.io/badge/engines-Unity%20%C2%B7%20Godot%20%C2%B7%20Unreal%20%C2%B7%20Phaser-555.svg)](#it-learns-your-game)

</div>

Ask Claude for a coin sound and you usually get a raw beep that clicks, hisses and lasts too long. Claude can't hear, so it can't tell.

## Before → after

**[▶ Listen to every recipe in your browser](https://ghazagg.github.io/Game-Sound-Effect-for-Claude/)**

Same request, "a coin pickup sound". The doctor report and spectrogram are what Claude sees:

| What an agent usually writes | With game-sfx (`coin_cartoon`) |
|---|---|
| ![naive beep spectrogram](docs/img/naive_beep.png) | ![coin spectrogram](docs/img/coin_cartoon.png) |
| `FAIL clipped` · `WARN clicks at start/end` · `WARN flat, no transient` · 0 dBFS, 0.6 s of buzz | `OK` · -16 LUFS · a two-note FM bell that rings out and decays to silence |
| 🎧 [naive_beep.wav](examples/naive_beep.wav) | 🎧 [coin_cartoon.wav](examples/coin_cartoon.wav) |

*Top strip: amplitude. Below: log-frequency spectrogram (50 Hz to 22 kHz). Dotted lines mark 100 Hz, 1 kHz and 10 kHz.*

## What's inside

**game-sfx** is a Claude Code skill that works around the fact that Claude can't hear:

- **Recipes.** Layered patches (transient + body + tail) built from sound-design practice and sfxr's own presets.
- **Synth.** A click-proof synth with band-limited oscillators, envelopes that always end at zero, DC removal, LUFS-matched loudness and tail trimming.
- **Sample pipeline.** For real-world foley, it finds CC0 recordings on Freesound, cuts out the cleanest single hits, and layers them as *shared impact + surface texture + small room*.
- **Doctor.** Measures peak and true peak, LUFS, crest, brightness and harsh/aliasing energy, then draws a **spectrogram PNG**. Claude reads that picture to check its own work. It also checks **intent**: which way the pitch moves (a jump must rise, a hit must fall), attack and decay, how many hits it holds, whether a loop clicks at its seam, and whether a set of variants is evenly loud. It reads WAV (16/24/32-bit PCM and float, any sample rate) on its own, and OGG and MP3 with ffmpeg.
- **Preview.** Lays sounds out the way the game plays them (gallop, walk, sequence), old vs new, so **your ears** make the final call.
- **Review page.** `review.py` writes one self-contained HTML page with every sound: Keep/Redo, a 1-10 score, ★ Best, notes, and **Copy results** to paste back to Claude. `--snapshot` keeps each round, so the next page shows old versions next to your own earlier comments.
- **Match an example sound (v0.8).** `match.py analyze example.wav` explains how a struck object or a whoosh is built: hit times, measured modes and the closest material, the noise band's sweep, envelope, reverb, and what the draft still lacks. Claude writes candidate patches from it, and `match.py fit` tunes their numbers toward the example (pitch and mode ratios stay as measured). Your ears decide on the review page.
- **Typo-proof patches.** An unknown key fails with "did you mean 'filters'?" instead of silently producing a wrong sound.
- **Accessibility captions (v0.8).** `--captions` writes `captions.csv` (`[metal tool clatters]`, its type, length and loop flag) from each patch's `caption`, following the Xbox and Game Accessibility Guidelines. Every recipe carries one.
- **UCS file names (v0.8).** `--ucs GG:MyGame` names files the [Universal Category System](https://universalcategorysystem.com/) way (`METLImpt_Metal Tool Drop_GG_MyGame.wav`) for sound libraries and tools like Soundminer and Soundly. Every recipe carries its CatID, checked against the official list.
- **Whole packs in one command.** `sfx.py "sfx/patches/**/*.json" -o assets/sfx --mirror-dirs` renders every sound with its own variant count and prints one summary line per sound. Notes can be written as `"C6"`, and a patch `"key"` warns about notes outside the scale, so a pack stays in one key.
- **Cheap DSP + Mutate (v0.7).** Per-layer `crush` (bitcrush and sample-rate reduction), `ring` (ring modulation), `shape` (fold, hard, asym waveshapers) and a tuned Karplus-Strong `pluck` string. `--mutate 0.15` nudges a patch's numbers per variant, so one patch gives a pack of related sounds (`--mutate-save` keeps each as its own patch). See [SKILL.md](skills/game-sfx/SKILL.md#effects-pluck-and-mutate-v07).

The synth is **pure Python stdlib**: no pip install, no API key, works offline. For realistic foley (hooves, footsteps, water) the **sample pipeline** finds CC0 recordings on Freesound, cuts out the cleanest hits and makes them game-ready (needs a free Freesound key + ffmpeg). Output is game-ready WAV for Godot, Unity, Unreal, Phaser and anything else.

## Install

In Claude Code:

```
/plugin marketplace add GhazaGG/Game-Sound-Effect-for-Claude
/plugin install game-sfx@game-sfx
```

Or copy `skills/game-sfx/` into `~/.claude/skills/`.

**Other agents** (Codex, Cursor, Gemini CLI, Copilot, OpenCode and more) read the same [Agent Skills](https://github.com/agentskills/agentskills) format:

```
npx skills add GhazaGG/Game-Sound-Effect-for-Claude
```

Add `-a codex` (or `cursor`, `claude-code`...) to pick the agent.

## Use

Just ask:

> make a coin pickup sound for my platformer, with 4 variants

> my hit sounds are weak, audit `assets/sfx/` and fix them

> I need a looping horse gallop for a courier game

Claude picks a recipe, renders it, reads the doctor report and spectrogram, iterates, and writes the files into your project. The JSON patch stays in your project too, so you can tweak it later.

You can also run the scripts yourself:

```bash
python skills/game-sfx/scripts/sfx.py skills/game-sfx/recipes/coin_cartoon.json -o out --variants 4 --png
python skills/game-sfx/scripts/doctor.py path/to/your/*.wav --png-dir sfx/preview

# straight into a Godot project: 4 variants, OGG, an AudioStreamRandomizer .tres, console loudness
python skills/game-sfx/scripts/sfx.py skills/game-sfx/recipes/laser_retro.json -o mygame/audio/sfx \
  --variants 4 --ogg --godot --target console
```

`--ogg` needs ffmpeg. For Unity and Phaser/Howler, [SKILL.md](skills/game-sfx/SKILL.md#delivery) has drop-in playback snippets that pick a variant at random, never the same one twice in a row.

```
coin_cartoon.wav  0.609s
  peak -5.2 dBFS (true -5.2) | -16.0 LUFS (max momentary -12.8) | crest 12.1 dB | centroid 3317 Hz
  energy <80Hz 0% | 2-5kHz 39% | >16kHz 0.0% | silence 0 ms
  attack 5 ms | decay 420 ms | hits 1 | pitch rising +7.0 st (995->1488 Hz) (lead)
  OK no problems found
```

## Included recipes

Listen to them in [`examples/`](examples/).

| Recipe | Style | What it is |
|---|---|---|
| `coin_cartoon` | cartoon | FM-bell "bling" with shimmer and a small room |
| `jump_cartoon` | cartoon | Springy "boing" with a decaying wobble |
| `hit_cartoon` | cartoon | Rounded "bonk": thump plus woodblock knock |
| `horse_gallop_cartoon` | cartoon | Coconut-shell clip-clop, seamless loop |
| `coin_retro` | retro | Two-note square pickup |
| `jump_retro` | retro | Detuned square sweeping up |
| `hoof_dirt_foley` | grounded | **Recorded** CC0 hoof impact + dirt texture, 4 paired variants (approved by ear in a Unity prototype) |
| `chest_knock_wood` | grounded | Knuckle knock on a hollow wooden chest (**modal** wood plate + box cavity) (approved by ear) |
| `metal_drop` | grounded | Small metal tool dropped: a **modal** ring with beating upper modes, seven bounces closing in and a soft floor thump (approved by ear, v0.8) |
| `glass_clink` | grounded | Two wine glasses touching: **modal** glass, two near-identical rings beating at 6 Hz (approved by ear) |
| `whoosh_swing` | any | Sword swing: one noise band sweeping 300 → 2000 → 500 Hz, 4 variants (approved by ear, v0.8) |
| `flyby_drone` | grounded | Quadcopter flying past with a real **Doppler** pitch drop: four beating rotors, prop wash and motor whine (approved by ear, v0.8) |
| `laser_retro` | retro | Square zap diving 1500 → 300 Hz with a tick |
| `powerup_retro` | retro | Fast rising square arpeggio, two octaves up |
| `explosion_retro` | retro | Noise crack, closing rumble, driven sub drop |
| `coin_8bit` | retro | Two-note pickup through a **bitcrusher** (5 bits, 12 kHz); the grit is aliasing, on purpose (approved by ear) |
| `robot_blip` | sci-fi | Saw beep pair with **ring modulation**, a metallic robot "ack" (approved by ear) |
| `pluck_harp` | any | **Karplus-Strong** strings, a C-E-G-C harp run in a small room (approved by ear) |
| `zap_fold` | sci-fi | Sine dive through a **wavefolder**: metallic harmonics that sweep with it (approved by ear) |
| `ui_error` | retro | Two muted squares falling, a gentle "no" |
| `ui_click` | any | Tiny tick + blip |
| `ui_confirm` | any | Two soft triangle notes rising a 5th |
| `hit` | synth placeholder | Noise snap + saturated thump + crunch. Replace with recordings for a grounded game |
| `horse_gallop` | synth placeholder | Procedural gallop loop. It sounds toy-like next to real hooves; use only as a stand-in |
| `rain_loop` | synth texture | Noise wash + dense soft patter + a few puddle plinks, seamless 4 s loop (approved by ear) |
| `wind_loop` | synth texture | Gusting band-passed wind with a doorway whistle, seamless 5 s loop (approved by ear) |
| `fire_loop` | synth texture | Campfire: low roar, wandering hiss, soft crackles and sparks, seamless 4 s loop (approved by ear) |
| `stream_loop` | synth texture | Babbling brook: moving flow hiss with sparse, clustered bubbles, seamless 8 s loop (approved by ear, v0.8) |

Styles are first-class. Tell Claude your game's look and every sound comes from the same palette (see [SKILL.md](skills/game-sfx/SKILL.md#style)).

[SKILL.md](skills/game-sfx/SKILL.md) has a recipe table for more categories: hurt, death, jingle, footstep, whoosh, magic and UI hover.

## It learns your game

Claude doesn't make sounds blind. On first use it does three things:

1. **Detects your engine** (Godot, Unity, Unreal, Phaser, GameMaker, LÖVE, Pygame) and its audio folder.
2. **Reads your project.** It looks at the README, design docs and art, audits the sounds you already have, and greps your code for gameplay events (`jump`, `collect`, `hit`...) that have no sound yet.
3. **Writes `sfx/SOUND_STYLE.md`**, a short sound bible covering style, palette, world materials, music key and loudness tiers. Every future sound follows it, so they all sound like one game.

Every sound keeps its editable source in `sfx/patches/<name>.json`. To change one, say "the coin is too shrill" and Claude edits the patch, re-renders it to the same file and logs the decision. Or edit the JSON yourself.

## How it works

```
request → synth or samples?
   synth:   recipe → sfx.py
   samples: freesound.py → slice.py → sfx.py (impact + texture layers)
→ doctor.py (metrics + spectrogram) → Claude looks → tweak → variants
→ review.py page / preview.py (A/B in the game's rhythm) → you listen and paste verdicts → your assets/
```

## Privacy & network

- **Offline by default.** `sfx.py`, `doctor.py`, `slice.py`, `preview.py`, `review.py` and `match.py` never touch the network. They read and write only the files you point them at.
- **`freesound.py` is the only script that goes online.** It calls `https://freesound.org/apiv2` (search, similar sounds, sound info) and downloads the preview files it links to. It sends nothing else: no telemetry, no project files.
- **Your Freesound key** is read from the `FREESOUND_API_KEY` environment variable. On Windows, if it isn't in the environment, it is read from the user's registry environment. The key is sent only to freesound.org in the `Authorization` header and is never printed or written to disk.
- **Reference sounds:** `doctor.py --ref`, `expect.ref` and `match.py` read the example file locally to compare it with a render; it is never uploaded or sent anywhere, and never copied into any output.
- **External programs:** `ffmpeg` / `ffprobe` (if installed) decode non-WAV audio. They are called with argument lists, never through a shell.

## Roadmap

- [x] Click-proof synth, doctor and spectrograms
- [x] CC0 sample pipeline (Freesound search, hit slicer, hybrid foley layers)
- [x] Game-rhythm A/B previews
- [x] Intent checks: pitch direction, true peak, loop seams, set loudness; loop points in the WAV
- [ ] More recipes approved by ear (explosion, laser, magic, footsteps per surface)
- [x] OGG export, Godot `AudioStreamRandomizer` files, Unity and Howler playback snippets, console/mobile loudness targets
- [x] Production workflow: batch render, note names and keys, `lead` layers for pitch checks on stacked sounds, `expect.allow` for intentional WARNs
- [x] Built-in review page to collect ear verdicts and compare rounds A/B
- [x] Material sounds (modal synthesis: wood, metal, glass...) and `doctor --ref` to match an example sound
- [x] Analyse an example sound and fit patches to it (`match.py`: struck objects and whooshes)
- [ ] Optional AI backends for realistic sounds (ElevenLabs SFX v3, Stable Audio 3)
- [x] [Web demo page](https://ghazagg.github.io/Game-Sound-Effect-for-Claude/): every recipe playable with its spectrogram and patch, the doctor loop step by step, seamless loops and mutate variants (rebuild its data with `python docs/build_site.py`)

## Contributing

Recipes improve when people listen to them.

- **Tried a recipe in your game?** Open an [issue](https://github.com/GhazaGG/Game-Sound-Effect-for-Claude/issues) saying what sounded off ("coin too shrill", "hit has no weight"), plus your engine and style.
- **Made a sound you're proud of?** Share the patch JSON in [Discussions](https://github.com/GhazaGG/Game-Sound-Effect-for-Claude/discussions). The best ones become recipes.
- **Code changes:** run `python tests/test_recipes.py` before a PR.

If game-sfx saved your game from raw beeps, a ⭐ helps other devs find it.

MIT licensed. Sounds you make with it are yours.
