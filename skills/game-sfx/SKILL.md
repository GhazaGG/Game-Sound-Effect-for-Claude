---
name: game-sfx
description: Design and render game sound effects (coin, jump, hit, UI click, footsteps, hooves, explosions, lasers, magic...) as game-ready WAV files, from a synth or from CC0 recordings (Freesound), and audit existing sound files. Use whenever the user wants a sound effect, SFX, foley, audio feedback, or game audio, or says their game sounds are bad.
---

# Game SFX

You cannot hear. This skill replaces hearing with four things:
- **proven recipes**
- a **synth that makes the classic mistakes impossible** (clicks, aliasing, DC, clipping, silent tails)
- a **sample pipeline** for real-world sounds
- a **doctor** that measures the result and draws a spectrogram you can look at

The user's ears are the final judge, so always hand them something to listen to: a review page (`review.py`) for a set of sounds, a `preview.py` file for sounds in the game's rhythm.

Scripts live next to this file (Python 3.8+):

| Script | Job | Needs |
|---|---|---|
| `scripts/sfx.py` | Render JSON patches (one, or a whole folder with globs): synth layers, sample layers, or both | stdlib (WAV samples at any rate are resampled to 44.1 kHz by a windowed-sinc, the same on every machine); ffmpeg only for OGG/MP3 sample layers |
| `scripts/doctor.py` | Check any sound file (level, true peak, pitch direction, hits, loop seam, set loudness) and draw a spectrogram | stdlib reads PCM and float WAV (16/24/32-bit, any rate); ffmpeg for OGG, MP3 |
| `scripts/freesound.py` | Search CC0 recordings, find ones that sound like a good find, download | `FREESOUND_API_KEY` |
| `scripts/slice.py` | Cut clean single hits out of a recording | stdlib for WAV (any rate, resampled to 44.1 kHz by a windowed-sinc, the same on every machine); ffmpeg for OGG, MP3 sources |
| `scripts/preview.py` | Lay sounds out as the game plays them (gallop, walk, sequence), optionally old vs new | stdlib for WAV (any rate); ffmpeg for OGG, MP3 inputs |
| `scripts/review.py` | One self-contained HTML page to listen to and judge every sound (Keep/Redo, score, ★ Best, notes, Copy results), every review round side by side | stdlib; ffmpeg to embed OGG |
| `scripts/match.py` | Match an example sound: `analyze` explains how it is built (hits, modes and material, noise band sweep, envelope, reverb, what is left) and writes a draft patch; `fit` tunes candidate patches toward it | stdlib; ffmpeg for OGG, MP3 examples |

## Step 0: know the project (before the first sound)

Generic sounds come from not knowing the game. Before designing anything, look for `sfx/SOUND_STYLE.md` in the project.

**If it exists, read it and follow it.** It is the project's sound bible, and every new sound must belong to that family.

**If it doesn't exist, build it.** Do this once per project and keep it short:

1. **Engine and audio folder.** Detect the engine from files in the project, then use its usual audio folder (or the one the project already uses):

   | File | Engine | Audio folder |
   |---|---|---|
   | `project.godot` | Godot | `audio/sfx/` |
   | `ProjectSettings/ProjectVersion.txt` | Unity | `Assets/Audio/SFX/`, or `Assets/Resources/Audio/` if code loads clips by name |
   | `*.uproject` | Unreal | `Content/Audio/SFX/` |
   | `package.json` with phaser/pixi/howler | Web | `public/assets/sfx/`, plus OGG |
   | `*.yyp` | GameMaker | `sounds/` |
   | `conf.lua` / `main.lua` | LÖVE | `assets/sfx/` |
   | `import pygame` | Pygame | `assets/sfx/` |
2. **Identity.** Read the README, design docs and store text. Glance at the sprites and art folder: they show the style better than prose does. Note the theme, mood, setting, world materials (wood, stone, metal, dirt, water, cloth, magic), and the music's key and tempo if there is music.
3. **Existing sounds.** Run the doctor over them: `doctor.py <audio folder>/*.wav --png-dir sfx/preview`. Keep what works. The good ones show what the project already sounds like.
4. **Missing sounds.** Grep the game code for gameplay events and for where sounds are already played. Look for jump, land, collect, pickup, coin, hit, hurt, damage, die, attack, shoot, click, button, open, close, win, lose, level, spawn, dash and step. Also look for the engine's play calls: `AudioStreamPlayer`, `PlayOneShot`, `this.sound.play`, `love.audio.play`, `pygame.mixer`. List the events that have no sound yet, ranked by how often the player triggers them.
5. **Write `sfx/SOUND_STYLE.md`** from [templates/SOUND_STYLE.md](templates/SOUND_STYLE.md). Fill in everything you found, ask only about what you couldn't find (usually just the style, in one question), and show the user the sound list before generating it.

Layout in the user's project:

```
sfx/SOUND_STYLE.md        sound bible: style, palette, materials, loudness, decisions
sfx/patches/<name>.json   one patch per sound (the editable source)
<audio folder>/<name>.wav rendered output that the game loads
```

## Changing a sound later

When the user says something like "the coin is too shrill" or "the jump needs more bounce":

1. Open `sfx/patches/<name>.json`.
2. Translate the words into parameters with the table below. Change only what the words point at, and check the patch's `description` still says what the sound is.
3. Re-render to the **same file name**, so the game's references keep working.
4. Add one line to Decisions in `SOUND_STYLE.md` (e.g. "coin: lowered a 4th, players found it shrill"), so future sounds don't repeat the mistake.

### Words → parameters

Proven in review rounds by ear:

| User says | What worked |
|---|---|
| shrill / piercing / too high | Lower 2-4 semitones or an octave, -2 to -3 LUFS, low-pass 6-8 kHz |
| thin / not thick enough | Add a triangle an octave below at -5 to -8 dB; don't change the melody itself |
| fake / out of tune | FM ratio 2 with a low index (0.8-1.5) instead of ratio 3 or 1.4; keep every note in the scale (`key`) |
| "not high enough" after lowering it | Restore the original notes, keep the new softer timbre |
| "ends up" when it should fall | No chord change; one falling melodic line plus an octave |
| a low note is "only for harmony" | That layer -10 to -15 dB; the high melody stays the lead |
| weak | A driven sub layer or a longer body |
| cheap / generic | Another layer or partials, a small room, pitch that moves |
| too long | Shorter release, less reverb |
| "like X but more Y" / ★ Best on X | Start from X's patch (its waves, FM, partials, room) and change only Y |

**Rejected by ear** in earlier projects. Treat these as defaults from experience, not rules: the current user's ear overrides them.
- FM bells at ratio 3 or 1.4 high up (heard as fake and out of tune).
- Glints from random frequencies: use notes in the scale.
- A single note at G6 or above at -21 LUFS or louder.
- Error sounds built from a chord change: use one falling line.
- Fixing "thin" by lowering the melody: it is heard as "not high enough". Add a layer below instead.

## Synth or samples: choose before designing

**The synth cannot fake real physical foley.** Hooves, footsteps on real surfaces, cloth, water, creatures and voices all come out sounding like toys. Choose the engine by what the sound must be:

| Use the **synth** (`sfx.py`) | Use **samples** (`freesound.py` + `slice.py`) |
|---|---|
| UI, menus, stingers, jingles | Footsteps, hooves, impacts on real materials |
| Retro, chiptune and cartoon styles | Grounded or realistic styles |
| Magic, sci-fi, abstract feedback | Water, cloth, wood, foliage, weather, animals |

You can also go **hybrid**: a `"wave": "sample"` layer inside a synth patch plays a WAV. It can be pitched, filtered, enveloped and stacked with synth layers or other samples.

**Weather and water beds are the middle case**: rain, wind, a campfire or a stream heard as a steady loop under the game can come from the synth's texture layers (measured, awaiting an ear check). See [Textures](#textures-rain-wind-fire-water-synth-awaiting-ear-check).

### Struck objects: modes, partials or samples

| Use | When |
|---|---|
| `modes` | A thing that is hit and rings: knock on a wooden box, a dropped pan, a glass clink, a ceramic cup, a plastic crate. It should sound like its **material**. |
| `partials` | Cartoon and musical hits: a woodblock "tok", a bell "ding". You set each partial's fade by hand. |
| samples | Anything with texture or a messy contact: footsteps, hooves, debris, breaking glass, cloth. Modes give clean resonance, not grit. |

`modes` is a bank of resonators struck by a short pulse. The material sets the mode ratios and how fast each mode dies: higher modes die sooner, and how much sooner is what the ear reads as the material. Set `freq` to the fundamental.

| `modes` | Sounds like | Rings (T60 of a 600 Hz fundamental) |
|---|---|---|
| `metal_bar` | Bar, rod, pipe, tool, cutlery | 5.2 s, capped at 3 s (`damping` 2 still gives 2.6 s; use 2-4 for game hits) |
| `metal_plate` | Pot lid, pan, sheet, tray | 5.2 s, capped at 3 s |
| `glass` | Wine glass, bottle, window tap | 1.5 s |
| `ceramic` | Mug, plate, tile, pot | 0.5 s |
| `wood_bar` | Stick, plank, marimba-ish bar | 0.1 s |
| `wood_plate` | Box side, door, crate, table top | 0.1 s |
| `plastic` | Crate, toy, case: a dead "tock" | 0.03 s |

**Don't trust the doctor's pitch on `modes` layers**, and don't set `expect.pitch` or `lead` on them. Modes are inharmonic: the tracker locks onto whatever pair of modes looks like harmonics, and that changes as the high modes die. `wood_plate` (1, 1.47, 2.09) looks like harmonics 2, 3, 4 of half the fundamental, so a plain knock reads "rising +12 st"; two glasses read "falling". Judge modal sounds by decay, centroid and hits.

With a material, ring time scales with 1 / frequency: a lower `freq` or a bigger `size` rings longer, as real objects do. Your own `[[ratio, gain_db, t60_s]]` list keeps its T60s whatever the pitch. Ratios come from a list John Bower compiled for the Csound manual; glass and metal damping come from a material-perception study (metal extrapolated past its stimuli); the wood, ceramic and plastic damping values are hand-picked, and the ceramic and plastic ratios are borrowed (sources in `sfx.py`, `MATERIALS`).

### Textures: rain, wind, fire, water (synth, approved by ear)

Ambience textures are thousands of tiny events over a drifting noise floor, which a synth can build: a `grains` layer fires micro-events at random (Poisson) times, `gust` makes filters and levels drift, and `render.loop` makes the loop seamless. The four texture recipes are **measured, not yet approved by ear**: say so when you hand one over, and keep the sample path ready.

| Use a **texture recipe** | Use **samples** |
|---|---|
| A steady bed under gameplay: rain, wind, campfire, stream | A hero moment the player listens to: thunder, a roaring blaze, a waterfall close up |
| Retro, cartoon, stylized games; prototypes | Grounded games, once the user says the synth texture sounds fake |
| You need variants or a loop of any length cheaply | Cloth, footsteps in water, splashes, creatures (no texture recipe for those) |

| Recipe | What it is | Starts from |
|---|---|---|
| `rain_loop` | Broad noise wash (150 Hz-5 kHz) + 900 soft, very short noise drops a second (1.2-6 kHz) that merge into a patter + 4 low, quiet bubble plinks a second. Version 1 (300 sharp drops above 2 kHz, 25 chirps at 1-3 kHz a second) read as a glitch by ear: keep drops dense and soft, chirps rare and low | Audiokinetic's pure-synthesis rain, Farnell's spike rain, van den Doel bubbles |
| `wind_loop` | Noise band-passed at 800 Hz (q 1) whose cutoff and level gust together + a doorway whistle at 400 Hz (q 40) | Farnell, Designing Sound, Practical 18 |
| `fire_loop` | 6 soft crackles a second (20-30 ms noise bursts, 400 Hz-3.5 kHz) + 10 quiet spark clicks + hiss above 1 kHz wandering once a second + a driven low roar, closer to Farnell's roar-first mix (lapping 0.6, hiss 0.3, crackles 0.1). Loud, bright crackles read as error ticks by ear | Farnell's fire (SuperCollider port) |
| `stream_loop` | Flow hiss first: three band-passed noise layers (400 Hz, 1.2 kHz, 3 kHz) on their own gusts + 35 quiet bubble chirps a second at 500-2500 Hz, clustered by a gust on their level, + 20 small ones at 2-4.5 kHz; 8 s loop. Version 1 (170 dense chirps a second over a quiet wash) scored 1/10 by ear, too bloopy and flat; dense raw chirps read as cartoon, so keep bubbles sparse, quiet and under the hiss | Farnell's running water, van den Doel bubbles |

Texture keys (sources and the formulas in `sfx.py`, section "Textures"):

| Key | Meaning |
|---|---|
| `grains` | Replaces `wave`: micro-events at random times. `rate` events per second, at most 2000 (a number, or `[[t, value], ...]` for a one-shot that builds or dies away; keep it constant in a loop, or the seam jumps in density). `shape`: `click` (one sample; the layer's `filters` colour it: sparks, ticks), `noise` (white-noise burst fading linearly over `length`: crackles, drops on a hard surface), `ping` (decaying sine at `freq`, T60 = `length`: drips), `chirp` (a bubble: sine at `freq` rising as it rings, decay from the bubble's physics, or a faster one that still dies out by `length` if that is shorter: water, drops in puddles). `freq` (Hz, default [800, 2000]) and `length` (s, default 0.02) take a number or `[lo, hi]`, picked per event (log-uniform). `gain_db` (default 6): each event lands up to that many dB quieter. `rise` (default 0.1, the value van den Doel's listeners preferred): how far a chirp climbs (its start is lowered if needed so the whole sweep stays under 19.8 kHz). The layer's `env`, `filters`, `drive`, `gain_db`, `at` and `jitter` work as usual; `freq`, `wave`, `fm`, `partials`, `modes` are errors on it. |
| `gust` | On any layer: slow random drift shared by its filters and level. `rate` (Hz, default 0.3): how often it heads somewhere new (wind 0.5, fire hiss 1). `cutoff`: octaves of total swing around every filter's cutoff. `gain_db`: the level moves between that many dB down and full. Layers with the same gust `rate` in one patch move together (one wind drives the body and the whistle); give a layer another rate to move it on its own. |
| `render.loop` | `true` or a crossfade in seconds, with a fixed `duration`. Renders duration + crossfade and folds the tail over the head with an equal-power crossfade, so noise and grains loop with no click and no level dip. A steady tone or hum (a drone under the wind) must fit the loop in whole periods: it is then crossfaded linearly, with no swell; otherwise it beats or cancels at the seam (a tone half a period off cancels almost to silence in the middle of the crossfade). `true` = min(0.5 s, duration / 4). Anything past duration + crossfade is cut. Without it, a loop wraps its tails onto the start as before (right for gallops; a noise bed longer than the loop would double up). |

Rules for textures:
- **Make every continuous layer last at least duration + crossfade**: `"env": {"hold": <duration + 0.6>}`. A shorter bed fades in from silence across the crossfade, and `sfx.py` WARNs (`WARN render.loop`).
- **Place one-shot events after the crossfade** (`at` later than its length): a thunder clap or a log pop inside the first crossfade seconds is faded down with the head (at 0.1 s of a 0.4 s crossfade, about 8 dB quieter).
- **No `expect.hits`** on textures: the count depends on the seed. Set `centroid`, `lufs` and `duration`, and check them over `--variants 8`.
- Loops sit at -18 to -20 LUFS. Watch `harsh`: flat white noise between 300 Hz and 5 kHz puts half its energy in 2-5 kHz; darken the bed (low-pass 2 kHz) and keep the bright detail in the sparse events.
- Read the spectrogram: drops and crackles are thin vertical lines, bubble chirps short rising strokes, gusts slow swells in the top strip.

```json
{
  "name": "drizzle_loop",
  "duration": 4,
  "render": {"loop": true},
  "layers": [
    {"wave": "noise", "env": {"hold": 4.6}, "filters": [{"type": "lowpass", "cutoff": 2000}],
     "gust": {"rate": 0.3, "cutoff": 0.5, "gain_db": 4}},
    {"grains": {"rate": 80, "shape": "noise", "length": [0.005, 0.015], "gain_db": 12},
     "env": {"hold": 4.6}, "filters": [{"type": "highpass", "cutoff": 2000}, {"type": "lowpass", "cutoff": 8000}]}
  ],
  "master": {"lufs": -20},
  "expect": {"duration": [3.9, 4.1], "lufs": [-21, -19]}
}
```

### The foley pattern (proven by ear)

**One shared impact + a recorded surface texture + a small room.** In a real project, raw single-recording cuts sounded like six different horses. This layered version is the one the user approved, so start every footstep or hoof set from [recipes/hoof_dirt_foley.json](recipes/hoof_dirt_foley.json):

1. **Impact layer.** The same hard hits (e.g. hooves or shoes on stone) for every surface, so it's the same creature everywhere. Muffle it on soft ground: low-pass about 3.5 kHz for dirt, about 2.5 kHz for water and snow, 1.8 kHz for grass and mud. Keep it bright on stone.
2. **Texture layer.** A slice of the surface itself: grit, grass, squelch, splash, crunch.
3. **Room.** `reverb` mix 0.04-0.06, decay 0.3. This glues the two layers into one event.
4. **Variants.** Give `file` a list of 4 cuts per layer. `--variants 4` then pairs cut *i* of each layer, so every variant is a different real footfall.

### Sample workflow

1. **Search for CC0 sounds only**, so there are no license questions:
   `python <skill>/scripts/freesound.py search "horse hooves gravel"`
   - Needs `FREESOUND_API_KEY`. The key is free: https://freesound.org/apiv2/apply. Ask the user to set it; never ask them to paste it into chat.
   - The search ANDs every word, so start broad ("hooves", "horse trot") and narrow afterwards.
   - Prefer high rating × downloads, and titles that name the exact surface.
   - `--single` keeps recordings of one event (easy to slice). `--dry` drops reverberant ones, whose room would repeat on every hit.
   - **Found one good recording? Ask for more like it** instead of guessing keywords: `freesound.py similar <id>` ranks CC0 sounds by how close they sound (Freesound's LAION-CLAP space). Four similar recordings give four believable variants.
2. **Download**: `python <skill>/scripts/freesound.py get <id> <id> -o sfx/sources`. This saves the HQ previews and appends to `sfx/sources/CREDITS.md`.
3. **List the hits** in each recording: `python <skill>/scripts/slice.py sfx/sources/<file> --list`. Each hit is scored on:
   - `peak`: loudness relative to the loudest hit.
   - `clean`: dB above whatever comes before it. Above 25 dB means isolated, below 10 dB means overlapping.
   - `decay`: dB it falls before the next hit.
4. **Pick and render**: `slice.py <files> -o <audio folder> --name hoof_Dirt --pick 0:29,0:18,... --png`. The slicer trims, fades, cuts the room tail at `--tail-db`, high-passes, and normalizes loudness with up to `--limit-db` of peak limiting. Four different real hits sound better than four pitch-shifted copies of one.
   For the foley pattern, slice into a working folder (`-o sfx/sources/hits`) and point the patch's `file` lists at those cuts.
5. **Save the commands** in `sfx/patches/<group>.sh`. The script is the editable source, so the whole set can be rebuilt or re-picked later.
6. **Preview by ear.** Lay the set out the way the game plays it, with the old version first if there is one:
   ```
   python <skill>/scripts/preview.py "<audio>/hoof_Dirt_*.wav" "<audio>/hoof_Rock_*.wav" \
     --before "<old>/hoof_Dirt_*.wav" "<old>/hoof_Rock_*.wav" --pattern gallop -o sfx/preview/hooves_ab.wav
   ```
   - Patterns: `gallop`, `canter`, `trot`, `walk`, and `seq` (one after another, for UI and pickups).
   - Give the user the file path and the printed timeline, and ask which parts work.
   - Their verdict outranks every metric.

Limits to tell the user about:
- Sharp clicks measure 2-4 dB quieter in LUFS than they sound, so match those by ear.
- A surface with no recording needs a hybrid patch.
- You cannot hear the result: never call a sound good before the user has listened to it.

## Workflow

1. **Classify** the request into a category from the table below. Take the style from `SOUND_STYLE.md`; if there isn't one, do Step 0 first. **Then choose synth or samples** (see above). Real-world foley goes down the sample path; the synth would make it sound like a toy.
2. **Start from a recipe** in `recipes/` that matches the style. Copy it to `sfx/patches/<name>.json` and edit it for the game's materials and palette. Otherwise write a patch using the category table. `sfx.py` rejects unknown keys, so a typo fails loudly instead of being ignored.
3. **Render with a picture** into a preview folder while you iterate:
   `python <skill>/scripts/sfx.py sfx/patches/<name>.json -o sfx/preview --png`
   Once it's right, render the final version (without `--png`) with `-o <audio folder>` (plus `--ogg` / `--target console` / `--godot` as the platform needs, see Delivery). `sfx/preview/` is scratch space, so suggest adding it to `.gitignore`.
   A whole pack at once: `sfx.py "sfx/patches/**/*.json" -o <audio folder> [--mirror-dirs] [--only coin,jump]`. Quote the glob (`**` works on Windows too). It prints the doctor report per file, then one summary line per sound (variants, LUFS, pitch, OK/WARN/FAIL) and a total; it exits 1 if anything FAILs or a patch doesn't load, but carries on with the rest. `--mirror-dirs` keeps each patch's sub-folder under `-o` (relative to the glob's fixed folder, `sfx/patches` above); `--only a,b` filters by patch name or file name and fails on a name that matched nothing. Pass globs, not bare folders; two patches writing the same file is an error.
4. **Read the doctor report and open the PNG.** Fix every FAIL/WARN. Check the numbers and the picture match intent: the `pitch` line moves the right way, `hits` is the number of events you meant, the attack is short for impacts, the tail dies out.
5. **Iterate** 1-3 times, changing one thing at a time. Tell the user what you changed and why in sound terms ("lowered the thump to 60 Hz for more weight").
6. **Let the user listen.** Build a review page from the rendered set and keep the round:
   ```
   python <skill>/scripts/review.py "<audio folder>/*.wav" --patches "sfx/patches/**/*.json" \
     --title "<game> SFX" --snapshot sfx/review
   ```
   - `--snapshot sfx/review` copies the files into `sfx/review/vN/` (the next free N) and writes `sfx/review/review.html` with every kept round side by side, latest first. Without it, `-o review.html` is a one-off page. With a `**` glob, files in sub-folders (e.g. `sfx.py --mirror-dirs` output) are named `folder/name` and keep their folder in the snapshot; the same name from two folders without `**` is an error.
   - The page is one file with the audio inside (data: URIs), so it needs no other files and no network. Tell the user to open it in Chrome, Edge or Firefox. It embeds WAV, or OGG Vorbis when the page would pass 20 MB and ffmpeg is there; OGG pages may stay silent in older Safari and on iPhone, so use `--wav` for a Safari user. `--ogg` / `--wav` force the format, `--png` adds a spectrogram per file. The script prints the page size.
   - Give the user the path. They play each sound (one at a time), press Keep or Redo, give an optional 1-10 score, ★ Best ("use this as the palette reference"), write notes guided by the "How to comment" block, then press **Copy results** and paste the text to you: one line per judged sound, e.g. `coin: keep 8/10 ★ (bright, love it)` / `jump: redo 4/10 (too thin at the end)`. Their choices are kept in the browser between visits.
   - Store the pasted text: write it to a UTF-8 file with your file tool (e.g. `sfx/review/results_vN.txt`) and run `review.py --record sfx/review vN sfx/review/results_vN.txt`. Don't pipe it through a shell: Windows PowerShell 5.1 can turn ★ into `?`. The verdicts land in `sfx/review/rounds.json`, each line verbatim, so the next page shows the user their own words next to the old version.
   - Map the words to parameters (Words → parameters, under "Changing a sound later"); the lowest scores first, Keep means don't touch, ★ Best is the timbre to borrow for the redos. Re-render to the **same names**.
   - Before the next snapshot, write one line per changed sound into `rounds.json` under the round you are about to make (one past the highest `vN` folder), so the page shows what changed:
     ```json
     {"v2": {"verdicts": {"jump": {"line": "redo 4/10 (too thin at the end)", "verdict": "redo",
                                   "score": 4, "best": false, "notes": "too thin at the end"}}},
      "v3": {"changes": {"jump": "added a triangle an octave below at -6 dB, melody unchanged"}}}
     ```
     `changes` is `{sound name: one line}`; leave `verdicts` to `--record`. Then snapshot again (the command above). `review.py --rounds sfx/review` rebuilds the page from the kept rounds alone, e.g. after editing `changes`.
   - For sounds heard in a rhythm (footsteps, gallops, sequences), also make a `preview.py` file.
7. **Variants** for anything heard often (footsteps, hits, pickups): `--variants 4` (or `"render": {"variants": 4}` in the patch, so a batch needs no manifest) writes `name_01..04.wav` with pitch/gain variation from the patch's `vary`. Then check they sit together: `doctor.py <out>/name_*.wav --set` flags any variant more than 1.5 dB off the others, which players hear as one step being louder. Play them at random in the game, never the same one twice in a row.
8. **Wire it up** in the engine (see Delivery) and keep the patch JSON in the repo so the sound can be tweaked later.

Audit sounds the user already has: `python <skill>/scripts/doctor.py assets/sfx/*.wav --png-dir sfx/preview`.

## Patch format

```json
{
  "name": "coin",
  "duration": null,
  "layers": [
    {
      "wave": "square",
      "duty": 0.5,
      "freq": [[0, 988], [0.06, 988], [0.06, 1319]],
      "detune_cents": 0,
      "env": {"attack": 0.001, "hold": 0.06, "release": 0.22, "curve": 2.5},
      "filters": [{"type": "lowpass", "cutoff": 9000, "q": 0.707}],
      "drive": 0,
      "gain_db": 0,
      "at": [0],
      "jitter": {"time": 0, "pitch": 0, "gain_db": 0}
    }
  ],
  "key": "C major pentatonic",
  "render": {"variants": 0},
  "master": {"lufs": -16, "peak_db": -1, "highpass": 150},
  "vary": {"pitch": 1, "gain_db": 1},
  "expect": {"pitch": "rising", "duration": [0.2, 0.4], "centroid": [1500, 6000]}
}
```

| Field | Meaning |
|---|---|
| `name` | The output file name: `<name>.wav`, or `<name>_01.wav`... with variants (default: the patch file's name). No `/ \ : * ? " < >` or `\|`, no control characters, and not a Windows device name (`con`, `prn`, `aux`, `nul`, `com1`-`com9`, `lpt1`-`lpt9`). |
| `wave` | `sine` (pure, thin alone), `triangle` (soft), `square` (+`duty`, chiptune), `saw` (buzzy), `noise` (white; shape it with filters), `pluck` (a Karplus-Strong string, see `pluck` below), `sample` (a recording, see `file`) |
| `file`, `start`, `length` | Sample layers only. `file` is a path relative to the patch, or a **list** of paths: variant *i* uses entry *i* (round-robin). `start` and `length` crop it, in seconds. The pitch of a sample is its playback rate (linear interpolation), so higher also means shorter. Without `env`, the whole sample plays with 1 ms / 10 ms fades. |
| `freq`, `cutoff` | A number, or `[[t, value], ...]` breakpoints in seconds from the layer start. Sweeps are exponential. Two points with the same `t` make an instant step (arpeggios). `freq` (not `cutoff`) also takes note names: `"C6"`, `"F#5"`, `"Bb4"`, `"A4"` = 440 Hz, mixable with Hz in one breakpoint list. |
| `caption` | `{"text": "<what is heard>", "type": "gameplay\|ui\|ambient"}` for accessibility captions (see Delivery). `text` without brackets (the file adds them); WARN over 40 characters or in capitals. `type` defaults to `gameplay`. Every recipe carries one. |
| `ucs` | `{"cat": "<CatID>", "fx": "<title>"}` for UCS file names (see Delivery). `cat` must be a CatID from `ucs_catids.tsv` (the official UCS v8.2.1 list, exact case; a typo fails with "did you mean"). `fx`: a short title, no `_`, preferably under 25 characters (WARN above). Every recipe carries one. |
| `key` | `"<tonic> <scale>"`: `major`, `minor`, `major pentatonic`, `minor pentatonic`, `chromatic`. Short forms: `"C pentatonic"` = major pentatonic, `"Am"` = A minor, `"F#m pentatonic"`. Copy it from `SOUND_STYLE.md` into every patch: `sfx.py` WARNs for each held `freq` note (a scalar, a repeated breakpoint value, or a step target; not sweep ends, partials or fm; a `modes` layer counts as holding `freq` / `size`) more than 30 cents from the scale (held = 20 ms or more, counting the last point to the layer's end). It also WARNs when `vary.pitch` is above 0.3 st, because variants would drift off the scale. |
| `render` | `{"variants": N}`: how many variants to write (N >= 0). An explicit `--variants` on the command line overrides it. |
| `env` | `attack` (min 0.5 ms), `hold` at full level, `release` to exactly zero. `curve` 1 = linear fade, 2-3 = percussive. Layer length = attack + hold + release. |
| `filters` | Applied in order. `lowpass` / `highpass` / `bandpass`; `q` 0.7 = gentle, 4-8 = resonant ring. Bandpass is unity gain at the center. |
| `detune_cents` | Two slightly detuned copies. 5-15 makes it thick instead of thin. |
| `drive` | tanh saturation. 0.5-2 adds warmth and loudness to low thumps. |
| `fm` | `{"ratio": 3, "index": [[0, 2.5], [0.4, 0.3]]}` (sine only). Integer ratio = glassy/bell; 1.4 or 3.5 = metallic/gong. A falling index gives a "bling" that mellows. |
| `partials` | `[[ratio, gain_db, release_scale], ...]` stacks copies of the layer at frequency ratios. Wood/xylophone `[[1,0,1],[2.76,-8,0.5],[5.4,-16,0.3]]`. Bell `[[1,0,1],[2.4,-4,0.8],[5.95,-10,0.5]]`. Rich tone `[[1,0,1],[2,-10,0.6],[3,-18,0.4]]`. |
| `modes` | A material (`wood_bar`, `wood_plate`, `metal_bar`, `metal_plate`, `glass`, `ceramic`, `plastic`) or your own `[[ratio, gain_db, t60_s], ...]` (t60 = seconds to fall 60 dB). Replaces `wave`; `freq` is the fundamental, one value (Hz or a note). Up to 32 modes. Modes at or above 19.8 kHz are dropped (all of them is an error). Every T60 (yours too) is capped at 3 s after `damping`. Default `env` only guards the ends: hold for 75% of the longest T60, then fade to zero; an `env` key you set replaces just that key. |
| `strike` | `{"hardness": 0-1, "position": 0-1}`. Hardness sets the strike pulse from 5 ms (felt mallet, knuckle: dark) to 0.2 ms (metal on metal: bright, a little contact noise); default 0.5. Position (between 0 and 1, not the ends) weights mode *k* by \|sin(π·k·position)\| (exact for a bar, rough for plates and cups): 0.5 = middle, fewer even modes; near 0 = edge, brighter. Default: all modes equal. |
| `size` | Scales the object: 2 = twice as big = one octave down (and a material rings longer). Default 1. `sfx.py` WARNs when `freq` / `size` is below 30 Hz. |
| `damping` | Divides every T60: 2 = stops twice as fast (a hand on it, a soft floor), 0.5 = rings twice as long, still capped at 3 s. Default 1. |
| `vibrato` | `{"rate": 16, "depth": semitones or breakpoints}`. 5-7 Hz = singing. 12-20 Hz with a decaying depth = spring "boing". |
| `gain_db` | Layer balance. The master is normalized afterwards, so only the differences between layers matter. |
| `at` | Start times. A list fires the layer repeatedly (footsteps, gallops, rolls). |
| `jitter` | Per-hit humanizing: ±seconds, ±semitones, ±dB. Layers firing at the same `at` time share the same draw, so stacked layers move together. |
| `lead` | `true` on the melody layer(s). The doctor tracks pitch on those layers rendered alone, so a louder body or pad under the melody can't decide the direction. Set it whenever the patch stacks notes. Only `sfx.py` can use it: `doctor.py` on the exported WAV tracks the mix, so a re-audit can read differently. |
| `duration` | Fixed length in seconds, for loops. Leave it null for one-shots: the tail is trimmed at -60 dB. |
| `grains`, `gust`, `render.loop` | Texture keys: random micro-events, slow filter and level drift, crossfaded seamless loops. See [Textures](#textures-rain-wind-fire-water-synth-awaiting-ear-check). |
| `master` | Final high-pass (Hz, default 20), loudness target (`lufs`), peak ceiling (`peak_db`, default -1) and `limit_db` (default 6). With `lufs` the sound is set to the target (louder sounds are turned down), but raised at most `limit_db` past the gain that puts its peak on the ceiling; that extra is limited, so no peak passes `peak_db`. A sharp transient that still can't reach the target lands quieter (peak-bound): set `expect.lufs` to what it renders. Without `lufs`, the peak is normalized to `peak_db`. `reverb`: `{"mix": 0.1, "decay": 0.4}` adds a small room (`decay`, the RT60 in seconds, is required). Loops wrap their reverb tail seamlessly. |
| `vary` | Variant spread: ±semitones for the whole sound, and up to -dB. Only used with `--variants`. |
| `expect` | What the doctor enforces as FAIL. `pitch`: `rising`, `falling` or `steady` (the net move, ±1 semitone). Ranges `[lo, hi]` for any metric: `duration`, `centroid`, `lufs`, `mmax`, `true_peak_db`, `attack_ms`, `decay_ms`, `hits`, `lead_ms`, `tail_ms`. Always set `pitch` when the sound has a direction, so a wrong sweep can't pass; a chord or stacked notes reads `polyphonic` and isn't checked, so mark the melody `lead`. `allow`: WARNs that are the design, e.g. `["harsh"]` for a bright glint (ids below). |

## Effects, pluck and mutate (v0.7)

Cheap DSP blocks for lo-fi, robot, sci-fi and plucked-string sounds, and `--mutate` for packs of related sounds. All are per layer, all keys are validated like the rest (typos get "did you mean").

**Order inside a layer:** oscillator (or sample, modes, pluck) -> `shape` -> `ring` -> `crush` -> `filters` -> `drive` -> envelope and `gain_db`. The effects come before the filters on purpose: a folder, ring modulator or crusher adds high harmonics and aliasing, and your `lowpass` is what tames them. On a `partials` layer each partial is processed on its own, the same as `drive` and `filters`.

| Key | Meaning |
|---|---|
| `crush` | `{"bits": 1-16, "rate": Hz}`. Bitcrusher plus sample-rate reducer for retro and lo-fi. `bits` quantizes to 2^bits - 1 evenly spaced levels from -peak to +peak, relative to the layer's own peak (4 = gritty, 8 = mild; 1 bit is the sign, a square wave); `rate` (100 to 44100) holds each value for 44100 / rate samples (11025 = 4 samples, 8000 = very crunchy). **Aliasing is the point**: nothing band-limits the hold, so it folds back as inharmonic grit, and the doctor's `harsh` or `air` WARN will often fire; say so in `expect.allow` and the description, or lowpass the layer to soften it. Silence stays silent and the layer still ends at zero, so there are no clicks. On a **decaying** source the quantizer is also a gate: once the layer falls below about one level (roughly -6 dB per bit under its own peak, so -24 dB at 4 bits) it goes silent, which shortens a ring-out; use more bits or a sustaining layer if the tail matters. |
| `ring` | `{"freq": Hz, note or [[t, Hz], ...], "mix": 0-1}`. Ring modulation: a tone at f and a carrier at c become two sidebands at f - c and f + c, with nothing left at f (at `mix` 1). Inharmonic, so robot, sci-fi, metallic; a low carrier (50-150 Hz) buzzes, a high one (1-2 kHz) sounds like a bell. The carrier follows pitch variation like a cutoff does, and on a `partials` layer each partial's carrier is scaled by that partial's ratio too (so the carrier-to-note relationship is the same on every partial; for a fixed carrier put the `ring` on a layer without `partials`). `mix` 0.5-0.7 keeps part of the note, which also keeps the doctor's pitch tracker working (at `mix` 1 it reads the sidebands as a chord: put `lead` on an unmodulated layer). Default `mix` 1. |
| `doppler` | `{"speed": m/s, "distance": m, "pass": s}`: the layer moves past the listener in a straight line, closest (`distance`) at `pass` seconds into the layer. Applied after the envelope, so it works on every layer type (noise, samples, plucks too). Physical: each output moment hears the source when it left it, so the pitch follows f·c/(c − v·cosθ) (30 m/s ≈ +1.6 st approaching, −1.4 st receding), the level follows distance/r (1 at the closest point), and far sound is dulled (lowpass ≈ 5 kHz at 100 m). The first sample's travel time is cut, so the sound starts when triggered and the closest point is heard (r(0) − distance)/343 s before `pass`. Give every layer of a moving object the same `doppler`. Speeds: walking 1.5, a car 15-30, a race car 80, a bullet 300+ (below 343). A small `distance` (0.3-1 m) makes the bend sudden (a swing past the ear); a large one makes it slow (a plane overhead). `--mutate` nudges speed and distance. |
| `shape` | `{"type": "fold" or "hard" or "asym", "amount": 0+}`. Waveshaper, beyond the plain tanh of `drive`. The layer is scaled to +-(1 + amount) of its own peak and bent: `fold` = triangle wavefolder (the peak folds back instead of clipping: bright, metallic, FM-like, odd harmonics); `hard` = clip at +-1 (a corner, so harsher than `drive` at the same amount); `asym` = tanh on the positive half, half-height tanh on the negative (even harmonics: warm to fuzzy). The output is scaled back to the input's peak, so `gain_db` means what it did, and DC (asymmetric curves make it) is removed by a one-pole blocker of about 7 Hz, which is also why a very low layer (under ~100 Hz) loses a little and a long flat-topped clip droops slightly. Default `amount` 1; 3+ is extreme. `drive` is still the right tool for warmth. |
| `wave: "pluck"` | Karplus-Strong string (a plucked guitar, harp, kalimba-like tick). `freq` is one pitch (Hz or note name, 30 to 8000, no sweep). Settings in `pluck`: `decay` (seconds for the fundamental to fall 60 dB, default 0.6, 0.02-5), `brightness` (0-1, default 0.5: how much of the high end survives each trip round the string; 0 is the classic soft KS, 1 keeps the noise burst's brightness; it is a **minimum**: a high note asked to ring long is eased brighter just enough to do so, since a very dark string above ~2 kHz cannot ring for a second), `position` (0-0.5, default 0 = off: where the string is plucked, as a fraction of its length; 0.5 removes the even harmonics, hollow; small values sound thin and nasal). The default `env` only guards the ends (hold 70% of `decay`, fade the last 30%), the string decays by itself; an `env` key you set replaces just that key. The tuning uses a fractional delay, measured within 1 cent from C3 to C7, so notes stay in `key`. No `fm`, `vibrato`, `detune_cents`, `duty`. |

```json
{
  "name": "pluck_demo",
  "layers": [
    {"wave": "pluck", "freq": "G4", "pluck": {"decay": 0.8, "brightness": 0.4, "position": 0.2}},
    {"wave": "saw", "freq": "G4", "env": {"attack": 0.002, "release": 0.12},
     "ring": {"freq": 90, "mix": 0.5}, "shape": {"type": "asym", "amount": 2},
     "crush": {"bits": 5, "rate": 11025}, "filters": [{"type": "lowpass", "cutoff": 3000}], "gain_db": -12}
  ],
  "master": {"lufs": -20, "peak_db": -1}
}
```

### Mutate: a family of related sounds from one patch

`sfx.py patch.json --variants 8 --mutate 0.15` (or `"render": {"mutate": 0.15}` in the patch; the flag overrides it, `--mutate 0` switches it off). For each variant it nudges the patch's own numbers by up to +-15% before rendering, deterministically per seed (`--seed`), like ChipTone's Mutate. A footstep, hit or UI pack from one patch: eight sounds that are clearly cousins, none of them the same.

| | `vary` | `jitter` | `mutate` |
|---|---|---|---|
| What moves | the finished sound: pitch (+-semitones) and level (-dB) | each hit of a layer: time, pitch, level | the patch's numbers: freqs and sweep targets, cutoffs, q, envelope times and curve, fm index, vibrato, drive, detune, duty, partial and mode gains, size, damping, strike, pluck decay/brightness/position, crush `rate` (not `bits`), ring carrier and mix, shape `amount` (not `type`), layer gains, `at` times |
| Timbre changes | no | no | yes (brighter, longer, a different sweep) |
| Length changes | no | a little (hit times) | yes (envelope times) |
| Needs | `--variants` | `at` list | `--mutate` |

Use both: mutate for the character of each variant, `vary` for a last small pitch and level shift. Details that matter:

- **Scale.** Frequencies, times, cutoffs, q, rates and sizes are multiplied by a factor from 1 / (1 + amount) to (1 + amount) (0.15 = -13% to +15%, never negative). Gains move by up to amount x 12 dB (0.15 = 1.8 dB). 0-1 values (mix, hardness, position, brightness) move by up to amount x 0.5, and `duty` by up to amount x 0.4, clamped. Cutoffs stay between 20 Hz and 19.8 kHz, notes between 1 Hz and 19.8 kHz (pluck 30-8000). Envelopes still end at zero.
- **Related, not random.** Times share one patch-wide factor (60%) plus a per-value one. Frequencies (notes, sweep points, ring carriers) share one patch-wide factor (70%) plus a part that is a smooth function of the value's pitch class: the same value, or an octave of it, on another layer moves exactly with it (a `lead` stays on its note, stacked unison and octave layers stay unison and octave), and equal breakpoints inside a sweep stay equal (a held note does not turn into a glide). The intervals **between different notes can still move**, because sweep targets and other pitch classes mutate by their own part (up to about 140 cents at 0.15), so a melody keeps its direction and shape but not exact intervals; use a key (frequencies then stay) when they must hold. Equal values of other curves (cutoff, fm index) also stay equal. `at` times scale together for all layers (they stay in sync) and not at all in a loop (`duration`; a loop layer's own breakpoint times do scale).
- **Only variants.** A patch with no variants (a one-shot) is always rendered as written, `--mutate` or `render.mutate` or not (the flag then WARNs that it was ignored).
- **Never changed:** `wave`, the layer count, partial and mode ratios, fm ratio, sample files, `master`, `vary`, `expect`, `key`, `jitter`. A layer that would turn invalid (every mode above Nyquist) keeps its original values. **A patch with a `key` keeps every frequency as written** (notes, sweeps, ring carriers); everything else still mutates, so a keyed pack stays in key, and `sfx.py` still runs the key check on each mutated variant.
- **Pick the amount by ear and by doctor.** 0.05-0.1 = subtle (a pack that still sounds like one object), 0.15-0.25 = clearly different takes, 0.5+ = another sound. Your `expect` ranges and `key` still describe the original, so a large amount can fail them (a sweep that turns into a steady note, a note off the scale): widen `expect` for the rest. Read the doctor lines of all variants.
- **Keep a good one:** `--mutate-save` also writes each variant's patch as `<name>_01.json` beside `<name>_01.wav`. It is a normal one-shot patch (no `vary`, sample paths relative to the output folder), so you can edit it or add it to the project; its pitch and level can differ from the WAV by up to `vary.pitch` and `vary.gain_db`, since that random shift is not part of the patch. A round-robin sample list keeps only that variant's file. Noise, pluck excitation and `jitter` come from the seed, so render the saved patch with `--seed N` (N is in its `description`) to get the same take. `--mutate-save` refuses to overwrite a patch you passed in or another file of the same run (`hit.json --variants 2` would otherwise replace a neighbouring `hit_01.json`), and it needs variants.

```bash
# six cousins of the wood knock, with the patch of every one kept
python <skill>/scripts/sfx.py skills/game-sfx/recipes/chest_knock_wood.json -o sfx/knock --variants 6 --mutate 0.12 --mutate-save
```

## Rules that make SFX sound good

- **Layer it.** One oscillator sounds like a test tone. Build **transient** (0-30 ms, noise or click, high-passed above 1-2 kHz) + **body** (30-200 ms, tonal, 100-1000 Hz) + **tail** (filtered noise or a decaying tone) + an optional **sweetener** (sparkle, debris). Give each layer its own frequency lane.
- **Pitch should move.** Down for hits, lasers, hurt and death. Up for jumps, power-ups and confirms. Steps for coins and jingles. Static pitch only for UI ticks.
- **Short.** UI 15-80 ms. Pickups 150-400 ms. Impacts 100-300 ms. Only explosions, magic and jingles go past 0.5 s.
- **No mud.** High-pass UI and pickups at 150-300 Hz. Keep the sub (40-80 Hz) for impacts and explosions only.
- **Tame the top.** Low-pass bright square/saw/noise layers at 8-12 kHz. Too much 2-5 kHz energy is fatiguing when heard 500 times.
- **Loudness ladder** (`master.lufs`): hero impacts and explosions -12 to -14, pickups and jumps -16, footsteps and loops -18 to -20, UI -20 to -24. Peak is never above -1.

## Style

Each style uses one toolset. Use it for every sound in the game so they all feel related.

| Style | Sources | Character |
|---|---|---|
| **Retro / chiptune** | `square` (duty 0.125/0.25/0.5), `triangle`, `noise`; no reverb | Hard pitch steps, arpeggios, short decays |
| **Cartoon / casual** | `sine` + `fm` (bells, bling), `partials` (wood, xylophone, marimba), `vibrato` (boing, wobble), driven sine thumps; small `reverb` (mix 0.08-0.18) | Round, soft and bouncy. Pitch overshoot and settle. No harsh noise and no square buzz. |
| **Grounded / realistic** | **Recorded CC0 samples** in the foley pattern (impact + texture + room). Synth layers only as sweeteners (a sub thump, a filtered-noise tail) or for UI | Sounds like a material, not a synth. Procedural foley built from noise and sine thumps (hooves and footsteps, like the `horse_gallop` placeholder) was rejected by ear as toy-like, so don't ship it. The exception is a struck object: `modes` synthesis (`chest_knock_wood`, `metal_drop`, `glass_clink`) passed the ear test. Weather and water beds (`rain_loop`, `wind_loop`, `fire_loop`, `stream_loop`) are synth textures that measure right but have **not** had an ear check yet: offer them as beds, say so, and switch to samples if the user hears them as synthetic. |

## Category recipes

Starting points. Values are typical ranges; ✓ marks a tested recipe in `recipes/`, named `<sound>_<style>.json`.

| SFX | Recipe |
|---|---|
| Coin, retro ✓ | Square at 50% duty, two notes a 4th up (988→1319 Hz), 60 ms + 200 ms decay, plus a quiet octave sine |
| Coin, cartoon ✓ | FM bell (ratio 3, index 2.5→0.3) on B5→F#6, octave shimmer partials, a noise glint on the 2nd note, reverb 0.18 |
| Jump, retro ✓ | Square, 8 cents detune, 180→520 Hz over 180 ms, low-pass opening 2.5→6 kHz |
| Jump, cartoon ✓ | "Boing": sine with rich partials rising 220→540 Hz then settling to 480 Hz, a 16 Hz spring vibrato that decays, a soft band-passed air whoosh |
| Hit, synth placeholder (`hit`) | Noise snap (HP 2 kHz, 15 ms) + driven sine 160→55 Hz (150 ms) + band-pass noise 1200→400 Hz crunch. For a grounded game, replace it with recorded impacts. |
| Hoof / footstep, grounded ✓ (`hoof_dirt_foley`) | **The foley pattern**: shared CC0 hoof impact (HP 150, LP 3.5 kHz, -3 dB) + dirt texture cut, reverb 0.05, 4 paired variants. Asks -19 LUFS, but the peak ceiling holds it at about -21 (variants -20.7 to -23). Approved by ear. |
| Knock on wood ✓ (`chest_knock_wood`) | `wood_plate` modes at 300 Hz, hardness 0.6, + a box-cavity mode pair at 130 Hz (T60 0.12 s) + a 9 ms noise tick, -19 LUFS (a knock this sharp cannot reach -16 within the default 6 dB `limit_db`) |
| Metal drop ✓ (`metal_drop`) | Your own `modes` at 620 Hz: the `metal_bar` ratios with stronger upper modes (0 / -3 / -6 / -9 / -12 dB) and a near-unison pair at 1.004 that beats, T60 0.7 s for the fundamental. Struck 7 times, gaps shrinking ×0.72 from 0.22 s, levels 0 / -4 / -8 / -11 / -14 / -17 / -20 dB, each at another `position`; a noise tick on every strike; a soft short floor thump (sine 180→90 Hz in 40 ms, -14 dB); highpass 80, reverb 0.1. By ear: v1 (one dominant mode, 5 even strikes) scored 6/10 for lacking layers; a louder 130→55 Hz thump bothered; a 0.9 s ring with a strong beat read as glass, not metal |
| Glass clink ✓ (`glass_clink`) | Two `glass` layers at A5 and 886 Hz, the second at -12 dB: a gentle 6 Hz beat (make the second glass louder or further off in pitch and every beat reads as a hit), hardness 0.9 near the rim, + a 5 ms tick above 5 kHz, -21 LUFS (the same `limit_db` ceiling as the knock) |
| Hit, cartoon ✓ | "Bonk": driven sine 300→70 Hz + woodblock partials at 520 Hz + soft cloth slap, reverb 0.1 |
| UI click ✓ | Noise tick (HP 3 kHz, 6 ms) + triangle 2000→1700 Hz (25 ms), master HP 300 Hz, -20 LUFS |
| Horse gallop, synth placeholder (`horse_gallop`) | Rejected by ear as toy-like; use only as a stand-in. Loop of 4 strides at 0.42 s, footfalls at 0/0.07/0.16/0.22 s within each stride. Each hoof = click + band-pass noise "clop" (850 Hz, q 5) + sine thump 140→70 Hz + dirt noise. Accent the 4th footfall. Jitter ±8 ms, ±3 dB, ±0.8 st. |
| Horse gallop, cartoon ✓ | Coconut-shell "clip-clop": woodblock partials alternating 900/640 Hz on the same footfalls + hollow band-pass at 450 Hz (q 6) + a soft accent thump, reverb 0.12 |
| UI hover | Sine or triangle at 2-3 kHz, 20-40 ms, 6 dB below the click |
| UI confirm (`ui_confirm`, awaiting ear check) | Two rising notes (major 3rd or 5th), 60 + 120 ms, triangle or square |
| UI error / deny (`ui_error`, awaiting ear check) | Two falling notes, or a buzz at 150-250 Hz (square/saw), 200-300 ms |
| Laser, retro (`laser_retro`, awaiting ear check) | Saw or square, 1500→300 Hz over 100-250 ms + a 5 ms noise click |
| Explosion, retro (`explosion_retro`, awaiting ear check) | Noise with low-pass sweeping 3 kHz→200 Hz over 0.8-1.5 s, driven sub sine 60→35 Hz, noise crack at the start (HP 1 kHz, 30 ms), -12 LUFS |
| Coin, 8-bit lo-fi (`coin_8bit`, approved by ear) | `coin_retro`'s two notes (25% square B5 -> E6) through `crush` 5 bits / 12 kHz, + a triangle octave up at 4 bits; harsh allowed (aliasing is the sound) |
| Robot blip (`robot_blip`, approved by ear) | Saw E4 -> A4 with `ring` 120 Hz at 60% wet + a quiet clean triangle (the `lead`), low-passed at 3.5 kHz |
| Harp / pluck (`pluck_harp`, approved by ear) | Four `pluck` strings C5 E5 G5 C6, 70 ms apart, decay ~1 s, brightness 0.4, position 0.2, small room; no `expect.pitch` (the tracker misreads overlapping rings) |
| Sci-fi zap, folded (`zap_fold`, approved by ear) | Sine 800 -> 150 Hz through `shape` fold (amount 3) at -6 dB, low-passed at 2.2 kHz, over the same clean sine (the `lead`) + a 10 ms noise crack |
| Power-up, retro (`powerup_retro`, awaiting ear check) | Square or saw sweep 200→1200 Hz over 300-600 ms, or a fast rising arpeggio |
| Hurt / damage | Square 600→150 Hz over 150 ms + noise burst, a little drive |
| Death / game over | Square or triangle 600→60 Hz over 0.8-1.2 s, or a slow falling arpeggio |
| Level-up jingle | Major arpeggio C-E-G-C (523/659/784/1047 Hz), 90 ms per note, last note held 400 ms; layer square + triangle an octave up |
| Footstep | Heel hit + toe hit 30-50 ms later: noise LP 800-2000 Hz (by surface) + tiny thump at 100-150 Hz, 80-150 ms. 4-5 variants with jitter. |
| Whoosh / swing ✓ (`whoosh_swing`) | Noise band-pass with center 300→2000→500 Hz (q 1.5-3), envelope peaking 40-60% in, 150-400 ms. By ear: the single sweeping band scored 10/10; a `doppler` pass of a fixed band (8/10) and a two-band thin+body version (8/10) were good but less clean |
| Pass-by / flyby ✓ (`flyby_drone`) | Every layer through the same `doppler`. A quadcopter: four pulse rotors (duty 0.25) close together at 292-305 Hz, each with its own slow vibrato (0.5-0.8 Hz, 0.05 st) so they beat, lowpass 6 kHz; prop-wash noise band 3 kHz q 0.8 at -13 dB; a faint motor whine (sines at 1.19 and 2.38 kHz, -16/-22 dB); 20 m/s at 4 m. By ear: one detuned saw with vibrato read as weird or a UFO, rotors at 120-140 Hz as a motorbike, and a dull lowpass lacked the high whine |
| Magic / sparkle | 15-40 sine layers at 2-8 kHz, 20-40 ms each, `at` scattered over 0.6 s with jitter, plus a soft pad note |

## Reading the doctor

- **peak / LUFS**: the level. LUFS is perceived loudness; compare it against the loudness ladder above.
- **true**: true peak, the waveform's height between samples. Above -1 dBTP it clips once the file is encoded to OGG/MP3. `sfx.py` keeps its output under the ceiling; recordings and old files may not be.
- **max momentary**: the loudest 400 ms. For one-shots it is closer to how loud the sound hits than the whole-file LUFS.
- **attack / decay**: rise time (10% to 90%) and fall to 40 dB down, for the loudest event. Impacts and clicks attack in 0-5 ms; a 30 ms attack on a hit sounds soft.
- **hits**: how many separate events. A one-shot is 1. More than planned means a double trigger or a smeared transient; a gallop loop should show its footfalls. Limits to plan around:
  - Anything more than 30 dB under the loudest moment never counts: ghost notes and far bounces are invisible to `expect.hits`. A click out of near-silence does count.
  - Strikes under 25 ms apart merge (a flam reads 1); 25-30 ms apart can read 2.
  - A roll or footsteps count every strike only if each ring falls before the next: a ring dying 9 dB per 20 ms needs 30 ms between strikes, 4 dB per 20 ms needs 40 ms, 1 dB per 20 ms needs 200 ms. Rings that wobble as they fall (beating modes: bells, metal) need more: 40 ms apart can read 1.
  - A strike more than 15 dB under the one before, landing in its ring, can merge. A strike on a swell reads only if it jumps 6 dB.
  - Booms, slow swells, and tremolo or beating up to 6 dB deep read 1; deeper swings (or a tail that swells back) read a hit per swing.
  - Narrow band-passed noise reads many, the lower the more (120 Hz at Q 4: about 11 over 2 s). Don't set `expect.hits` on engine or wind rumbles.
- **pitch**: the net movement in semitones from the start to the end, with the frequencies. `untracked` means noise or a very short sound, which is normal for clicks, noise hits and foley. `polyphonic` means a chord or stacked notes with no single line to follow: `expect.pitch` is not checked (a WARN, never a FAIL), so mark the melody layer `"lead": true`. Chords shorter than about 0.1 s (UI stabs) are too short to detect as polyphonic and can read a large false move: give them a `lead` layer too. `(lead)` at the end means it was tracked on the lead layers alone.
- **allow**: `expect.allow` (or `doctor.py --allow harsh,flat`) lets WARNs through that are the design; the last line then reads `OK (allowed: harsh)`. FAILs can't be allowed. Ids: `peak` (peak or true peak over -1), `seam` (loop click), `clicks` (starts/ends off zero), `dc`, `silence` (leading silence, e.g. a swell), `tail` (silent tail), `flat` (crest < 6 dB, e.g. a slide whistle), `air` (> 16 kHz), `harsh` (2-5 kHz, e.g. a glint), `untracked` (expected a pitch, found none), `poly` (expected a pitch, found a chord), `ref` (too far from `expect.ref`, see Matching an example sound). Allow only what you meant; say why in the patch `description`.
- **loop seam** (loops only): how hard the wrap point jumps, compared with the file's own biggest steps. Above 2 the loop clicks on every repeat.
- **crest**: peak-to-RMS ratio. Below 6 dB the sound is flat or droning (no transient). Above 20 dB it is mostly a spike with weak body.
- **centroid**: the brightness centre of gravity. UI 1-4 kHz, pickups 1.5-5 kHz, impacts 150-1500 Hz, explosions below 800 Hz, gallops and footsteps 200-1500 Hz.
- **energy bands**: below 80 Hz is weight or rumble. 2-5 kHz above 50% is harsh. Above 16 kHz above 5% means aliasing or hiss.
- **PNG**: the top strip is the amplitude envelope, with white ticks every 100 ms. Below it is the spectrogram: log frequency from 50 Hz at the bottom to 22 kHz at the top, dotted lines at 100 Hz, 1 kHz and 10 kHz, brighter = louder. Things to look for:
  - Sweeps show up as diagonal lines.
  - Noise shows up as vertical smears.
  - A tonal sound shows its harmonics as stacked horizontal lines.

## Matching an example sound

When the user gives you a sound they like ("make it like this"), you can't hear it, but you can measure it. For **struck objects** (modes: wood, metal, glass, ceramic, plastic) and **whooshes** (swept band-passed noise), use `match.py`. You choose the structure; the script tunes the numbers. Research on synth sound matching found that pairing (an LLM's start + a numeric optimizer) beats either alone.

1. **Analyse.** `python <skill>/scripts/match.py analyze example.wav --json sfx/patches/<name>_draft.json --png`. Every line ends in a confidence:

   ```
   hits: 7 at 0, 220, 380, 495, 575, 635, 745 ms (gaps x0.87 each)  [high]
   tonal 9-212, 218-491 ... ms; noise none  [high]
   modes: 672.5 Hz x [1, 2.752, 5.414], T60 1.31, 1.92, 1.66 s, levels +0, -8, -19 dB  [high]
   closest material: metal_bar (3/3 ratios within 2%), d~513 vs 450  [medium]
   reverb: no separate room slope (tail T60 0.47 s) ...  [low]
   residual, draft vs example: draft lacks 63 Hz-200 Hz (up to 17 dB); draft lacks 3.2 kHz-8.1 kHz (up to 12 dB)  [low]
   ```
   - `[high]` lines are measured: pitch, mode ratios and decays, hit times. Keep them. Fit never moves them either: a spectral distance cannot find a pitch.
   - `closest material` names the `MATERIALS` table whose ratios and decay constant fit best. The draft keeps the measured `modes` list, which is closer than any table. Use the name to describe the sound, and to pick a table when you want a cleaner, more generic version.
   - `residual` is what the draft is missing. **This is where you add layers.** "lacks 63-200 Hz" on an impact is a floor thump (a low sine or modes layer, falling pitch); "lacks 3-8 kHz" is a contact tick or a brighter strike.
   - Very short ticks (about 1 ms) hide inside the analysis frames, so a struck object's draft always carries a quiet contact tick. Fit turns it down if the example has none.
   - `whistle: a steady tone at ~473 Hz ...` on a swept sound is a swung object's aeolian tone, and **the ear hears it as the whoosh's pitch**. The draft has only a noise band; write a candidate with a narrow band-pass noise layer (q 6-10) at that tone over that span, and let fit choose. Look in the spectrogram for the same tone again later and quieter (a second pass or a reflection): a quiet copy of the whistle layer with a later `at` covers it.
   - The PNG is the doctor's spectrogram of the example. Look at it before writing candidates.
2. **Write 1-3 candidates** from the draft when the structure is in doubt: metal_bar vs metal_plate, with or without a thump layer, with or without `master.reverb` (a wet impact hides its room: if the tail T60 is far longer than the material would ring, try one with `reverb.decay` = the tail T60). One candidate is fine when the breakdown is clear.
3. **Fit.** `python <skill>/scripts/match.py fit sfx/patches/<name>_*.json --ref example.wav -o sfx/patches` (default 200 renders; it prints a time estimate, usually 1-4 minutes). With several candidates each gets about 30 renders and the best continues. It writes `<name>_fit.json` with `expect.ref` and `ref_distance` already pinned, and prints which numbers moved most.
   - What it tunes by default (at most 10): strike hardness and damping of modes layers; a noise layer's envelope, filter cutoffs (each breakpoint's value, not its time) and q; layer gains relative to layer 0; reverb mix and decay; master highpass. `--free 0.env.release,1.gain_db` picks others.
   - It minimizes the doctor's ref distance plus a time-aligned band term (an average spectrum can't tell a whoosh that rises from one that rises and falls). It also reports a **check metric** it never optimizes. If the distance fell but the check rose, it WARNs: look at both spectrograms before trusting the fit.
4. **Listen.** Put the example next to the fit on a `review.py` page at equal loudness (both at -18 LUFS: a quiet example is otherwise hard to compare), named so the user can't mix them up (`name_A_EXAMPLE`, `name_B_COPY`). The user's ear decides; ship at 7+.

**What ear checks on CC0 examples taught** (five sounds, three rounds, all 8-10/10 in the end):
- "The copy is pitched higher" on an impact: the copy lost the example's strongest low mode. Check the `modes:` line's f0 against the example's loudest ring in the spectrogram.
- "Not high enough" / "too dry" / "pitch wrong" on a whoosh: look for a missing **whistle** before adding reverb. With the whistle in place the user preferred the drier fit over a wetter one.
- When the distance and the ear disagree, give the user both versions side by side rather than arguing for either.

**Limits.**
- It only matches what the synth can make. Foley with grit (footsteps, cloth, debris, water) belongs to the sample pipeline.
- Real recordings match worse than the synth's own renders. Every published sound matcher found the same.
- Levels that change from hit to hit (a bouncing object getting quieter) are not in the draft: `at` holds the times only. Split the hits into layers with their own `gain_db` if it matters.
- Don't chase 0. About 3 or less is close.

**Hand matching** still works for anything else, and for small changes after a fit:

1. Render a first version from the words, as usual.
2. `python <skill>/scripts/doctor.py out.wav --ref example.wav` (also `out_*.wav --ref example.wav`; add `--png` for the picture). The example can be WAV, OGG or MP3.
3. Read the `ref:` line, change the patch toward it, render again, repeat until the distance stops falling. Two or three rounds is normal; don't chase 0.
4. Once it is right, pin it in the patch: `"expect": {"ref": "refs/example.wav", "ref_distance": 4}` (path relative to the patch file; the batch summary then shows the distance). Over the limit it WARNs with id `ref` (`expect.allow` lets it through).

The `ref:` line lists up to 4 of the biggest differences, always as "the render is ... than the example", after both are scaled to the same level:

`ref: 14 dB darker above 8 kHz | 7 dB darker at 3-8 kHz | 3 hits vs 1 (2 too many) | decay 355 ms longer | distance 12.1`

- `N dB more / less <band>`: low end below 200 Hz, 200-800 Hz, 0.8-3 kHz. "More" means turn that band down (lower filter gains, lower the layer that lives there); "less" means add it.
- `N dB brighter / darker <3-8 kHz | above 8 kHz>`: darker means open the low-pass or add a high layer, brighter means close it.
- `decay N ms longer / shorter`, `attack ... slower / faster`, `0.2 s longer / shorter overall` (audible length): change `release`/`attack`/`duration`.
- `3 hits vs 1 (2 too many)` / `1 hit vs 3 (2 too few)`: the render has 3, the example 1 (or the reverse). `pitch rising vs steady`: the render's direction differs.
- `distance`: RMS dB gap over the 1/3-octave bands from 63 Hz (spectral shape; the level is matched by the median band gap, so a sub-bass layer or a different sample rate doesn't tilt every band) plus penalties for decay, attack, length, hit count and pitch direction (details in `ref_compare`). 0 is the same character, about 3 or less is close, 6 or more is far. `close match` means no single difference stands out. Bands too narrow for a short sound are skipped (a 60 ms burst is not judged below about 290 Hz). A distance of about 2-3 is just seed variation between two renderings of the same kind of noise (more for clicks under 20 ms and short-decay noise hits): don't chase it.
- `--png --ref` adds a strip on the right of the spectrogram: average spectrum of the render (orange) and the example (cyan) on the same log-frequency rows, so a gap in brightness or low end is visible.

It compares character (brightness, length, weight, hit count), not waveforms: a distance near 0 is a very similar sound, not a copy. Use a reference to match a feel, not to reproduce a copyrighted recording; prefer CC0 examples (`freesound.py` finds CC0 sounds). The example is only read locally and never sent anywhere.

**Licence of the example.** Analysing a file the user has, to write a new patch, is what a designer does with a reference by ear: the output is a recipe, never the example's audio. Never copy the example into the game's audio folder or into a patch as a sample layer. Some sound libraries forbid AI/ML training (Sonniss GDC bundle, BOOM Library). This is not training, but note the example's source and licence in the patch `description` so the user can check.

## Delivery

- Keep the defaults: WAV, 16-bit, 44.1 kHz, mono. Every engine imports it, and mono is right for anything positional. Stereo is only for UI and music stingers.
- **Godot**: import the WAV. Loops rendered by `sfx.py` (a patch with `duration`) carry loop points in a `smpl` chunk, and Godot's default loop mode "Detect From WAV" picks them up. Unreal reads them too. The doctor recognises such files as loops on its own; pass `--loop` for loops without one.
- **Unity**: use the WAV; Unity compresses it on import. Check "Loop" on the AudioSource. To load clips by name from code (`Resources.Load<AudioClip>("Audio/Hooves/hoof_Dirt_01")`), they must live under `Assets/Resources/`. Otherwise, assign them to serialized `AudioClip` fields. If you keep a synth fallback, make a project check fail when it is used, so a missing file can't silently ship the placeholder.
- **Unreal**: import the WAV directly.
- **Web / Phaser / Howler**: add `--ogg` to `sfx.py` / `slice.py` (needs ffmpeg; writes `<name>.ogg` next to each WAV, Vorbis q5), and an `.m4a` fallback for Safari (`ffmpeg -i x.wav -c:a aac -b:a 128k x.m4a`). Never use MP3 for loops (the encoder adds a gap). OGG has no loop points: set the engine's loop flag on import.
- **Platform loudness**: patch levels target mobile/PC (-18 LUFS ladder). `--target console` targets 6 LUFS lower (Sony ASWG-R001: -24 LUFS console; the limiter cap can make the measured gap smaller); `--target mobile` = unchanged. It shifts `master.lufs` and `expect.lufs`; a patch without `master.lufs` gets `master.peak_db` shifted instead.
- **Godot variant sets**: `sfx.py patch.json -o <inside the Godot project> --variants 4 --godot [--ogg]` also writes `<name>.tres`, an `AudioStreamRandomizer` (no-repeat random, `res://` paths found from the nearest `project.godot`; errors if there is none). Pitch/volume randomization stays 0 because the variants already differ. Use it as the stream on an `AudioStreamPlayer`. The `.tres` is regenerated on every run (a uid the editor added is dropped). With `--ogg` it points at the OGGs, but the WAVs are written too and Godot would import both, shipping the audio twice: delete the WAVs after checking (the `.tres` only needs the OGGs).
- **UCS file names** (sound libraries, Soundminer, Soundly, Reaper, a team that files sounds by category): `sfx.py patch.json -o <folder> --ucs CREATOR:SOURCE` names files `CatID_FXName_CreatorID_SourceID.wav` (variants `..._01.wav`, and the Godot `.tres` follows), from the patch's `ucs` block, as the [Universal Category System](https://universalcategorysystem.com/) asks: CreatorID = who made it (initials or studio), SourceID = the project or library. Ask the user for both, never guess; `--ucs` without both is an error, and so is a patch without a `ucs` block. To pick a CatID, search `ucs_catids.tsv` (CatID, Category, SubCategory, the list's own explanation): `grep -i "footstep" ucs_catids.tsv`. Without `--ucs` files keep the patch name, which is what game code usually loads by.
- **Captions** (deaf and hard-of-hearing players): `--captions` adds each patch's `caption` to `captions.csv` in the output folder (`key,caption,type,duration_s,loop`; `key` is the file base name, the UCS name under `--ucs`; variants share a row; other rows are kept). Write a caption for every sound that matters and that the screen does not already show: if removing the sound would hurt the story, gameplay or atmosphere, it needs one ([Game Accessibility Guidelines](http://gameaccessibilityguidelines.com/provide-captions-or-visuals-for-significant-background-sounds/)). Name the source and the sound, short and in mixed case: "metal tool clatters", "rain falling", not "SFX_03" or "METAL". Tell the user the game must let players toggle captions apart from subtitles, and each `type` apart, and that a direction (`< [footsteps]`) is added by the game at runtime, where it knows where the sound is ([XAG 104](https://learn.microsoft.com/en-us/gaming/accessibility/xbox-accessibility-guidelines/104)). The CSV can go straight to a localization tool.
- Trigger variants at random, never the same clip twice in a row. Optionally add ±1 semitone of random pitch at runtime on top:

```csharp
// Unity: save as VariantPlayer.cs, add to the AudioSource's object, assign clips, call Play()
using UnityEngine;

[RequireComponent(typeof(AudioSource))]
public class VariantPlayer : MonoBehaviour {
    public AudioClip[] clips; AudioSource src; int last = -1;
    void Awake() { src = GetComponent<AudioSource>(); }
    public void Play() {
        if (clips.Length == 0) return;
        int i = UnityEngine.Random.Range(0, clips.Length);
        if (i == last && clips.Length > 1) i = (i + 1 + UnityEngine.Random.Range(0, clips.Length - 1)) % clips.Length;
        last = i;
        src.PlayOneShot(clips[i]);
    }
}
```

```js
// Howler (Phaser: same idea with this.sound.add per key)
const sounds = ['hoof_01', 'hoof_02', 'hoof_03', 'hoof_04'].map(n => new Howl({ src: [`sfx/${n}.ogg`, `sfx/${n}.m4a`] }));
let last = -1;
function playVariant() {
  if (!sounds.length) return;
  let i;
  do { i = Math.floor(Math.random() * sounds.length); } while (i === last && sounds.length > 1);
  sounds[last = i].play();
}
```
