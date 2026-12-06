# v0.8 sub-project 4: Doppler pass-by and whoosh

Date: 2026-12-06 · Branch: `v0.8/recipe-fixes`

## Goal

Sounds that move past the listener: a car, a drone, a bullet, a swung sword.

- A whoosh needs no new code. Band-pass sweeps and envelopes already make one, and SKILL.md's table describes it, but no recipe uses it yet.
- A pass-by does need new code. A hand-drawn `freq` curve only bends tonal layers, so it cannot move noise, samples or plucks. The curve a real pass-by follows is also hard to write by hand.

## Design

- New layer key `"doppler": {"speed": 30, "distance": 5, "pass": 1.0}`:
  - `speed` is in m/s and `distance` is the closest distance in m.
  - `pass` is the second into the layer at which the source is closest.
  - The source moves in a straight line at that speed.
- The physics is a time-varying delay, applied to the finished layer after its envelope and gain:
  - Each output moment hears the source at its emission time τ: `t = τ + (r(τ) − distance) / 343`.
  - The travel time of the first sample is cut, because a game sound must start when it is triggered. The closest point is therefore heard `(r(0) − distance) / 343` s before `pass`.
  - The source is read with linear interpolation.
  - This gives the real pitch curve, f' = f·c / (c − v·cosθ): higher while the source approaches, lower after it passes.
  - The level follows `distance / r`, so it is 1 at the closest point.
  - Far sound turns dull through a one-pole lowpass whose cutoff falls with r: `min(20 kHz, 500 kHz·m / r)`. That is about 5 kHz at 100 m. It is a rough fit, not an air-absorption model.
  - It works on every layer type.
- Validation:
  - `speed` must be a number above 0 and below 343. `distance` must be above 0. `pass` must be 0 or more.
  - An unknown key is an error.
- `--mutate` nudges `speed` and `distance`, so variants pass at different speeds.
- New recipes, each checked by ear on a `review.py` page. One ships only if it scores above 7.
  - `whoosh_swing`: a sword or stick swing, built from existing curves.
  - `flyby_drone`: a buzzing drone that passes, using `doppler`.
  - Both get `ucs` and `caption` blocks.
- SKILL.md gets a `doppler` row, notes on choosing speed and distance (people walk at 1.5 m/s, cars move at 15-30 m/s, a race car at 80 m/s, a bullet at 300+ m/s), and table rows for the two recipes.

## Out of scope

Stereo panning (the output stays mono) and curved paths.

## Tests

`tests/test_doppler.py` covers:
- validation errors
- the pitch of a 440 Hz sine at 30 m/s and 5 m: about 481 Hz while approaching and about 405 Hz while receding, per the formula
- that the closest point is the loudest moment, at `pass`
- that a far source is quieter and duller than the closest point
- that the new recipes validate
