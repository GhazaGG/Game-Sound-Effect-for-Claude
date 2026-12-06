# v0.8 sub-project 1: metal_drop and stream_loop v2

Date: 2026-12-06 · Branch: `v0.8/recipe-fixes`

## Goal

Raise `metal_drop` and `stream_loop` above the 7/10 they scored by ear. The work changes recipes only, with no synth code.

## Diagnosis

- **metal_drop**:
  - One mode at 880 Hz carries almost all the energy and the upper modes are weak, so it reads as a synth "ting".
  - The five strikes are nearly equally loud, and bounce 3 is louder than bounce 2.
  - There is no floor thump, so the object has no mass.
  - The user did not remember what was wrong, so this diagnosis comes from the spectrogram.
- **stream_loop**: the user heard it as too "bloopy" and cartoon-like, missing the hiss of flowing water, and flat or monotonous. The spectrogram agrees: a dense, even bed of bubble chirps with almost no broadband flow noise.

## Changes

**metal_drop v2**
- A custom `modes` list: the `metal_bar` ratios with stronger upper modes, plus a near-unison pair that beats like real metal.
- 6-7 strikes whose gaps shrink geometrically (×0.72), ending in a fast rattle. Strike levels fall steadily: about −4, −8, −11, −14, −17 dB.
- A short low thump (about 120 Hz) on the first impact for weight.
- `expect` (hits, duration, centroid) is updated to match.

**stream_loop v2**
- Flow: three band-passed noise layers (about 400 Hz, 1.2 kHz and 3 kHz), each with its own `gust` rate so the hiss keeps moving.
- Bubbles: about 60 a second, quieter, with a `gust` on their level so they arrive in clusters. The high chirps drop to about 20 a second.
- An 8 s seamless loop instead of 4 s.

## Process

1. Render 2-3 candidates per sound. Each must pass the doctor: no FAIL, and the loop seam OK.
2. Build a `review.py` page with the old version next to the candidates. The user scores each one 1-10 and pastes the results back.
3. Ship a candidate only if it scores above 7. Otherwise iterate, or fall back to CC0 samples (this needs a Freesound key).
4. When a candidate ships:
   - replace the recipe and `examples/<name>.wav`
   - update the SKILL.md and README rows
   - rerun `docs/build_site.py`
   - run `tests/test_recipes.py` and `tests/test_site.py`

## Out of scope

Synth code changes, other recipes, and the remaining v0.8 sub-projects, which get their own specs.
