# Match an example sound: analyse, then fit

Date: 2026-12-09 · Branch: `v0.8/match`

## Goal

"Make it like this." The user gives an example sound. The skill measures how the example is built and turns that into a draft patch. Then it tunes the patch's numbers until the render is close to the example.

Today SKILL.md's "Matching an example sound" is manual: render, read the `doctor --ref` line, edit, repeat. This automates both halves.

Scope of v1 is **struck objects (modes) and whooshes (swept band-passed noise)**: the families that are measurable and that the synth can actually make. Foley that the synth cannot make (footsteps, cloth, water) stays with samples.

The example is only read locally. Its audio is never stored in the repo, embedded in output, or used to train anything. The output is a new patch, not a copy (see "Licensing").

## What the research found (and what it changed)

Three research passes (DSP analysis methods, sound matching, how sound designers deconstruct SFX) set these rules:

1. **Measure what can be measured; search only the rest.** Spectral distances have flat plateaus and false minima along pitch, so frequency cannot be found by a search over a spectral loss (Turian & Henry 2020, arXiv:2012.04572; Hayes et al. 2023, arXiv:2210.14476; Hayes et al. DDSP review 2024). Pitch, mode frequencies, hit times and length are measured and locked.
2. **The LLM picks the structure, the optimizer tunes the numbers.** An optimizer started from an LLM's guess beat an LLM re-prompted to nudge numbers in 9 of 10 cases (InstructFX2FX, DAFx 2026, arXiv:2606.22005). Claude reads the analysis and writes 1-3 candidate patches; `fit` tunes them.
3. **Few parameters, one good start.** Fitting more than about 10 parameters pushed free ones to useless extremes, multi-start was 29% worse than one well-started run at a fixed budget, and 90% of the gain came in the first 10% of evaluations (Instrumental, arXiv:2603.15905).
4. **No optimizer is known to win at 100-400 evaluations**: CMA-ES and GA results disagree between studies with different budgets (Hagiwara 2022; Instrumental 2026). We benchmark on our own round trips and ship one.
5. **Verify with a metric you did not optimize**, so the optimizer cannot game the distance.
6. **Expect modest success outside the synth's own sounds.** The best published sound matcher matched closely in about 25% of DX7 cases (Yee-King 2018), and real recordings do worse than round trips in every paper. Short, percussive sounds go best (Synplant 2 reviews), which suits SFX.
7. **Struck objects are modal.** Cook's "parametric sampling": find the modes and their decays, the rest is excitation and residual. Our `modes` key already takes an explicit `[[ratio, gain_db, T60], ...]` list, so measured modes go into the patch as they are.
8. **Nobody explains.** Synplant Genopatch, MicroMusic and Serum resynthesis output opaque presets. A readable layered breakdown with confidences is the part no tool gives.

## Design

One new script, `skills/game-sfx/scripts/match.py`, stdlib only like the rest. It imports `doctor` (decoding, FFT, envelope stats, pitch track, 1/3-octave bands, ref distance, PNG) and `sfx` (validate, render, materials).

### Flow

```
match.py analyze example.wav [--png] [--json out.json]
  -> breakdown (text) + draft patch; --png: the doctor spectrogram (tracks are listed in the text)
Claude reads it, writes 1-3 candidate patches (e.g. metal_plate vs metal_bar)
match.py fit a.json [b.json ...] --ref example.wav [--budget 200] [--free a,b,c] [-o DIR]
  -> <name>_fit.json, distance history, check metric
review.py: example next to the fit -> the user's ear (ship at 7+)
```

### `analyze`

Every line carries a confidence (high / medium / low) and the evidence for it.

1. **Timeline.** Onsets from spectral flux, per 1/3-octave band, so a transient in a new band reads as a new layer. Hit times (ms) and the ratio between gaps; attack / body / tail phases.
2. **Tonal vs noise** per frame from spectral flatness: e.g. "noise 0-3 ms per hit, tonal 3-900 ms".
3. **Partial tracker** (the core for struck objects): FFT peaks refined by parabolic interpolation on dB magnitude, linked frame to frame by nearest frequency, tracks under 3 frames dropped. Per track: frequency, start level, T60 from a line fit to log magnitude. Output as a `modes` list `[[ratio, gain_db, T60], ...]` relative to the lowest strong track. The ratios are also compared with our own `MATERIALS` tables to name the closest material (how many ratios fall within 1-2%) and the decay constant `d = T60 * f / 6.91`. Two tracks a few Hz apart are reported as a beating pair.
4. **Noise layer** (the core for whooshes): per frame, the peak band and centroid of the smoothed spectrum become a few-point `cutoff` curve; the -3 dB width around the peak gives `q`; the shape of the plateau gives the filter type (low / band / high). The RMS envelope gives `env` (attack, hold, release, curve).
5. **Reverb**: Schroeder backward integration after the last onset, fitted with one and two slopes; reverb is reported only when the knee is clear (second slope at least 2x longer).
6. **Residual**: energy per band and time that the found layers do not explain, said plainly ("+6 dB at 80-200 Hz in 0-60 ms: a thump layer?").

Not in v1: FM, ring, drive, bitcrush, vibrato, doppler detection, ESPRIT, full HPSS. They are outside the struck/whoosh scope or unreliable per the research.

### `fit`

- **Free parameters** are addresses into the patch (`0.env.release`, `1.filters.0.q`, `1.filters.0.cutoff.2` for a curve point's value) with the scale `mutate_patch` already uses: log for frequencies, times, cutoffs, q; dB for gains; clamped 0..1 for hardness and similar. Defaults:
  - modes layer: `gain_db`, `strike.hardness`, `damping`
  - noise layer: `env.attack`, `env.hold`, `env.release`, `env.curve`, each `cutoff` point's value (not its time), `q`, `gain_db`
  - `master.reverb.mix` and `.decay` when the patch has a reverb
  - At most 10; above that the first 10 in this order are fitted and the rest named in the output. `--free` overrides the defaults.
- **Locked**: `freq`, mode ratios, `at`, hit times, duration, every non-number. The noise seed is fixed during a fit, so the same patch always gets the same distance.
- **Distance (optimized)**: the doctor's `ref_compare` distance (1/3-octave average spectrum gap, plus decay / attack / length / hit penalties) plus a new time-aligned term: 1/3-octave band levels in 20 ms frames from the first onset, level-matched, RMS dB gap. Averages cannot see motion (a whoosh that sweeps up and back has nearly the same average as one that only rises); this term can.
- **Check metric (reported, not optimized)**: log-spectral distance at three FFT sizes. If the distance fell but the check rose, `fit` warns.
- **Optimizer**: parameters normalized to [0,1]. Candidates are a diagonal CMA-ES (population 8, step 0.15) and Nelder-Mead. The round-trip benchmark below picks one; the other is deleted. With several candidate patches, successive halving: about 30 evaluations each, the best gets the rest. Stop at the budget (default 200) or after 40 evaluations without improvement.
- **Output**: `<name>_fit.json` with `expect.ref` / `expect.ref_distance` pinned (the existing `--ref` workflow), the description extended with "fit to <file>: distance A -> B"; a table per candidate (start and end distance, evaluations, the parameters that moved most); a time estimate printed before starting.

### Licensing

Analysing one file the user has, at run time, to write a new patch is what a designer does with a reference by ear (US 17 U.S.C. §114(b) protects the recorded sounds themselves, not an imitation). Some libraries forbid AI/ML training (Sonniss GDC bundle, BOOM Library): this is not training, but the output never contains or ships the example's audio, and SKILL.md tells the agent to prefer CC0 examples and to note the example's licence.

## Tests

- `tests/test_match.py`, runnable as `python tests/test_match.py`:
  - analysis on known signals: one mode at 700 Hz with T60 0.5 s is found within 1% / 15%; a `metal_bar` render is named metal_bar; a band-pass noise sweep 300 -> 2000 -> 500 Hz gives a cutoff curve within a factor 1.5 at each point; known hit times within 10 ms; a dry sound reports no reverb.
  - fit: a patch whose release and gain were moved away from a known target gets back to within the doctor's "close" distance (3) in its budget; locked parameters never change; the fixed seed gives the same distance twice.
- **Round-trip benchmark** (`tests/bench_match.py`, run by hand, not in CI): targets are `metal_drop`, `glass_clink`, `chest_knock_wood` and `whoosh_swing` mutated (`mutate_patch`, amount 0.3, 5 seeds each); the start is the analysis draft. Reported per family and optimizer: median final distance, share under 3, evaluations to reach 3, check metric. This picks the optimizer.
- **Real examples**: a handful of CC0 impacts and whooshes from Freesound, kept outside the repo, analysed and fitted; results reported, not asserted.
- **Ear check**: `review.py` page with each example next to its fit; the user scores, 7+ passes.

## Benchmark

`tests/bench_match.py`, 3 seeds per recipe, 150 renders, the start is analyze's draft with no hand-written structure. The
**floor** is the true patch rendered with fit's noise seed: noise alone keeps it above 0, so a fit is judged by its gap
to the floor. Distances are fit's (doctor ref distance + band term / 3); medians.

| recipe | floor | draft | after fit | within 1 of floor |
|---|---|---|---|---|
| whoosh_swing | 3.2 | 5.0 | 2.90 | 3/3, in about 12 renders |
| glass_clink | 1.8 | 3.8 | 3.41 | 1/3 |
| chest_knock_wood | 2.0 | 7.1 | 5.65 | 0/3: a boom and a board merged into one modes layer |
| metal_drop | 4.6 | 27 | 14.6 | 0/3: seven bounces at falling levels, `at` holds times only |

- **Optimizer:** Nelder-Mead and a diagonal CMA-ES tied on the struck objects (within 0.2); on whoosh_swing CMA-ES stalled
  (3.86, two runs stopped without a gain) and Nelder-Mead reached the floor. Nelder-Mead ships; CMA-ES was deleted.
- **What moved the numbers was analysis, not search:** the draft's modes first counted the strike's darkening twice
  (measured levels already hold it): fixing that took glass_clink's draft from 11 to 3.8.
- **Re-centring** a range when the best ends at its edge was neutral on round trips (within seed noise) and helped 3 of 5
  CC0 recordings a little; it stays.
- What is left on chest and metal_drop is structure (layers), the part Claude writes as candidates.

**CC0 recordings** (Freesound previews, kept outside the repo; two candidates each, written from the breakdown, 200
renders): doctor ref distance after fit: staff swing 3.6, wood knock 8.7 (with a body layer added from the residual),
whoosh 8.1, pan lid 10.7, glass tap 11.3 (its two hits split into two layers by level). As every sound-matching paper
found, real recordings match far worse than round trips; the struck/swept split, the 60 Hz floor and the re-centring
came from these five.

**Ear check** (the user, three rounds, review.py pages at -18 LUFS, example next to copy):
- Round 1: staff swing 10/10; glass, pan lid and wood "the same but pitched higher than the example"; whoosh "not high enough".
  Cause: the mode test read a track's frequency spread from its extremes (a quiet tail's wobble, one-bin jitter at low
  modes) and a "peaks within 40 ms of its start" rule; both threw away each impact's strongest, lowest mode (636 Hz,
  2258 Hz, 112 Hz). Fixed: spread over the loud frames, 3% or 1.5 bins, no per-track rise rule. Whoosh: air hiss added.
- Round 2: glass 10/10, pan lid 10/10, wood 8/10; whoosh 6/10 "too dry, pitch too low". Cause: the 10-parameter cap
  cut the air layer's gain and the reverb (both stayed at the draft's guess). Fixed: free parameters by priority.
  The breakdown then showed a steady 473 Hz whistle the draft never had.
- Round 3: a candidate written from that (narrow band-pass whistle, low whump, air, a quiet second whistle) 10/10; the same
  with more reverb, as asked, lost: the missing whistle was what sounded "dry". analyze now reports such a whistle.
- Doctor ref distance of the approved copies: glass 5.3, pan lid 6.7, wood 8.7, whoosh 7.4, staff 3.6: on real
  recordings, a copy the ear calls the same can sit well above the round-trip "close" of 3.

## Docs

SKILL.md: "Matching an example sound" becomes analyse -> candidates -> fit -> ear, with how to read the breakdown, when to write 2-3 candidates, and the limits (synth-only sounds, round trips beat real recordings).
