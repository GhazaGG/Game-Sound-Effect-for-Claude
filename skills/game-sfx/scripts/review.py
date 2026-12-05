#!/usr/bin/env python3
"""Write one self-contained HTML page where the user listens to every sound and judges it.

  python review.py "out/*.wav" [--patches "sfx/patches/**/*.json"] [--title "SFX review"] [-o review.html]
                   [--ogg | --wav] [--png]
  python review.py "out/*.wav" --snapshot sfx/review   # keep this render as sfx/review/vN, page shows every round
  python review.py --rounds sfx/review                 # rebuild the page from the kept rounds
  python review.py --record sfx/review v2 results.txt  # the user's pasted "Copy results" -> rounds.json ("-" = stdin)


Variants (name_01..N) are grouped under one sound. Audio is embedded as data: URIs, so the
page needs no other files and makes no network requests; open it in Chrome, Edge or Firefox. WAV is
embedded as is unless the page would pass 20 MB, then OGG Vorbis (needs ffmpeg); --ogg / --wav force it.
OGG pages may stay silent in older Safari and on iPhone: use --wav for Safari.
"""
import argparse
import base64
import glob
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import doctor  # noqa: E402

AUDIO = (".wav", ".ogg")
AUTO_OGG_BYTES = 20 * 1024 * 1024  # embedded WAV above this -> OGG (when ffmpeg is there)


def expand(patterns, quiet=False, base=None):
    """Globs (incl. **) and paths -> [(file, rel)], each file once; Windows shells do not expand globs.
    rel is the path below the glob's fixed folder ('/' separators): out/**/*.wav gives hoof/hoof_dirt_01.wav
    for out/hoof/hoof_dirt_01.wav, so sfx.py --mirror-dirs folders stay apart. A plain path's rel is its file name."""
    out = {}
    for pat in patterns:
        is_glob = glob.has_magic(pat) and not os.path.exists(pat)  # boss[1].wav is a file name
        hits = sorted(glob.glob(pat, recursive=True)) if is_glob else [pat]
        hits = [h for h in hits if os.path.isfile(h) and h.lower().endswith(AUDIO)]
        if not hits and not quiet:
            hint = ("\n  [ ] in a glob is a character set: write a literal [ as [[] (e.g. \"take[[]2]/*.wav\")"
                    if "[" in pat else "")
            sys.exit(f"no WAV/OGG file matches {pat!r}{hint}")
        fixed = base
        if fixed is None:
            fixed = pat if is_glob else os.path.dirname(pat)
            while is_glob and glob.has_magic(fixed):
                fixed = os.path.dirname(fixed)
        for h in hits:
            rel = os.path.relpath(os.path.abspath(h), os.path.abspath(fixed or ".")).replace(os.sep, "/")
            out.setdefault(os.path.normcase(os.path.abspath(h)), (h, rel))
    return sorted(out.values(), key=lambda t: t[1].lower())


def group(items):
    """[(file, rel)] (or plain paths) -> {sound name: [files]}. name_01..N become one sound, a WAV beats an
    OGG of the same name, and a sound in a sub-folder is named folder/name. Two files with one name is an error."""
    stems, clash, folded = {}, {}, {}
    for it in items:
        path, rel = (it, os.path.basename(it)) if isinstance(it, str) else it
        stem = os.path.splitext(rel)[0]
        stem = folded.setdefault(stem.lower(), stem)  # Coin and coin are one file on Windows/macOS disks
        old = stems.get(stem)
        if old and old.lower().endswith(".wav") == path.lower().endswith(".wav"):
            clash.setdefault(stem, [old]).append(path)
        elif not old or path.lower().endswith(".wav"):
            stems[stem] = path
    if clash:
        sys.exit("one sound name, several files (use a glob with ** over their common folder, e.g. \"out/**/*.wav\", "
                 "so each keeps its sub-folder in its name):\n" + "\n".join(f"  {n}: {', '.join(ps)}" for n, ps in clash.items()))
    groups = {}
    for stem in sorted(stems):
        folder, _, base = stem.rpartition("/")
        m = re.fullmatch(r"(.+)_(\d{2,3})", base)
        key = (folder + "/" if folder else "") + (m.group(1) if m else base)
        groups.setdefault(key, []).append((stem, stems[stem]))
    out = {}
    for name, members in groups.items():
        nums = [int(s.rsplit("_", 1)[1]) if s != name else None for s, _ in members]
        if nums != list(range(1, len(members) + 1)) or len(members) == 1:  # not a 01..N set: each file is its own sound
            out.update((s, [p]) for s, p in members)
        else:
            out[name] = [p for _, p in members]
    return dict(sorted(out.items()))


def descriptions(patterns):
    """Patch globs -> {patch name and file stem: description}."""
    out = {}
    for pat in patterns or ():
        for path in sorted(glob.glob(pat, recursive=True)):
            try:
                with open(path, encoding="utf-8") as f:
                    patch = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(patch, dict) and patch.get("description"):
                out[os.path.splitext(os.path.basename(path))[0]] = patch["description"]
                out[str(patch.get("name", ""))] = patch["description"]
    return out


def have_ffmpeg():
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def audio_uri(path, ogg):
    """data: URI for one file; WAV becomes OGG Vorbis (q5) when `ogg`."""
    data = None
    if ogg and path.lower().endswith(".wav"):
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-c:a", "libvorbis", "-q:a", "5", "-f", "ogg", "-"],
                           capture_output=True)
        if r.returncode == 0 and r.stdout:
            data, mime = r.stdout, "audio/ogg"
        else:
            print(f"WARN {path}: OGG encoding failed, embedded as WAV ({r.stderr.decode(errors='replace').strip()})")
    if data is None:
        with open(path, "rb") as f:
            data = f.read()
        mime = "audio/ogg" if path.lower().endswith(".ogg") else "audio/wav"
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def measure(path, png, cache=None):
    """Doctor one-liner (LUFS, pitch, length) and an optional spectrogram data URI.
    `cache` {path: [mtime_ns, size, line]} skips files measured before (kept rounds never change)."""
    st = os.stat(path)
    key = os.path.normcase(os.path.abspath(path))
    hit = (cache or {}).get(key)
    line = hit[2] if hit and hit[:2] == [st.st_mtime_ns, st.st_size] else None
    if line and not png:
        return line, None
    try:
        x, sr, _ = doctor.read_wav(path)
        m = {} if line else doctor.analyze(x, sr)[0]
    except Exception as ex:  # a file doctor cannot decode (OGG without ffmpeg, a broken header): AudioError or OSError
        print(f"WARN {path}: not measured ({ex})")
        return "not measured", None
    if line:
        pass
    elif "lufs" not in m:
        line = "silent"
    else:
        pitch = m.get("pitch")
        pitch = (f"pitch {pitch} {m['pitch_st']:+.1f} st" if m.get("pitch_st") is not None and pitch != "polyphonic"
                 else f"pitch {pitch or 'untracked'}")
        line = f"{m['lufs']:.1f} LUFS · {pitch} · {m['duration']:.2f} s"
    img = None
    if png:
        fd, tmp = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            doctor.write_png(x, sr, tmp, cols=300, wave_h=32, spec_h=110)
            with open(tmp, "rb") as f:
                img = "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")
        finally:
            os.remove(tmp)
    if cache is not None:
        cache[key] = [st.st_mtime_ns, st.st_size, line]
    return line, img


PNG_BYTES = 40 * 1024  # a 300x142 spectrogram, roughly


def choose_ogg(files, force_ogg, force_wav, pngs=0):
    wav_bytes = sum(os.path.getsize(f) for f in files) + pngs * PNG_BYTES
    want = force_ogg or (not force_wav and wav_bytes * 4 / 3 > AUTO_OGG_BYTES)
    if want and not have_ffmpeg():
        print("WARN ffmpeg not found (https://ffmpeg.org): embedding WAV, the page will be large")
        return False
    return want


def format_line(name, verdict="", score=None, best=False, notes=""):
    """One results line, as the page's Copy results writes it: coin: keep 8/10 ★ (bright, love it). '' if not judged."""
    notes = " ".join(str(notes or "").split())
    parts = [verdict] if verdict else []
    parts += [f"{score}/10"] if score else []
    parts += ["★"] if best else []
    parts += [f"({notes})"] if notes else []
    return f"{name}: {' '.join(parts)}" if parts else ""


def audio_hash(files):
    """Short hash of the audio bytes: saved verdicts on the page only come back for the exact same sound."""
    h = hashlib.sha1()
    for f in files:
        with open(f, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()[:12]


def e(text):
    return html.escape(str(text), quote=True)


def sound_card(sound, ogg, png, cache=None):
    """One card: players per variant and round, the doctor line, and the verdict controls."""
    name = sound["name"]
    cells = []
    for i, rnd in enumerate(sound["rounds"]):
        players = []
        for path in rnd["files"]:
            line, img = measure(path, png and i == 0, cache)  # spectrograms for the current round only
            stem = os.path.splitext(os.path.basename(path))[0]
            label = "" if len(rnd["files"]) == 1 else stem[len(name.rpartition("/")[2]):].lstrip("_") or stem
            players.append(
                f'<div class="var"><span class="vl">{e(label)}</span>'
                f'<audio controls preload="none" src="{audio_uri(path, ogg)}" aria-label="{e(stem)}"></audio>'
                f'<span class="doc">{e(line)}</span>'
                + (f'<img src="{img}" alt="spectrogram of {e(stem)}" loading="lazy">' if img else "") + "</div>")
        meta = ""
        if rnd.get("changes"):
            meta += f'<p class="chg"><b>Changed:</b> {e(rnd["changes"])}</p>'
        if rnd.get("verdict"):
            meta += f'<p class="said"><b>You said:</b> {e(rnd["verdict"])}</p>'
        head = ""
        if rnd.get("label"):
            head = f'<div class="rl">{e(rnd["label"])}{" · now" if i == 0 else ""}</div>'
        cells.append(f'<div class="round{" now" if i == 0 else ""}">{head}{"".join(players)}{meta}</div>')
    desc = f'<p class="desc">{e(sound["desc"])}</p>' if sound.get("desc") else ""
    score = "".join(f'<option value="{n}">{n}</option>' for n in range(10, 0, -1))
    return f"""<article class="card" data-name="{e(name)}" data-h="{audio_hash(sound['rounds'][0]['files'])}">
<header><h2>{e(name)}</h2><span class="tag">{len(sound['rounds'][0]['files'])} file{'s' * (len(sound['rounds'][0]['files']) != 1)}</span></header>
{desc}<div class="rounds">{''.join(cells)}</div>
<div class="judge" role="group" aria-label="verdict for {e(name)}">
<button type="button" class="v keep" data-v="keep" aria-pressed="false">Keep</button>
<button type="button" class="v redo" data-v="redo" aria-pressed="false">Redo</button>
<label class="sc">Score <select aria-label="score for {e(name)}"><option value="">–</option>{score}</select></label>
<button type="button" class="best" aria-pressed="false" title="use this as the palette reference">★ Best</button>
</div>
<label class="nl"><span>Notes</span><textarea rows="2" placeholder="what bothers you, and which way to change it"></textarea></label>
</article>"""


GUIDE = """<details id="guide" open><summary>How to comment (so the agent can change the right thing)</summary>
<p>Say <b>what bothers you</b> and <b>which way to change it</b>. Name the part if you can: the start, the end, the high note.</p>
<dl>
<dt>Pitch</dt><dd>too high · not high enough · too low</dd>
<dt>Body</dt><dd>thin · too thick, and which part: start, end, high note</dd>
<dt>Feel</dt><dd>out of tune · fake · piercing · empty · too loud</dd>
<dt>Length</dt><dd>too long · too short · fade not smooth</dd>
<dt>Compare</dt><dd>"v1 fit better" · "like coin but softer" · "like X but more Y"</dd>
<dt>Score 1-10</dt><dd>sets the order: the lowest scores get fixed first</dd>
<dt>★ Best</dt><dd>"use this as the palette reference": new and redone sounds borrow its timbre</dd>
</dl>
<p>Keep = done, don't touch. Redo = change it (the notes say how). A sound you don't judge is left out of the results.</p>
</details>"""


CSS = """
:root{color-scheme:dark;--bg:#0c0e12;--bg2:#12151b;--card:#161a22;--line:#242a35;--line2:#2f3744;
--fg:#eceef3;--mute:#98a2b3;--dim:#6b7585;--acc:#ff8a4c;--acc2:#ffb27d;--bad:#ff6b6b;--ok:#5ad19a;
--mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;--sans:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 var(--sans)}
.wrap{max-width:1100px;margin:0 auto;padding:20px 16px 60px}
:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
h1{font-size:1.6rem;letter-spacing:-.02em;margin:8px 0 4px}
h1 small{color:var(--acc);font:600 .9rem var(--mono);margin-left:8px}
.sub{color:var(--mute);margin:0 0 18px}
button,select,textarea{font:inherit;color:inherit}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px}
.grid.ab{grid-template-columns:repeat(auto-fill,minmax(min(100%,520px),1fr))}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px;display:flex;flex-direction:column;gap:10px;min-width:0}
.card.playing{border-color:var(--acc)}
.card header{display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.card h2{margin:0;font:600 1rem var(--mono);overflow-wrap:anywhere}
.tag{font:.7rem var(--mono);text-transform:uppercase;letter-spacing:.08em;color:var(--dim);white-space:nowrap}
.desc{margin:0;color:var(--mute);font-size:.88rem}
.rounds{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr));gap:10px}
.round{display:flex;flex-direction:column;gap:8px;min-width:0}
.round:not(.now){border-left:2px solid var(--line2);padding-left:10px;opacity:.9}
.rl{font:600 .75rem var(--mono);color:var(--acc);text-transform:uppercase;letter-spacing:.08em}
.round:not(.now) .rl{color:var(--dim)}
.var{display:grid;grid-template-columns:auto 1fr;gap:2px 8px;align-items:center}
.vl{font:.75rem var(--mono);color:var(--dim)}
.vl:empty{display:none}
.vl:empty+audio,.vl:empty~.doc,.vl:empty~img{grid-column:1/-1}
audio{width:100%;height:36px;min-width:0}
.doc{grid-column:2;font:.72rem var(--mono);color:var(--dim)}
.var img{grid-column:2;width:100%;border-radius:6px;background:#000}
.chg,.said{margin:0;font-size:.84rem;color:var(--mute)}
.said{color:var(--acc2)}
.chg b,.said b{color:var(--fg);font-weight:600}
.judge{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.judge button{background:none;border:1px solid var(--line2);border-radius:999px;padding:6px 14px;cursor:pointer;min-height:36px}
.judge button:hover{border-color:var(--mute)}
.keep[aria-pressed=true]{background:var(--ok);border-color:var(--ok);color:#06140d}
.redo[aria-pressed=true]{background:var(--bad);border-color:var(--bad);color:#1a0606}
.best[aria-pressed=true]{background:var(--acc);border-color:var(--acc);color:#16100b}
.sc{display:flex;gap:6px;align-items:center;color:var(--mute);font-size:.88rem}
select,textarea{background:var(--bg2);border:1px solid var(--line2);border-radius:8px;padding:5px 8px}
.nl{display:flex;flex-direction:column;gap:4px;font-size:.8rem;color:var(--dim)}
textarea{width:100%;resize:vertical;font-size:.9rem}
.bar{position:sticky;bottom:0;margin-top:16px;display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;
background:rgba(18,21,27,.96);border:1px solid var(--line2);border-radius:12px;padding:10px 12px}
#count{font:.85rem var(--mono);color:var(--mute)}
#copy{background:var(--acc);color:#16100b;border:0;border-radius:8px;padding:8px 16px;font-weight:600;cursor:pointer;min-height:38px}
#copy:hover{background:var(--acc2)}
#msg{font-size:.85rem;color:var(--mute)}
#out{flex-basis:100%;font:.85rem var(--mono)}
#guide{background:var(--bg2);border:1px solid var(--line);border-radius:12px;padding:10px 14px;margin:0 0 16px}
#guide summary{cursor:pointer;font-weight:600;color:var(--acc2)}
#guide p{margin:8px 0;color:var(--mute)}
#guide dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 14px;margin:8px 0}
#guide dt{font-weight:600}
#guide dd{margin:0;color:var(--mute)}
@media(max-width:520px){#guide dl{grid-template-columns:1fr}#guide dd{margin-bottom:6px}}
@media(max-width:520px){.grid{grid-template-columns:1fr}.wrap{padding:12px 10px 40px}}
"""

JS = r"""
(function(){
  // one sound at a time
  document.addEventListener('play', function(ev){
    document.querySelectorAll('audio').forEach(function(a){ if(a !== ev.target) a.pause(); });
    document.querySelectorAll('.card.playing').forEach(function(c){ c.classList.remove('playing'); });
    var c = ev.target.closest('.card'); if(c) c.classList.add('playing');
  }, true);
  document.addEventListener('pause', function(ev){
    var c = ev.target.closest && ev.target.closest('.card'); if(c) c.classList.remove('playing');
  }, true);
  document.querySelectorAll('.card').forEach(function(card){
    var v = card.querySelectorAll('.v'), best = card.querySelector('.best');
    v.forEach(function(b){ b.addEventListener('click', function(){
      var on = b.getAttribute('aria-pressed') !== 'true';
      v.forEach(function(o){ o.setAttribute('aria-pressed', 'false'); });
      b.setAttribute('aria-pressed', String(on)); changed();
    }); });
    best.addEventListener('click', function(){
      best.setAttribute('aria-pressed', String(best.getAttribute('aria-pressed') !== 'true')); changed();
    });
    card.querySelector('select').addEventListener('change', changed);
    card.querySelector('textarea').addEventListener('input', changed);
  });
  // the comment guide is open on the first visit only
  try {
    if(localStorage.getItem('game-sfx-review:guide-seen')) document.getElementById('guide').open = false;
    localStorage.setItem('game-sfx-review:guide-seen', '1');
  } catch(err) {}
  var main = document.querySelector('main');
  // per page file and round; each sound's state only returns while its audio is unchanged (data-h)
  var key = 'game-sfx-review:' + location.pathname + '|' + main.dataset.title + '|' + main.dataset.round;
  function read(card){
    var on = card.querySelector('.v[aria-pressed=true]');
    return {h: card.dataset.h, v: on ? on.dataset.v : '', s: card.querySelector('select').value,
            b: card.querySelector('.best').getAttribute('aria-pressed') === 'true',
            n: card.querySelector('textarea').value};
  }
  // same grammar as review.py format_line / parse_line
  function line(name, st){
    var n = st.n.replace(/\s+/g, ' ').trim(), parts = [];
    if(st.v) parts.push(st.v);
    if(st.s) parts.push(st.s + '/10');
    if(st.b) parts.push('★');
    if(n) parts.push('(' + n + ')');
    return parts.length ? name + ': ' + parts.join(' ') : '';
  }
  function results(){
    var out = ['# ' + main.dataset.title + (main.dataset.round ? ' · ' + main.dataset.round : '')];
    document.querySelectorAll('.card').forEach(function(c){ var l = line(c.dataset.name, read(c)); if(l) out.push(l); });
    return out.join('\n') + '\n';
  }
  function changed(){
    var all = {}, done = 0, cards = document.querySelectorAll('.card');
    cards.forEach(function(c){ var st = read(c); all[c.dataset.name] = st; if(line('x', st)) done++; });
    document.getElementById('count').textContent = done + ' of ' + cards.length + ' judged';
    try { localStorage.setItem(key, JSON.stringify(all)); } catch(err) {}
  }
  var saved = null;
  try { saved = JSON.parse(localStorage.getItem(key) || 'null'); } catch(err) {}
  if(saved) document.querySelectorAll('.card').forEach(function(c){
    var st = saved[c.dataset.name]; if(!st || st.h !== c.dataset.h) return;
    c.querySelectorAll('.v').forEach(function(b){ b.setAttribute('aria-pressed', String(b.dataset.v === st.v)); });
    c.querySelector('select').value = st.s || '';
    c.querySelector('.best').setAttribute('aria-pressed', String(!!st.b));
    c.querySelector('textarea').value = st.n || '';
  });
  changed();

  var out = document.getElementById('out'), msg = document.getElementById('msg');
  function shown(text){
    out.hidden = false; out.value = text; out.focus(); out.select();
    msg.textContent = 'Copy blocked here: the text is selected below, press Ctrl+C / Cmd+C.';
  }
  function legacy(text){
    var t = document.createElement('textarea'); t.value = text; t.setAttribute('readonly', '');
    t.style.position = 'fixed'; t.style.opacity = '0'; document.body.appendChild(t); t.select();
    var ok = false; try { ok = document.execCommand('copy'); } catch(err) {}
    document.body.removeChild(t); return ok;
  }
  document.getElementById('copy').addEventListener('click', function(){
    var text = results();
    function done(){ out.hidden = true; msg.textContent = 'Copied. Paste it to the agent.'; }
    function fallback(){ if(legacy(text)) done(); else shown(text); }
    try {
      if(navigator.clipboard && window.isSecureContext !== false) navigator.clipboard.writeText(text).then(done, fallback);
      else fallback();
    } catch(err) { fallback(); }
  });
})();
"""


def page(sounds, title, label, ogg, png, cache=None):
    cards = "\n".join(sound_card(s, ogg, png, cache) for s in sounds)
    ab = " ab" if any(len(s["rounds"]) > 1 for s in sounds) else ""  # rounds side by side need wider cards
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}{' · ' + e(label) if label else ''}</title><style>{CSS}</style></head>
<body><main class="wrap" data-title="{e(title)}" data-round="{e(label or '')}">
<h1>{e(title)}{f'<small>{e(label)}</small>' if label else ''}</h1>
<p class="sub">{len(sounds)} sound{'s' * (len(sounds) != 1)}. Listen to each one, judge it, then copy your results back to the agent.</p>
{GUIDE}
<div class="grid{ab}">
{cards}
</div>
<div class="bar"><span id="count" aria-live="polite"></span><button type="button" id="copy">Copy results</button>
<span id="msg" role="status"></span><textarea id="out" rows="8" hidden aria-label="results to copy"></textarea></div>
</main><script>{JS}</script></body></html>
"""


def build(sounds, title, label, out, force_ogg=False, force_wav=False, png=False, root=None):
    """Write the page; returns its size in bytes. With `root` (a rounds folder), doctor lines are cached
    in root/measure.json, so a rebuild only measures new or changed files."""
    files = [f for s in sounds for r in s["rounds"] for f in r["files"]]
    ogg = choose_ogg(files, force_ogg, force_wav, sum(len(s["rounds"][0]["files"]) for s in sounds) if png else 0)
    cache_path = root and os.path.join(root, "measure.json")
    cache = {}
    if cache_path and os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                saved = json.load(f)
        except ValueError:
            saved = {}
        # keys are stored relative to the rounds folder: no user paths in the file, and it survives a move
        cache = {os.path.normcase(os.path.abspath(os.path.join(root, k))): v
                 for k, v in (saved.items() if isinstance(saved, dict) else ())}
    text = page(sounds, title, label, ogg, png, cache if root else None)
    if cache_path:
        keep = {os.path.normcase(os.path.abspath(f)) for f in files}  # drop entries for deleted rounds
        rel = {os.path.relpath(k, os.path.abspath(root)).replace(os.sep, "/"): v for k, v in cache.items() if k in keep}
        with open(cache_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rel, f, ensure_ascii=False)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    size = os.path.getsize(out)
    print(f"{out}  {len(sounds)} sounds, {len(files)} files, audio as {'OGG' if ogg else 'WAV'}, {size / 1024 / 1024:.1f} MB"
          + ("\n  note: OGG plays in Chrome, Edge and Firefox; older Safari and iPhone need --wav" if ogg else ""))
    return size


def round_dirs(root):
    """[(N, path)] of root/v1, root/v2, ... in order (the folder name is the round's label, v007 stays v007)."""
    found = []
    for d in os.listdir(root) if os.path.isdir(root) else ():
        m = re.fullmatch(r"v(\d+)", d)
        if m and os.path.isdir(os.path.join(root, d)):
            found.append((int(m.group(1)), os.path.join(root, d)))
    return sorted(found)


def check_files(items):
    """Exit before anything is copied or written when a file is not WAV/OGG at all (renamed, truncated, missing)."""
    bad = []
    for path, _ in items:
        try:
            with open(path, "rb") as f:
                head = f.read(4)
        except OSError as ex:
            bad.append(f"{path}: {ex.strerror}")
            continue
        if head not in (b"RIFF", b"RIFX", b"OggS"):
            bad.append(f"{path}: not a WAV or OGG file")
    if bad:
        sys.exit("cannot use these files, nothing was copied:\n  " + "\n  ".join(bad))


def snapshot(items, root):
    """Copy [(file, rel)] from expand() into root/vN/rel (N = one past the highest round so far). Returns 'vN'."""
    check_files(items)
    keep = {f for fs in group(items).values() for f in fs}
    n = max([k for k, _ in round_dirs(root)], default=0) + 1
    dest = os.path.join(root, f"v{n}")
    if os.path.exists(dest):
        sys.exit(f"{dest} exists and is not a round folder: rename or remove it")
    os.makedirs(dest)
    try:
        for path, rel in items:
            if path in keep:
                os.makedirs(os.path.dirname(os.path.join(dest, rel)), exist_ok=True)
                shutil.copy2(path, os.path.join(dest, rel))
    except OSError as ex:  # a half-copied round would show up as the latest one
        shutil.rmtree(dest, ignore_errors=True)
        sys.exit(f"snapshot failed, removed {dest}: {ex}")
    print(f"snapshot: {len(keep)} files -> {dest}")
    return f"v{n}"


def load_rounds(root):
    """rounds.json: {"vN": {"verdicts": {name: {"line": ..., ...}}, "changes": {name: "what changed in vN"}}}."""
    path = os.path.join(root, "rounds.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        try:
            info = json.load(f)
        except ValueError as ex:
            sys.exit(f"{path}: not valid JSON ({ex})")
    shape = {"verdicts": dict, "changes": dict, "other": list}
    for label, rnd in info.items() if isinstance(info, dict) else [("", None)]:
        if not isinstance(rnd, dict):
            sys.exit(f"{path}: expected {{\"v1\": {{\"verdicts\": {{...}}, \"changes\": {{\"sound\": \"one line\"}}}}}}, "
                     f"found {type(rnd).__name__} at {label or 'the top'}")
        for key, want in shape.items():
            if not isinstance(rnd.get(key, want()), want):
                sys.exit(f"{path}: {label}.{key} must be a {'{sound name: ...}' if want is dict else 'list'} "
                         f"object, not {type(rnd[key]).__name__}")
        if any(not isinstance(v, str) for v in rnd.get("changes", {}).values()):
            sys.exit(f"{path}: {label}.changes values must be one line of text per sound")
    return info


def round_sounds(root, desc):
    """Every sound in the latest round, with all its kept rounds (latest first), the change notes and verdicts."""
    dirs = round_dirs(root)
    if not dirs:
        sys.exit(f"no rounds in {root} (make one with --snapshot {root})")
    info = load_rounds(root)
    by_round = [(os.path.basename(d), group(expand([os.path.join(glob.escape(d), "**", "*")], quiet=True, base=d))) for n, d in reversed(dirs)]
    sounds = []
    for name in by_round[0][1]:
        rounds = []
        for label, groups in by_round:
            if name in groups:
                r = info.get(label, {})
                verdict = r.get("verdicts", {}).get(name)
                rounds.append({"label": label, "files": groups[name], "changes": r.get("changes", {}).get(name, ""),
                               "verdict": verdict.get("line", "") if isinstance(verdict, dict) else verdict or ""})
        sounds.append({"name": name, "desc": desc.get(name) or desc.get(name.rpartition("/")[2], ""), "rounds": rounds})
    return sounds, by_round[0][0]


LINE = re.compile(r"(?:(keep|redo)\b)?\s*(?:(\d{1,2})\s*/\s*10)?\s*(★)?\s*(?:\((.*)\))?", re.I | re.S)


def parse_line(line):
    """'coin: keep 8/10 ★ (bright, love it)' -> ('coin', {line, verdict, score, best, notes}); None for headers and blanks.
    A line in another shape is kept verbatim in "line" with no fields."""
    line = re.sub(r"^(?:[-*•+]|\d+[.)])\s+", "", line.strip())  # list bullets added by a chat app or by hand
    if not line or ":" not in line or re.match(r"#(\s|#|$)", line):  # "# title · v2" is the header, "#boss: keep" is not
        return None
    name, _, rest = line.partition(":")
    name, rest = name.strip().strip("*`").strip(), rest.strip().lstrip("*`").strip()  # **coin**: / **coin:** / `coin`:
    out = {"line": rest}
    m = LINE.fullmatch(rest)
    if m and rest:
        verdict, score, best, notes = m.groups()
        out.update(verdict=(verdict or "").lower(), score=int(score) if score else None, best=bool(best), notes=notes or "")
    return name.strip(), out


def record(root, label, text):
    """Store the user's verdicts for round `label` in root/rounds.json. Returns {name: verdict}."""
    head = re.search(r"^#.*·\s*(v\d+)\s*$", text, re.M)
    if head and head.group(1) != label:
        print(f"WARN these results are from round {head.group(1)}, recording them as {label}")
    if not os.path.isdir(os.path.join(root, label)):
        print(f"WARN {os.path.join(root, label)} does not exist")
    got = dict(filter(None, map(parse_line, text.splitlines())))
    folder, other = os.path.join(root, label), []
    if os.path.isdir(folder):  # a line about no sound of that round ("Overall: too loud") is kept apart, not as a sound
        names = group(expand([os.path.join(glob.escape(folder), "**", "*")], quiet=True, base=folder))
        other = [f"{n}: {v['line']}" for n, v in got.items() if names and n not in names]
        got = {n: v for n, v in got.items() if not names or n in names}
        for line in other:
            print(f"WARN not a sound in {label}, kept under \"other\": {line}")
    for name, v in got.items():
        if "verdict" not in v:
            print(f"WARN {name}: could not read {v['line']!r}, kept it verbatim")
    info = load_rounds(root)
    rnd = info.setdefault(label, {})
    gone = sorted(set(rnd.get("verdicts", {})) - set(got))
    if gone:  # Copy results always holds the full set, so a re-record replaces the round
        print(f"replaced {label}: dropped earlier verdicts for {', '.join(gone)}")
    rnd["verdicts"] = got
    rnd.pop("other", None)
    if other:
        rnd["other"] = other
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, "rounds.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(info, f, indent=2, ensure_ascii=False)
    keep = [n for n, v in got.items() if v.get("verdict") == "keep"]
    redo = [n for n, v in got.items() if v.get("verdict") == "redo"]
    best = [n for n, v in got.items() if v.get("best")]
    print(f"{label}: {len(got)} verdicts -> {os.path.join(root, 'rounds.json')}")
    print(f"  keep {len(keep)}: {', '.join(keep)}\n  redo {len(redo)}: {', '.join(redo)}" + (f"\n  best: {', '.join(best)}" if best else ""))
    return got


def main():
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", help="WAV/OGG files or quoted globs (** works)")
    ap.add_argument("--patches", nargs="+", metavar="GLOB", help="patch JSONs: show each sound's description")
    ap.add_argument("--title", default="SFX review")
    ap.add_argument("-o", "--out", help="page to write (default review.html, or <dir>/review.html with rounds)")
    fmt = ap.add_mutually_exclusive_group()
    fmt.add_argument("--ogg", action="store_true", help="embed OGG Vorbis (needs ffmpeg); default only above 20 MB")
    fmt.add_argument("--wav", action="store_true", help="always embed WAV")
    ap.add_argument("--png", action="store_true", help="add a small spectrogram per file")
    ap.add_argument("--snapshot", metavar="DIR", help="copy the files into DIR/vN (next free N), then show every round")
    ap.add_argument("--rounds", metavar="DIR", help="build the page from the rounds kept in DIR (no files needed)")
    ap.add_argument("--record", nargs=3, metavar=("DIR", "vN", "FILE"), help="store pasted results (FILE, - = stdin) in DIR/rounds.json")
    args = ap.parse_args()
    if args.record:
        if args.files or args.snapshot or args.rounds:
            ap.error("--record takes only DIR vN FILE")
        root, label, src = args.record
        if not re.fullmatch(r"v\d+", label):
            ap.error(f"--record: round must look like v2, not {label!r}")
        if src == "-":
            text = sys.stdin.buffer.read().decode("utf-8-sig", "replace")
        else:
            with open(src, encoding="utf-8-sig") as f:
                text = f.read()
        record(root, label, text)
        return
    if args.snapshot and args.rounds:
        ap.error("--snapshot already shows every round in its folder; use one of them")
    if bool(args.files) == bool(args.rounds):
        ap.error("give WAV/OGG files or globs (optionally with --snapshot DIR), or --rounds DIR alone")
    desc = descriptions(args.patches)
    root = args.snapshot or args.rounds
    items = expand(args.files) if args.files else []
    if args.snapshot:
        snapshot(items, root)
    if root:
        sounds, label = round_sounds(root, desc)
    else:
        check_files(items)
        sounds, label = [{"name": n, "desc": desc.get(n) or desc.get(n.rpartition("/")[2], ""), "rounds": [{"label": None, "files": fs}]}
                         for n, fs in group(items).items()], None
    build(sounds, args.title, label, args.out or os.path.join(root or "", "review.html"), args.ogg, args.wav, args.png, root)


if __name__ == "__main__":
    main()
