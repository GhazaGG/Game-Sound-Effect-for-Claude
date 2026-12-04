# Sound style: <game name>

Read this before making or changing any sound for this project. Every new sound should feel like it belongs to the same family as these.

## Identity
- **Game:** <one line: genre, what the player does>
- **Style:** <retro | cartoon | grounded> (<why: e.g. "chunky cartoon sprites, bright palette">)
- **Mood:** <e.g. cheerful, cozy, frantic, eerie>
- **Engine:** <Godot 4 / Unity / Phaser / ...> (audio folder: `<path>`)

## Palette
- **Sources:** <e.g. sine + FM bells, wood partials, spring vibrato; no square buzz>
- **Materials in the world:** <e.g. hooves on dirt road, wooden crates, leather bags, coins>
- **Music key / tempo:** <e.g. C major pentatonic, 120 BPM>. Set `"key": "<this key>"` in every patch (`"C major pentatonic"`, `"Am"`): `sfx.py` then WARNs about any held note more than 30 cents off the scale, so the whole pack stays in tune with the music. Write notes as names (`"E6"`, `"F#5"`) instead of Hz. If there is no music yet, write "unknown" here and leave `key` out of the patches (`"unknown"` is not a valid key).
- **Space:** <e.g. small room reverb mix 0.1, decay 0.3-0.5; outdoor = drier>

## Loudness ladder (master.lufs)
| Tier | LUFS | Sounds |
|---|---|---|
| Hero | -14 | <big hits, level complete> |
| Gameplay | -16 | <pickups, jump> |
| Ambient / loops | -19 | <gallop, footsteps> |
| UI | -21 | <click, hover> |

## Sound list
| Name | Event in code | Status |
|---|---|---|
| <coin> | <Player.gd: collect()> | <done / todo / replace> |

## Decisions
<!-- one line per change and why, newest last -->
- <date> <sound>: <what changed and why>
