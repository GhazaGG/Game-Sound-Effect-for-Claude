# Website redesign: lab notebook

Date: 2026-12-06 · Branch: `site/redesign`

## Goal

Rebuild `index.html` (the GitHub Pages demo page) so that a visitor understands what game-sfx does within one scroll, hears far more of it, and is asked to star the repo at the moments it has earned it. The look must be clean and specific to this project, not the generic dark-gradient AI landing page it is now.

## Visual direction: lab notebook (option A)

- Light paper background (`#f6f4ee`), near-black ink (`#1a1a1a`), one muted accent (a red-brown such as `#b0402a`) used only for FAIL marks and the "new" tag.
- Headings in a serif (Georgia stack), body in the system sans, every number, file name and label in monospace.
- Sharp corners, 1px ink rules between sections, no shadows, glows or gradients, no emoji.
- Spectrograms are presented as captioned figures ("Fig. 2b · coin_cartoon, iteration 4"), and doctor numbers in plain tables.
- Sections are numbered (§1 to §7) like a paper.
- It must still work at 360px wide, keep visible focus rings, and respect `prefers-reduced-motion`.

## Page structure

1. **Nav**: `game-sfx · v0.7.0` on the left. Links to Recipes, How it works and Install, plus a ★ Star button, on the right.
2. **Hero**: headline "An AI can't hear. game-sfx lets it measure.", one paragraph on the problem, the install box with a copy button, and three facts (recipe count, pure Python stdlib, works offline).
3. **§1 Same request, two results**: naive beep vs coin_cartoon. Each side has a figure, a player and a doctor table (FAIL vs PASS).
4. **§2 The doctor loop** (new): one coin sound from iteration 1 to 4 in a horizontal stepper. Each step shows a spectrogram, a player, the doctor table with changed rows highlighted, one sentence on what was changed, and a small JSON diff. It is labelled honestly as a reconstruction of the steps, with every step rendered and checked by the real scripts. A star CTA follows.
5. **§3 Recipes** (all of them): a table with play, name, style, length, LUFS and description, and style filter chips. Clicking a row expands it to show the spectrogram PNG and the JSON patch with a copy button.
6. **§4 Seamless loops** (new): the loop recipes (rain, wind, fire, stream, horse_gallop_cartoon, horse_gallop) play continuously. A "hear the seam" button plays the last 1 s followed by the first 1 s, and the waveform marks the wrap point.
7. **§5 Variants** (new): two buttons. "One sound ×8" repeats a single file, and "8 variants" plays the `--mutate` variants in random order, never the same one twice in a row. A strip of variant spectrograms sits underneath.
8. **§6 How it works**: a text flow line (ask → patch JSON → render → doctor → fix → WAV / OGG / Godot .tres) and five capabilities in one line each: synth, CC0 foley, textures, effects, mutate.
9. **§7 Install + CTA**: the two commands, an example prompt, the engines, and a star button showing a live count from the GitHub API, which falls back to no number if the request fails.
10. **Footer**: MIT, Source, Share a patch, Report a sound.

## Assets: `docs/build_site.py`

A stdlib Python script, run by hand, that regenerates everything the page reads:

- `docs/demo/png/<name>.png`: a spectrogram per recipe and for naive_beep, through the same code path as `sfx.py --png`.
- `docs/demo/walkthrough/iter{1..4}.json`: hand-written patches committed to the repo (inputs, not outputs). The script renders each one to `docs/demo/walkthrough/iter{N}.wav` plus its PNG. Iteration 4 is coin_cartoon.
- `docs/demo/variants/coin_cartoon_{01..08}.wav` plus PNGs, through `sfx.py --variants 8 --mutate` with a fixed seed.
- `docs/demo/data.json`: per sound, the name, style, loop flag, description (from the recipe), duration and the doctor metrics and issues (from `doctor.analyze`, imported rather than parsed from text), plus the JSON patch text, the walkthrough steps and the variant list.

Recipe audio stays in `examples/` as today. The page's style and loop labels come from a small table inside the script, because the recipes do not record them.

`index.html` stays hand-written, in one file. It fetches `docs/demo/data.json` once and builds §1 to §5 from it.

## Page behaviour

- Waveforms are drawn from 120 peak values per sound that `build_site.py` stores in `data.json`. Audio is fetched only when a sound is first played, so loading the page downloads no WAV files.
- Only one sound plays at a time. Loops use `audio.loop = true`.
- If `data.json` fails to load, the static text sections still render and the demo sections show a one-line notice with a link to the repo.
- Players are keyboard reachable. Seeking works with the arrow keys on the waveform as well as by click.

## Testing

- `python docs/build_site.py` runs clean and exits non-zero if any walkthrough step or recipe is missing.
- A check in `tests/` asserts that `data.json` lists every recipe in `skills/game-sfx/recipes/` and that every file it references exists.
- The page is checked in a browser at desktop and 360px widths: every player plays, loops loop, the seam button works, and the console is free of errors.

## Out of scope

A framework or build tool for the page, analytics, a newsletter, more languages, and new recipes.
