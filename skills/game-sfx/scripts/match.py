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


# ---------------------------------------------------------------- analysis: noise band -> band-pass sweep, envelope

def _bands(sr, size):
    """1/3-octave bands from 63 Hz: [(centre Hz, first bin, last bin + 1)], bands with no bin skipped."""
    out, i, df = [], 0, sr / size
    while True:
        c = 63 * 2 ** (i / 3)
        i += 1
        lo, hi = math.ceil(c / 2 ** (1 / 6) / df), math.ceil(c * 2 ** (1 / 6) / df)
        if c * 2 ** (1 / 6) > sr / 2 * 0.98:
            return out
        if hi > lo:
            out.append((c, lo, hi))


def band_db(mag, bands):
    """Mean power per bin in each band, dB."""
    return [10 * math.log10(sum(v * v for v in mag[lo:hi]) / (hi - lo) + EPS) for _, lo, hi in bands]


def _rdp(pts, tol):
    """Ramer-Douglas-Peucker on [(t, y)]: the fewest points whose straight segments stay within tol of every point."""
    if len(pts) < 3:
        return pts
    (t0, y0), (t1, y1) = pts[0], pts[-1]
    far, k = -1.0, 0
    for i, (t, y) in enumerate(pts[1:-1], 1):
        d = abs(y - (y0 + (y1 - y0) * (t - t0) / ((t1 - t0) or EPS)))
        if d > far:
            far, k = d, i
    if far <= tol:
        return [pts[0], pts[-1]]
    return _rdp(pts[:k + 1], tol)[:-1] + _rdp(pts[k:], tol)


def noise_band(x, sr, t0=0.0, size=1024, hop=256, max_points=5):
    """The filter a noise layer went through: {"type", "cutoff": [[t, Hz], ...] (t from t0), "q"}.
    Per frame (within 30 dB of the loudest), the 1/3-octave spectrum's peak, refined by a parabola in log frequency, is
    the centre (bandpass); for a lowpass / highpass it is the -3 dB edge above / below the plateau (found walking in
    from the far end, see below). The type is read from the
    average spectrum: falling 6 dB+ on both sides of its peak = bandpass, only above = lowpass, only below = highpass.
    The track is reduced to the fewest points within 0.35 octave (at most max_points). Measured on synth renders: a
    band-pass centre is within ~0.4 octave, a low/high-pass edge within ~0.8 (12 dB/oct slopes in rippling bands): a
    draft for `fit` to refine, not a final value. q from the -3 dB width:
    Q = 1 / (2^(bw/2) - 2^(-bw/2)), bw in octaves (a 2-pole band-pass), median over frames, 0.5..10."""
    times, mags = frames(x, sr, size, hop)
    bands = _bands(sr, size)
    cs = [math.log2(c) for c, _, _ in bands]
    raw = [[10 ** (v / 10) for v in band_db(m, bands)] for m in mags]
    # +-1 frame (+-6 ms) of power averaging: one frame of noise ripples by several dB per band (wider blurs fast sweeps)
    rows = [[10 * math.log10(sum(r[b] for r in raw[max(0, i - 1):i + 2]) / len(raw[max(0, i - 1):i + 2]) + EPS)
             for b in range(len(bands))] for i in range(len(raw))]
    tot = [10 * math.log10(sum(10 ** (v / 10) for v in r)) for r in rows]
    loud = max(tot)
    act = [i for i, v in enumerate(tot) if v > loud - 30]
    avg = [10 * math.log10(sum(10 ** (rows[i][b] / 10) for i in act) / len(act)) for b in range(len(bands))]
    kp = avg.index(max(avg))
    low_fall, high_fall = max(avg) - min(avg[:kp + 1]), max(avg) - min(avg[kp:])
    kind = ("bandpass" if low_fall >= 6 and high_fall >= 6 else "highpass" if low_fall >= 6 else "lowpass")

    def edge(r, k, step, ref):  # log2 Hz where the level first falls 3 dB below ref, walking from band k by step
        j = k
        while 0 <= j + step < len(r) and r[j + step] > ref - 3:
            j += step
        if not 0 <= j + step < len(r):
            return cs[j]
        a, b = r[j] - (ref - 3), r[j] - r[j + step]
        return cs[j] + (cs[j + step] - cs[j]) * (a / b if b else 0)

    track, qs = [], []
    for i in act:
        r = rows[i]
        k = r.index(max(r))
        if kind == "bandpass":
            c = cs[k]
            if 0 < k < len(r) - 1:
                a, b, d = r[k - 1], r[k], r[k + 1]
                den = a - 2 * b + d
                c += (0.5 * (a - d) / den if den else 0) * (cs[1] - cs[0])
            bw = edge(r, k, 1, r[k]) - edge(r, k, -1, r[k])
            if bw > 0:
                qs.append(1 / (2 ** (bw / 2) - 2 ** (-bw / 2)))
        else:
            # Low bands hold 1-2 FFT bins and ripple +-5 dB, so a walk from the peak stops in a false dip. Walk in from the
            # far end instead, to the first band within 3 dB of the plateau (the median of the 5 loudest bands).
            ref = sorted(r)[-3]
            step = -1 if kind == "lowpass" else 1
            j = len(r) - 1 if kind == "lowpass" else 0
            while 0 <= j + step < len(r) and r[j] <= ref - 3:
                j += step
            c = edge(r, j, -step, ref)
        track.append((times[i] - t0, c))
    # a median over 7 frames drops single-frame outliers, which would each cost a breakpoint
    cv = [c for _, c in track]
    track = [(t, sorted(cv[max(0, i - 3):i + 4])[len(cv[max(0, i - 3):i + 4]) // 2]) for i, (t, _) in enumerate(track)]
    tol = 0.35
    pts = _rdp(track, tol)
    while len(pts) > max_points:
        tol *= 1.5
        pts = _rdp(track, tol)
    q = sorted(qs)[len(qs) // 2] if qs else 0.707
    return {"type": kind, "cutoff": [[round(max(0.0, t), 3), round(2 ** c)] for t, c in pts],
            "q": round(min(10.0, max(0.5, q)), 2)}


def env_from(x, sr, hop_s=0.005):
    """sfx `env` from the RMS envelope (power smoothed over 25 ms, centred: noise wobbles more than 1 dB per 5 ms):
    attack = first frame over -40 dB to the first within 1.5 dB of the peak, hold = from there to the last within 1.5 dB,
    release and curve by least squares on the fall (sfx's release is (1 - u)^curve over `release`)."""
    hop = max(1, int(hop_s * sr))
    pw = [sum(v * v for v in x[i:i + hop]) / hop for i in range(0, len(x), hop)]
    env = [math.sqrt(sum(pw[max(0, i - 2):i + 3]) / len(pw[max(0, i - 2):i + 3])) for i in range(len(pw))]
    pk = max(env)
    start = next(i for i, v in enumerate(env) if v > pk * 0.01)
    near = [i for i, v in enumerate(env) if v >= pk * 0.841]
    ip, ih = near[0], near[-1]
    end = max(i for i, v in enumerate(env) if v > pk * 0.01)
    fall = [(k * hop_s, 20 * math.log10(env[ih + k] / pk + EPS)) for k in range(0, end - ih + 1)]
    best = None
    for curve in (0.5, 0.75, 1, 1.5, 2, 2.5, 3, 4, 6):
        # the -40 dB point of (1 - u)^curve is u40; the release is the time to it / u40
        u40 = 1 - 0.01 ** (1 / curve)
        rel = max(hop_s, fall[-1][0] / u40)
        err = sum((db - 20 * curve * math.log10(max(EPS, 1 - t / rel))) ** 2 for t, db in fall)
        if best is None or err < best[0]:
            best = (err, curve, rel)
    return {"attack": round(max(0.0005, (ip - start) * hop_s), 4), "hold": round((ih - ip) * hop_s, 4),
            "release": round(best[2], 4), "curve": best[1]}
