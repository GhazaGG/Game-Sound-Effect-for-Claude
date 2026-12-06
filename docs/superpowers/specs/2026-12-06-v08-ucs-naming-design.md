# v0.8 sub-project 2: UCS file naming

Date: 2026-12-06 · Branch: `v0.8/recipe-fixes`

## Goal

Sound libraries and tools such as Soundminer, Soundly and Reaper file sounds by the Universal Category System (UCS). `sfx.py` can now name its output that way.

## Facts from the official UCS release

Sources: universalcategorysystem.com, its Dropbox release folder, `UCS v8.2.1 Full List.xlsx` and `UCS Filenaming Convention.pdf`.

- UCS is "a public domain initiative" and v8.2.1 is the final list: 753 CatIDs.
- File name: `CatID(-UserCategory)_(VendorCategory-)FXName_CreatorID_SourceID(_UserData)`.
- `_` is used only between blocks.
- The CatID must not be altered from the list, and its case must be kept.
- FXName is preferably under 25 characters.

## Design

- `skills/game-sfx/ucs_catids.tsv` holds the official list: CatID, Category, SubCategory and Explanation. Claude searches it to pick a CatID.
- Patch key `"ucs": {"cat": "<CatID>", "fx": "<title>"}`.
  - An unknown CatID is an error, with a "did you mean" hint.
  - A CatID with the wrong case is an error that names the exact case.
  - An `fx` containing `_` or a character a file name cannot hold is an error.
  - An `fx` over 25 characters is a WARN.
- `sfx.py --ucs CREATOR:SOURCE` names files `CatID_FXName_CREATOR_SOURCE.wav`.
  - Variants are `..._01.wav`, using the UserData block, and the Godot `.tres` follows the new name.
  - Both parts are required, with no `_` in either. The user supplies them and Claude asks rather than guessing.
  - A patch without a `ucs` block is an error under `--ucs`.
- Without `--ucs`, nothing changes: game code loads sounds by the patch name.
- All 26 recipes get a `ucs` block, and every CatID is checked against the list.

## Out of scope

UCS metadata inside the WAV (BWF or iXML chunks), and the optional UserCategory and VendorCategory blocks.

## Tests

`tests/test_ucs.py` covers:
- the list size and markers
- validation: a good block, an unknown CatID, the wrong case, `_` in `fx`, a missing `fx`, an unknown key, a bad character, a long `fx`
- every recipe has a valid block
- file names for a one-shot and for variants
- the `.tres` paths
- errors for a bad `--ucs` and for a patch without a `ucs` block
- the default naming without `--ucs`
