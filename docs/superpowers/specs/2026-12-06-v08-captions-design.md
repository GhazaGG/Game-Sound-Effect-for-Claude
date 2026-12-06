# v0.8 sub-project 3: accessibility captions

Date: 2026-12-06 · Branch: `v0.8/recipe-fixes`

## Goal

Deaf and hard-of-hearing players need text for important sounds. Each patch can carry a caption, and `sfx.py` can write all of them to one file the game loads.

## Facts from the guidelines

Sources: [XAG 104: Subtitles and captions](https://learn.microsoft.com/en-us/gaming/accessibility/xbox-accessibility-guidelines/104) and Game Accessibility Guidelines, [captions or visuals for significant background sounds](http://gameaccessibilityguidelines.com/provide-captions-or-visuals-for-significant-background-sounds/).

- A caption is text for a non-speech sound, such as "[dogs barking]" or "[knocking on door]".
- Caption sounds that matter and that the screen does not already show. The test: would removing the sound hurt the story, gameplay or atmosphere?
- Keep a line under about 40 characters, in mixed case.
- A direction can be shown with `<` or `>`.
- Players toggle captions apart from subtitles, and per kind of caption.
- Neither source gives a display time, so the tool gives none.

## Design

- Optional patch key `"caption": {"text": "coin chimes", "type": "gameplay"}`.
  - `type` is `gameplay`, `ui` or `ambient`, so the game can offer a toggle per kind. It defaults to `gameplay`.
  - Errors: an empty or missing `text`, `[` or `]` in `text` (the tool adds the brackets), an unknown `type`, an unknown key.
  - WARN: `text` over 40 characters, or written in all capitals.
- `sfx.py --captions` writes `captions.csv` in the output folder, with the columns `key,caption,type,duration_s,loop`.
  - `key` is the file base name: the patch name, or the UCS name under `--ucs`. Variants share one row.
  - `caption` is the text in brackets, e.g. `[coin chimes]`.
  - `duration_s` is the longest rendered file, rounded to 0.01 s. `loop` is `true` or `false`.
  - An existing file is merged: its other rows are kept and the row with the same key is replaced. Rows are sorted by key.
  - A patch without a caption gets no row, and a note says so.
- All 26 recipes get a caption: loops are `ambient`, `ui_*` are `ui`, the rest `gameplay`.
- SKILL.md explains when a sound needs a caption, how to write one (source and sound, short), that the game must offer a separate toggle, and that the game adds the direction at runtime.

## Out of scope

Caption display code for Unity or Godot, automatic direction arrows, and translation (the CSV can go to a localization tool).

## Tests

`tests/test_captions.py` covers validation, the CSV contents, merging into an existing CSV, UCS keys, variants sharing one row, a patch without a caption, and that every recipe has a valid caption with no warnings.
