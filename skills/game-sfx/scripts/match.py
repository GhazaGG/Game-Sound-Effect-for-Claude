#!/usr/bin/env python3
"""Match an example sound: explain how it is built, then tune patches toward it. Python 3.8+ stdlib only.

  python match.py analyze example.wav [--json out.json] [--png]
  python match.py fit a.json [b.json ...] --ref example.wav [--budget 200] [--free ADDR,ADDR] [-o DIR]

analyze prints a breakdown (hits, tonal/noise, measured modes and the closest material, the noise band's sweep,
envelope, reverb, what is left unexplained), each line with a confidence, and a draft patch (--json).
fit tunes up to 10 numbers per patch (pitch, mode ratios and hit times stay as written) so the render comes close to
the example, and writes <name>_fit.json. Scope: struck objects (modes) and whooshes (swept band-passed noise).
The example is only read locally and is never copied into any output.
"""
import argparse
import copy
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import doctor  # noqa: E402
import sfx  # noqa: E402

SR = sfx.SR
EPS = 1e-12


# ---------------------------------------------------------------- analysis: frames, onsets, flatness

def frames(x, sr, size=1024, hop=256):
    """Hann STFT -> (frame centre times s, linear magnitudes with size/2 bins per frame)."""
    win = [0.5 - 0.5 * math.cos(2 * math.pi * i / size) for i in range(size)]
    times, mags = [], []
    for start in range(0, max(1, len(x) - size // 2), hop):
        seg = x[start:start + size]
        frame = [complex(v * w) for v, w in zip(seg, win)] + [0j] * (size - len(seg))
        mags.append([abs(v) for v in doctor.fft(frame)[: size // 2]])
        times.append((start + size / 2) / sr)
    return times, mags


def onsets(x, sr):
    """Hit times in s, by the doctor's own hit rules (so the count agrees with the --ref hit penalty)."""
    return doctor.envelope_stats(x, sr)["hit_times"]


def flatness(mag):
    """Spectral flatness of one frame, 0 (a pure tone) .. 1 (white noise): geometric / arithmetic mean of power."""
    p = [v * v + EPS for v in mag[1:]]
    return math.exp(sum(math.log(v) for v in p) / len(p)) / (sum(p) / len(p))


# ---------------------------------------------------------------- analysis: partial tracks -> modes

def _line(ts, ys):
    """Least-squares slope and intercept."""
    n = len(ts)
    mt, my = sum(ts) / n, sum(ys) / n
    sxx = sum((t - mt) ** 2 for t in ts) or EPS
    slope = sum((t - mt) * (y - my) for t, y in zip(ts, ys)) / sxx
    return slope, my - slope * mt


def tracks(x, sr, size=None, hop=None, floor_db=60):
    """Sinusoidal partial tracks (McAulay-Quatieri style), strongest first:
    [{"f": Hz (median), "db": peak level dB, "t60": s, "n": frames, "start": s}, ...].
    A peak must be the largest bin within +-2 bins (Hann side lobes sit 2.5 bins out, next to the main lobe), within `floor_db` of the loudest
    frame, and is refined by parabolic interpolation on dB. Peaks link to the nearest live track within 3%;
    tracks shorter than 3 frames (noise, the strike's click) are dropped. T60 is a line fit to dB over the track after its
    peak, down to 50 dB under that peak. Frames are 2048 long (1024 merges modes 3 bins apart, e.g. wood_plate's 1 and 1.47
    at 300 Hz); the hop is 512, or 128 for a sound that dies within 250 ms (a dead "tock" lasts a few frames of 512)."""
    if size is None:
        short = doctor.envelope_stats(x, sr)["decay_ms"] < 250
        size, hop = (2048, 128) if short else (2048, 512)
    times, mags = frames(x, sr, size, hop)
    dbs = [[20 * math.log10(v + EPS) for v in m] for m in mags]
    top = max(max(d) for d in dbs)
    live, done = [], []
    for fi, (t, d) in enumerate(zip(times, dbs)):
        gate = max(top - floor_db, max(d) - 50)
        peaks = []
        for k in range(2, len(d) - 2):
            b = d[k]
            if b > gate and b == max(d[k - 2:k + 3]):
                a, c = d[k - 1], d[k + 1]
                den = a - 2 * b + c
                p = 0.5 * (a - c) / den if den else 0.0
                peaks.append(((k + p) * sr / size, b - 0.25 * (a - c) * p))
        peaks.sort(key=lambda q: -q[1])
        claimed = set()
        for f, lv in peaks:
            best = None
            for i, tr in enumerate(live):
                if i in claimed or fi - tr[-1][0] > 2:
                    continue
                r = abs(f / tr[-1][1] - 1)
                if r < 0.03 and (best is None or r < best[0]):
                    best = (r, i)
            if best:
                claimed.add(best[1])
                live[best[1]].append((fi, f, lv, t))
            else:
                live.append([(fi, f, lv, t)])
                claimed.add(len(live) - 1)
        still = [tr for tr in live if fi - tr[-1][0] <= 2]
        done += [tr for tr in live if fi - tr[-1][0] > 2]
        live = still
    out = []
    for tr in done + live:
        if len(tr) < 3:
            continue
        lvls = [p[2] for p in tr]
        ip = lvls.index(max(lvls))
        tail = [(p[3], p[2]) for p in tr[ip:] if p[2] > lvls[ip] - 50]
        t60 = None
        if len(tail) >= 3:
            slope, _ = _line([q[0] for q in tail], [q[1] for q in tail])
            if slope < 0:
                t60 = min(-60 / slope, 4 * len(x) / sr)
        fs = sorted(p[1] for p in tr)
        out.append({"f": fs[len(fs) // 2], "db": lvls[ip], "t60": t60, "n": len(tr), "start": tr[0][3]})
    # one mode can break into pieces (a beat, a dip): keep the strongest piece within 1%
    out.sort(key=lambda q: -q["db"])
    kept = []
    for q in out:
        if all(abs(q["f"] / k["f"] - 1) > 0.01 for k in kept):
            kept.append(q)
    return kept


def modes_from_tracks(trks, span_db=40, max_modes=12):
    """-> (f0 Hz, [[ratio, gain_db, T60 s], ...]) for sfx's `modes` key. f0 is the lowest track within 20 dB of the
    strongest; modes are the tracks with a T60 within `span_db` of the strongest, at or above f0."""
    rung = [q for q in trks if q["t60"]]
    if not rung:
        return None, []
    loud = rung[0]["db"]
    base = min((q for q in rung if q["db"] > loud - 20), key=lambda q: q["f"])
    sel = [q for q in rung if q["db"] > loud - span_db and q["f"] >= base["f"] * 0.99]
    sel = sorted(sorted(sel, key=lambda q: -q["db"])[:max_modes], key=lambda q: q["f"])
    return base["f"], [[round(q["f"] / base["f"], 3), round(q["db"] - base["db"], 1), round(q["t60"], 3)] for q in sel]


def closest_material(f0, modes):
    """-> (name, ratios matched, ratios checked, measured d). A table ratio matches when a measured mode lies within 2%;
    only table ratios up to the highest measured one count. The decay constant d = T60 * f / 6.91 (see sfx.MATERIALS)
    separates tables with the same ratios (metal_bar vs plastic, glass vs ceramic): 0.15 off per decade of d."""
    ds = sorted(t * f0 * r / 6.91 for r, _, t in modes)
    d = ds[len(ds) // 2]
    top = max(r for r, _, _ in modes) * 1.05
    best = None
    for name, (ratios, dm) in sfx.MATERIALS.items():
        rs = [r for r in ratios if r <= top and f0 * r < 0.45 * SR]
        hit = sum(any(abs(m[0] / r - 1) < 0.02 for m in modes) for r in rs)
        # measured modes the table can't explain also count against it
        extra = sum(not any(abs(m[0] / r - 1) < 0.02 for r in ratios) for m in modes)
        score = hit / len(rs) - extra / len(modes) - 0.15 * abs(math.log10(max(d, EPS) / dm))
        if best is None or score > best[0]:
            best = (score, name, hit, len(rs))
    return best[1], best[2], best[3], d
