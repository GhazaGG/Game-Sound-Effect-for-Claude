#!/usr/bin/env python3
"""Find and fetch CC0 recordings from Freesound. Python 3.8+ stdlib only.

  python freesound.py search "horse hooves gravel" [--n 15] [--max-duration 60] [--any-license] [--single] [--dry]
  python freesound.py similar 434804 [--n 15] [--single] [--dry]
  python freesound.py get 434804 631829 -o sfx/sources

`similar` ranks CC0 sounds by how close they sound to a good find (Freesound's LAION-CLAP space),
so one usable hit leads to more of the same instead of guessing keywords.
--single keeps one-event recordings (easier to slice), --dry drops reverberant ones.

Needs FREESOUND_API_KEY (free: https://freesound.org/apiv2/apply). `get` saves the
high-quality preview (OGG) as <id>_<name>.ogg and appends a line to CREDITS.md
in the output folder. CC0 needs no attribution, but the record keeps the source traceable.
"""
import argparse
import http.client
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://freesound.org/apiv2"
FIELDS = "id,name,duration,license,username,avg_rating,num_ratings,num_downloads,tags,previews,url"


def api_key():
    key = os.environ.get("FREESOUND_API_KEY")
    if not key and sys.platform == "win32":  # `setx` only reaches programs started afterwards
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key = winreg.QueryValueEx(k, "FREESOUND_API_KEY")[0]
        except OSError:
            pass
    return key


def call(path, **params):
    key = api_key()
    if not key:
        sys.exit("FREESOUND_API_KEY is not set. Get a free key at https://freesound.org/apiv2/apply")
    req = urllib.request.Request(f"{API}{path}?{urllib.parse.urlencode(params)}", headers={"Authorization": "Token " + key})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:  # the message never includes the key
        sys.exit("Freesound refused the API key (check FREESOUND_API_KEY)" if e.code in (401, 403)
                 else f"Freesound answered HTTP {e.code} {e.reason}")
    except (OSError, ValueError, http.client.HTTPException) as e:  # no network, timeout, a cut-off or non-JSON reply
        sys.exit(f"cannot reach Freesound: {getattr(e, 'reason', e)}")


def is_cc0(lic):
    """The API documents `license` as a name ("Creative Commons 0"); a URL (.../publicdomain/zero/1.0/) is accepted too."""
    lic = lic.strip().lower()
    return "zero" in lic or lic == "creative commons 0"


def license_label(lic):
    """CC0, or a short code for another license: 'by-nc' from a URL or from "Attribution NonCommercial"."""
    if is_cc0(lic):
        return "CC0"
    parts = lic.rstrip("/").split("/")
    if lic.startswith("http") and len(parts) > 1:
        return parts[-2]
    short = {"attribution": "by", "noncommercial": "nc", "noderivatives": "nd", "sharealike": "sa"}
    return "-".join(short.get(w.lower(), w.lower()) for w in lic.split())


def download(url, path):
    """Write to path.part, check the size, then rename: a cut-off download never leaves a file that looks like a sound."""
    part = path + ".part"
    try:
        with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as f:
            shutil.copyfileobj(r, f)
            want = r.headers.get("Content-Length")
        if want is not None and os.path.getsize(part) != int(want):
            raise OSError(f"got {os.path.getsize(part)} of {want} bytes")
        os.replace(part, path)
    except (OSError, http.client.HTTPException) as e:
        sys.exit(f"download of {os.path.basename(path)} failed: {getattr(e, 'reason', e) or e}")
    finally:  # also on Ctrl-C
        if os.path.exists(part):
            os.remove(part)


def search(query="", n=15, max_duration=60, any_license=False, single=False, dry=False, similar_to=None):
    flt = f"duration:[0 TO {max_duration}]" + ("" if any_license else ' license:"Creative Commons 0"')
    flt += " single_event:true" * single + " reverbness:false" * dry
    params = dict(query=query, filter=flt, fields=FIELDS, page_size=n)
    if similar_to:  # results come back ordered by closeness to that sound
        params.update(similar_to=similar_to, similarity_space="laion_clap")
    else:
        params["sort"] = "score"
    return call("/search/", **params)["results"]


def get(ids, out):
    os.makedirs(out, exist_ok=True)
    credits = os.path.join(out, "CREDITS.md")
    paths = []
    for sid in ids:
        s = call(f"/sounds/{sid}/", fields=FIELDS)
        if not is_cc0(s["license"]):
            print(f"warning: {sid} is not CC0 ({s['license']}): check the license terms before shipping it")
        slug = re.sub(r"[^A-Za-z0-9]+", "_", s["name"]).strip("_")[:40]
        path = os.path.join(out, f"{s['id']}_{slug}.ogg")
        download(s["previews"]["preview-hq-ogg"], path)
        with open(credits, "a", encoding="utf-8") as f:
            f.write(f"- {os.path.basename(path)}: \"{s['name']}\" by {s['username']}, {s['url']} ({s['license']})\n")
        print("saved", path)
        paths.append(path)
    return paths


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("query")
    m = sub.add_parser("similar")
    m.add_argument("id", type=int)
    for p in (s, m):
        p.add_argument("--n", type=int, default=15)
        p.add_argument("--max-duration", type=float, default=60)
        p.add_argument("--any-license", action="store_true", help="include non-CC0 results (check terms yourself)")
        p.add_argument("--single", action="store_true", help="only recordings of a single event")
        p.add_argument("--dry", action="store_true", help="skip reverberant recordings")
    g = sub.add_parser("get")
    g.add_argument("ids", nargs="+", type=int)
    g.add_argument("-o", "--out", default="sfx/sources")
    args = ap.parse_args()
    sys.stdout.reconfigure(errors="replace")  # titles carry emoji; Windows consoles can't print them

    if args.cmd in ("search", "similar"):
        query, like = (args.query, None) if args.cmd == "search" else ("", args.id)
        for r in search(query, args.n, args.max_duration, args.any_license, args.single, args.dry, like):
            lic = license_label(r["license"])
            print(f"{r['id']:>7}  {r['duration']:6.1f}s  {r['avg_rating']:.1f}*({r['num_ratings']})  {r['num_downloads']:>6}dl  {lic[:8]:<8} "
                  f"{r['name'][:55]}  [{', '.join(r['tags'][:6])}]")
    else:
        get(args.ids, args.out)


if __name__ == "__main__":
    main()
