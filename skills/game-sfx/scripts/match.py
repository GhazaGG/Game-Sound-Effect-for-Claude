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


# ---------------------------------------------------------------- analysis: frames, onsets, tone vs noise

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


def prominence(mag, half=16):
    """dB of the frame's strongest bin over the median of the bins around it (+-half). A tone stands 30-50 dB out; noise,
    however narrow its band, only 6-10 dB (the largest of ~30 random bins). Spectral flatness can't tell these apart:
    a band-passed noise leaves most of the spectrum empty and looks as "flat" as a tone."""
    k = max(range(1, len(mag)), key=lambda i: mag[i])
    near = sorted(mag[max(1, k - half):k + half + 1])
    return 20 * math.log10((mag[k] + EPS) / (near[len(near) // 2] + EPS))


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
    [{"f": Hz (median), "db": peak level dB, "t60": s, "n": frames, "start": s,
      "spread": 90th / 10th percentile frequency - 1 over the frames within 20 dB of the peak, "bin": FFT bin Hz}, ...].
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
        # frequency spread over the loud frames only (10th to 90th percentile): a quiet tail's estimates wobble
        ls = sorted(p[1] for p in tr if p[2] > lvls[ip] - 20)
        lo, hi = ls[len(ls) // 10], ls[(len(ls) * 9) // 10]
        out.append({"f": fs[len(fs) // 2], "db": lvls[ip], "t60": t60, "n": len(tr), "start": tr[0][3],
                    "spread": hi / lo - 1, "bin": sr / size})
    # one mode can break into pieces (a beat, a dip): keep the strongest piece within 1%
    out.sort(key=lambda q: -q["db"])
    kept = []
    for q in out:
        if all(abs(q["f"] / k["f"] - 1) > 0.01 for k in kept):
            kept.append(q)
    return kept


def struck(q):
    """A mode of a struck object: it rings (has a T60) and holds its frequency (3%, or 1.5 FFT bins for low modes, where
    one bin is wider than 3%). Under 60 Hz is rumble or handling noise in a recording. Whether the sound is struck at all is decided by its attack (see IMPULSIVE_MS), not per track:
    a rule "peaks within 40 ms of the track's start" threw away the strongest, lowest modes of CC0 recordings (a track
    linked to noise before the hit, or peaking on a second tap), and the ear heard every copy as pitched too high."""
    return q["t60"] and q["spread"] <= max(0.03, 1.5 * q["bin"] / q["f"]) and q["f"] >= 60


def modes_from_tracks(trks, span_db=40, max_modes=12):
    """-> (f0 Hz, [[ratio, gain_db, T60 s], ...]) for sfx's `modes` key, from the struck tracks only. f0 is the lowest
    within 20 dB of the strongest; modes are those within `span_db` of the strongest, at or above f0 (f0 always kept)."""
    rung = [q for q in trks if struck(q)]
    if not rung:
        return None, []
    loud = rung[0]["db"]
    base = min((q for q in rung if q["db"] > loud - 20), key=lambda q: q["f"])
    sel = [q for q in rung if q["db"] > loud - span_db and q["f"] > base["f"] * 1.01]
    sel = sorted([base] + sorted(sel, key=lambda q: -q["db"])[:max_modes - 1], key=lambda q: q["f"])
    return base["f"], [[round(q["f"] / base["f"], 3), round(q["db"] - base["db"], 1), round(q["t60"], 3)] for q in sel]


def strike_db(f, hardness=1.0):
    """Level (dB) of sfx's strike pulse at f Hz, by a DFT of sfx.exciter itself (area 1, so 0 dB at DC)."""
    import random
    ex = sfx.exciter({"hardness": hardness}, random.Random(0))
    w = 2 * math.pi * f / SR
    re = sum(v * math.cos(w * n) for n, v in enumerate(ex))
    im = sum(v * math.sin(w * n) for n, v in enumerate(ex))
    return 20 * math.log10(math.hypot(re, im) + EPS)


def unstrike(f0, modes, hardness=1.0):
    """Measured mode levels already hold the strike's darkening; a patch strikes again. Add back what the strike pulse
    (at `hardness`) takes from each mode relative to f0, so the render's modes land at the measured levels."""
    h0 = strike_db(f0, hardness)
    return [[r, round(g - (strike_db(f0 * r, hardness) - h0), 1), t] for r, g, t in modes]


def closest_material(f0, modes):
    """-> (name, ratios matched, ratios checked, measured d, measured modes the table explains). A table ratio matches
    when a measured mode lies within 2%;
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
            best = (score, name, hit, len(rs), len(modes) - extra)
    return best[1], best[2], best[3], d, best[4]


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
    """(sfx `env`, start s) from the RMS envelope (power smoothed over 25 ms, centred: noise wobbles more than 1 dB per
    5 ms): start = first frame over -40 dB, attack = from there to the first within 1.5 dB of the peak, hold = from there
    to the last within 1.5 dB, release and curve by least squares on the fall (sfx's release is (1 - u)^curve)."""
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
    return ({"attack": round(max(0.0005, (ip - start) * hop_s), 4), "hold": round((ih - ip) * hop_s, 4),
             "release": round(best[2], 4), "curve": best[1]}, start * hop_s)


# ---------------------------------------------------------------- analysis: reverb, the whole breakdown

def reverb_fit(x, sr, after_s, ring=0.0, block_s=0.01):
    """(reverb or None, tail T60 s). Schroeder backward integration of the energy from the loudest sample after
    `after_s`, in dB, fitted over -1..-35 dB with one line and with two (best knee). Reverb {"decay", "mix"} only when
    two lines fit much better (residual under half) and the second slope is at least 1.3x longer than the first, and
    longer than 1.5x the longest measured mode (`ring`): a struck metal's fast high modes followed by its long
    fundamental is also a double slope, but not a room.
    Measured on synth renders: found for noise sources and light reverb; a wet impact (mix 0.3+) has no knee, the room
    swamps the dry ring from the start. The tail T60 (one line) still tracks the room's decay there, so it is reported."""
    a = int(after_s * sr)
    seg = x[a:]
    if not seg:
        return None, None
    ip = a + seg.index(max(seg, key=abs))
    hop = max(1, int(block_s * sr))
    e = [sum(v * v for v in x[i:i + hop]) for i in range(ip, len(x), hop)]
    tot = sum(e)
    if tot <= 0:
        return None, None
    edc, acc = [], tot
    for v in e:
        edc.append(10 * math.log10(max(acc, EPS) / tot))
        acc -= v
    pts = [(i * block_s, d) for i, d in enumerate(edc) if -35 <= d <= -1]
    if len(pts) < 8:
        return None, None

    def res(ps):
        s, c = _line([p[0] for p in ps], [p[1] for p in ps])
        return s, sum((p[1] - (s * p[0] + c)) ** 2 for p in ps)

    s1, r1 = res(pts)
    tail = -60 / s1 if s1 < 0 else None
    best = None
    for k in range(3, len(pts) - 3):
        sa, ra = res(pts[:k])
        sb, rb = res(pts[k:])
        if best is None or ra + rb < best[0]:
            best = (ra + rb, sa, sb, pts[k][1])
    r2, sa, sb, knee = best
    if sa >= 0 or sb >= 0:
        return None, tail
    ta, tb = -60 / sa, -60 / sb
    if r2 < 0.5 * r1 and tb >= 1.3 * ta and tb > 1.5 * ring:
        return {"decay": round(tb, 2), "mix": round(min(0.6, 10 ** (knee / 20)), 2)}, tail
    return None, tail


def _ranges(flags, times, hop_s):
    """[(start ms, end ms)] of the runs of True frames."""
    out, start = [], None
    for f, t in zip(flags + [False], times + [times[-1] + hop_s if times else 0]):
        if f and start is None:
            start = t
        elif not f and start is not None:
            out.append((round(1000 * (start - hop_s / 2)), round(1000 * (t - hop_s / 2))))
            start = None
    return out


def _whistle(trk, pr, act, x, sr):
    """(Hz, start s, end s, dB vs the loudest track) of a swept sound's steady tone, or None. Needs a tonal sound
    (median peak prominence over the active frames 15 dB+: band-passed noise sits near 10) and a track of 100 ms+
    within 12 dB of the loudest; the longest such track. Found on a CC0 sword whoosh (473 Hz): a draft without it
    scored 6/10 by ear, a candidate with a narrow band-pass at that tone 10/10."""
    proms = sorted(p for p, a in zip(pr, act) if a)
    if not proms or proms[len(proms) // 2] < 15 or not trk:
        return None
    hop = doctor.envelope_stats(x, sr)["decay_ms"] < 250 and 128 / sr or 512 / sr  # tracks()'s own hop
    top = max(q["db"] for q in trk)
    long = [q for q in trk if q["f"] >= 60 and q["n"] * hop >= 0.1 and q["db"] >= top - 12]
    if not long:
        return None
    q = max(long, key=lambda q: q["n"])
    return q["f"], q["start"], min(len(x) / sr, q["start"] + q["n"] * hop), q["db"] - top


IMPULSIVE_MS = 15  # attack at or under this = a struck object (modes); over = a swept or blown sound (noise band)


def analyze(x, sr):
    """The breakdown of a sound at sfx.SR: a dict with hits, tonal / noise ranges, modes, material, noise band,
    env, reverb, a draft patch and the report lines (each with a confidence)."""
    m, _ = doctor.analyze(x, sr)
    hits = onsets(x, sr)
    times, mags = frames(x, sr)
    hop_s = times[1] - times[0] if len(times) > 1 else 0.006
    lv = [10 * math.log10(sum(v * v for v in mg) + EPS) for mg in mags]
    act = [v > max(lv) - 40 for v in lv]
    pr = [prominence(mg) for mg in mags]
    tonal = [a and p >= 18 for a, p in zip(act, pr)]
    noisy = [a and p < 12 for a, p in zip(act, pr)]
    trk = tracks(x, sr)
    # Struck or swept? Calibrated on CC0 recordings and the recipes: impacts reach their peak in 0-5 ms, whooshes swell
    # for 25-90 ms. A swung object's whistle is tonal and can pass every per-track mode test, the attack can't.
    impulsive = m["attack_ms"] <= IMPULSIVE_MS
    f0, modes = modes_from_tracks(trk) if impulsive and sum(tonal) >= 3 else (None, [])
    mat = closest_material(f0, modes) if modes else None
    start = hits[0] if hits else 0.0
    ring = max((t for _, _, t in modes), default=0.0)
    rv, tail = reverb_fit(x, sr, hits[-1] if len(hits) > 1 else start, ring)
    # no struck modes: a whoosh (its tonal parts, if any, glide with the band); with modes, only a long noise part
    long_noise = (not modes and m["duration"] >= 0.05) or sum(noisy) * hop_s >= 0.035
    env, t_env = env_from(x, sr)  # the noise layer starts where its envelope does, not at the first hit
    band = noise_band(x, sr, t0=t_env) if long_noise else None
    env = env if long_noise else None

    at = [round(t, 3) for t in hits] or [0.0]
    layers = []
    if modes:
        layers.append({"modes": unstrike(f0, modes), "freq": round(f0, 1), "strike": {"hardness": 1.0}, "at": at})
    if band:
        layers.append({"wave": "noise", "env": env, "filters": [{"type": band["type"], "cutoff": band["cutoff"],
                       "q": band["q"]}], "at": [round(t_env, 3)]})
    elif modes:  # a struck object: a quiet contact tick per hit (transient + body). A 1 ms tick hides inside a 23 ms
        # frame, so it is added by default; fit turns its gain down when the example has none.
        layers.append({"wave": "noise", "env": {"attack": 0.0005, "hold": 0.001, "release": 0.01, "curve": 3},
                       "filters": [{"type": "highpass", "cutoff": 3000}], "gain_db": -24, "at": at})
    if not layers:  # neither tonal nor noisy enough to read: a plain noise burst with the measured envelope
        layers.append({"wave": "noise", "env": env_from(x, sr)[0], "at": [round(t_env, 3)]})
    # game sounds are high-passed below their lowest part (the strike pulse and noise reach down to DC otherwise)
    # (a quarter of it, 40-120 Hz: CC0 recordings keep body and room below the lowest mode; fit moves it from there)
    low = f0 or (min(hz for _, hz in band["cutoff"]) if band else 200)
    master = {"lufs": round(m["lufs"], 1), "peak_db": -1, "highpass": round(min(120, max(40, low / 4)))}
    if rv:
        master["reverb"] = rv
    draft = {"name": "draft", "description": "Draft from match.py analyze; refine with match.py fit.",
             "layers": layers, "master": master}

    res = _residual(x, sr, draft)
    lack_air = [c for c, g in res if c >= 4000 and g <= -10]
    if band and lack_air:
        # A real swing carries air hiss above the swept band; the ear hears it as "high" (a copy without it was heard
        # as not high enough). The same envelope, high-passed where the residual starts lacking; fit sets its level.
        layers.append({"wave": "noise", "env": dict(env), "filters": [{"type": "highpass", "cutoff": round(min(lack_air))}],
                       "gain_db": -12, "at": [round(t_env, 3)]})
        res = _residual(x, sr, draft)
    gaps = _gap_words(res)
    lines = [f"length {m['duration'] * 1000:.0f} ms, {m['lufs']:.1f} LUFS, attack {m['attack_ms']:.0f} ms, "
             f"decay {m['decay_ms']:.0f} ms  [high]"]
    gap_txt = ""
    if len(hits) > 2:
        g = [b - a for a, b in zip(hits, hits[1:])]
        gap_txt = f" (gaps x{(g[-1] / g[0]) ** (1 / (len(g) - 1)):.2f} each)" if g[0] > 0 else ""
    lines.append(f"onset: {'impulsive' if impulsive else 'gradual'} (attack {m['attack_ms']:.0f} ms, "
                 f"{'at or under' if impulsive else 'over'} {IMPULSIVE_MS}) -> "
                 + ("a struck object: modes" if impulsive else "swept or blown: a noise band, no modes") + "  [medium]")
    lines.append(f"hits: {len(hits)} at " + ", ".join(f"{t * 1000:.0f}" for t in hits[:12]) + f" ms{gap_txt}  [high]")
    if len(hits) > 1:
        lv = _hit_levels(x, sr, hits)
        lines.append("hit levels: " + ", ".join(f"{v:+.0f}" for v in lv[:12]) + " dB"
                     + ("; the draft plays every hit at one level (`at` holds times only): give each hit its own layer and "
                        "gain_db if this matters" if max(lv) - min(lv) >= 3 else "") + "  [high]")
    tr, nr = _ranges(tonal, times, hop_s), _ranges(noisy, times, hop_s)
    lines.append("tonal " + (", ".join(f"{a}-{b}" for a, b in tr[:6]) + " ms" if tr else "none")
                 + "; noise " + (", ".join(f"{a}-{b}" for a, b in nr[:6]) + " ms" if nr else "none") + "  [high]")
    if modes:
        conf = "high" if len(modes) >= 3 else "medium"
        lines.append(f"modes: {f0:.1f} Hz x [" + ", ".join(f"{r:g}" for r, _, _ in modes) + "], T60 "
                     + ", ".join(f"{t:.2f}" for _, _, t in modes) + f" s, levels " +
                     ", ".join(f"{g:+.0f}" for _, g, _ in modes) + f" dB  [{conf}]")
        name, hit, tot, d, told = mat
        ok = tot and hit / tot >= 0.75 and told / len(modes) >= 0.5
        lines.append(f"closest material: {name} ({hit}/{tot} of its ratios found, explains {told}/{len(modes)} measured "
                     f"modes), d~{d:.0f} vs {sfx.MATERIALS[name][1]}"
                     + ("" if ok else "; no table fits well: keep the measured modes list") + f"  [{'medium' if ok else 'low'}]")
    whistle = _whistle(trk, pr, act, x, sr) if not modes else None
    if whistle:
        f, t0, t1, rel = whistle
        lines.append(f"whistle: a steady tone at ~{f:.0f} Hz, {t0 * 1000:.0f}-{t1 * 1000:.0f} ms, {rel:+.0f} dB vs the "
                     "loudest track. A swung object's aeolian tone: the ear hears it as the sound's pitch. Try a candidate "
                     f"with a narrow band-pass noise layer (q 6-10) at {f:.0f} Hz on that span; fit picks  [medium]")
    if band:
        lines.append(f"noise: {band['type']}, cutoff " + " -> ".join(f"{hz} Hz@{t * 1000:.0f}ms" for t, hz in band["cutoff"])
                     + f", q {band['q']}  [medium]")
        lines.append(f"envelope: attack {env['attack'] * 1000:.0f} ms, hold {env['hold'] * 1000:.0f} ms, release "
                     f"{env['release'] * 1000:.0f} ms, curve {env['curve']}  [medium]")
    tail_txt = f"tail T60 {tail:.2f} s" if tail else "no clear tail"
    if rv:
        lines.append(f"reverb: decay {rv['decay']} s, mix ~{rv['mix']} ({tail_txt})  [medium]")
    elif modes:
        lines.append(f"reverb: no separate room slope ({tail_txt}); a wet impact hides it: if the example sounds roomy, "
                     "try a candidate with master.reverb decay = the tail T60  [low]")
    else:
        lines.append(f"reverb: none, one decay slope ({tail_txt})  [medium]")
    lines.append("residual, draft vs example: " + ("; ".join(gaps) if gaps else "no band off by 6 dB or more") + "  [low]")
    return {"m": m, "hits": hits, "tonal": tr, "noise": nr, "f0": f0, "modes": modes, "material": mat, "band": band,
            "env": env, "reverb": rv, "tail": tail, "draft": draft, "lines": lines}


def _hit_levels(x, sr, hits, win_s=0.02):
    """Peak 5 ms RMS level in the first 20 ms after each hit, dB relative to the first hit."""
    hop = max(1, int(0.005 * sr))
    out = []
    for t in hits:
        a = int(t * sr)
        seg = [math.sqrt(sum(v * v for v in x[i:i + hop]) / hop) for i in range(a, min(len(x), a + int(win_s * sr)), hop)]
        out.append(20 * math.log10(max(seg, default=0) + EPS))
    return [v - out[0] for v in out]


def _hz(c):
    return f"{c / 1000:.1f} kHz" if c >= 1000 else f"{c:.0f} Hz"


def _gap_words(gaps, limit=6):
    """Runs of neighbouring bands off by `limit` dB or more, the same way: ["draft lacks 126-200 Hz (up to 13 dB)", ...]."""
    out, run = [], []
    for c, g in gaps + [(0, 0.0)]:
        sign = (g >= limit) - (g <= -limit)
        if run and sign != run[0][2]:
            lo, hi, worst = run[0][0], run[-1][0], max(abs(r[1]) for r in run)
            span = _hz(lo) if lo == hi else f"{_hz(lo)}-{_hz(hi)}"
            out.append(f"draft {'has too much' if run[0][2] > 0 else 'lacks'} {span} (up to {worst:.0f} dB)")
            run = []
        if sign:
            run.append((c, g, sign))
    return out


def _residual(x, sr, patch):
    """[(band centre Hz, dB)] draft render minus the example per 1/3 octave, level-matched (doctor.band_gaps)."""
    y = sfx.render(patch)
    return doctor.band_gaps(doctor.avg_spectrum(y), SR, doctor.avg_spectrum(x), sr, len(x) / sr)


# ---------------------------------------------------------------- fit: parameters, distance

# defaults for keys a patch may leave out (sfx's own defaults)
DEFAULTS = {"gain_db": 0.0, "hardness": 0.5, "damping": 1.0, "q": 0.707, "curve": 2.0, "attack": 0.002, "release": 0.1,
            "hold": 0.0, "mix": 0.15, "highpass": 40.0}
MAX_FREE = 10


def _keys(addr):
    return [int(k) if k.isdigit() else k for k in addr.split(".")]


def get(patch, addr):
    """The number at a dot address: "1.filters.0.q", "0.env.release", "master.reverb.mix"; a leading integer is a layer.
    "0.filters.0.cutoff.2" is breakpoint 2's value. A missing key gives sfx's default."""
    keys = _keys(addr)
    o = patch["layers"] if isinstance(keys[0], int) else patch
    for k in keys[:-1]:
        o = o[k] if (isinstance(o, list) or k in o) else {}
    v = o[keys[-1]] if (isinstance(o, list) and keys[-1] < len(o)) or (isinstance(o, dict) and keys[-1] in o) else DEFAULTS.get(keys[-1])
    return v[1] if isinstance(v, list) else v


def put(patch, addr, value):
    """A copy of the patch with that number set (missing dicts and keys are made)."""
    out = copy.deepcopy(patch)
    keys = _keys(addr)
    o = out["layers"] if isinstance(keys[0], int) else out
    for k in keys[:-1]:
        if isinstance(o, dict) and k not in o:
            o[k] = {}
        o = o[k]
    if isinstance(o, list) and isinstance(o[keys[-1]], list):
        o[keys[-1]][1] = value
    else:
        o[keys[-1]] = value
    return out


def encode(x, kind, x0):
    """A value -> u in [0, 1]. log: x0 / 4 .. x0 * 4 (u 0.5 = x0); db: x0 +- 12 dB; unit: the value itself."""
    if kind == "log":
        return 0.5 + math.log(max(x, EPS) / max(x0, EPS)) / math.log(4) / 2
    if kind == "db":
        return 0.5 + (x - x0) / 24
    return x


def decode(u, kind, x0):
    if kind == "log":
        return x0 * 4 ** (2 * u - 1)
    if kind == "db":
        return x0 + 24 * (u - 0.5)
    return min(0.999, max(0.001, u))  # sfx wants 0 < position < 1


UNIT_KEYS = ("hardness", "position", "mix", "duty", "brightness")


def _kind(patch, addr):
    """The scale for a --free address, by its key: *_db in dB, 0..1 keys clamped, the rest log. Exits on an address
    that is not a number in the patch, or a log-scale value of 0 (a factor can't move it)."""
    try:
        v = get(patch, addr)
    except (KeyError, IndexError, TypeError):
        v = None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        sys.exit(f"--free {addr}: not a number in the patch (a whole curve? name one breakpoint, e.g. {addr}.0)")
    key = next(k for k in reversed(_keys(addr)) if isinstance(k, str))
    if key.endswith("_db"):
        return "db"
    if key in UNIT_KEYS:
        return "unit"
    if v <= 0:
        sys.exit(f"--free {addr}: it is {v:g}, and a log-scale fit can't move it from there; set a small value first")
    return "log"


def free_params(patch, names=None):
    """[(address, kind)] fit may change. `names` (addresses) overrides the defaults; the kind follows the last key.
    Defaults, at most MAX_FREE, by priority, so the cap cuts details, never the big decisions:
      1. every layer's gain_db but layer 0's (the render is normalized to a loudness, so only gains relative to layer 0 count)
      2. master.reverb mix and decay
      3. shape: a modes layer's strike.hardness and damping; each filter's cutoff (a number, or every breakpoint's
         value), and q for a band-pass; a tick's (a noise layer under 20 ms) first cutoff
      4. noise envelopes: release, attack, curve, hold (unless 0), each key across the layers before the next key
      5. master.highpass
    An earlier order (each layer's envelope before the next layer's gain) cut a whoosh's air-layer gain and its reverb:
    both stayed at the draft's guess, and the ear heard the copy as wrong in pitch and too dry.
    Pitch, mode ratios, `at` and breakpoint times are never free: they are measured, and a spectral distance can't find them."""
    if names:
        return [(a, _kind(patch, a)) for a in names]
    gains, shape, envs = [], [], []
    for i, ly in enumerate(patch["layers"]):
        if i:
            gains.append((f"{i}.gain_db", "db"))
        if "modes" in ly:
            shape += [(f"{i}.strike.hardness", "unit"), (f"{i}.damping", "log")]
        elif ly.get("wave") == "noise":
            env = ly.get("env", {})
            flts = ly.get("filters", [])
            if sum(env.get(k, DEFAULTS[k]) for k in ("attack", "hold", "release")) < 0.02:  # a tick: there? how bright?
                if flts and not isinstance(flts[0]["cutoff"], list):
                    shape.append((f"{i}.filters.0.cutoff", "log"))
                continue
            for j, flt in enumerate(flts):
                c = flt["cutoff"]
                shape += [(f"{i}.filters.{j}.cutoff.{k}", "log") for k in range(len(c))] if isinstance(c, list) else \
                         [(f"{i}.filters.{j}.cutoff", "log")]
                if flt.get("type") == "bandpass":  # q sets a band-pass's width; on a low/high-pass only a small bump
                    shape.append((f"{i}.filters.{j}.q", "log"))
            envs.append((i, env))
    env_keys = [(f"{i}.env.{k}", "log") for k in ("release", "attack", "curve", "hold") for i, env in envs
                if k != "hold" or env.get("hold")]
    master = patch.get("master", {})
    rv = [("master.reverb.mix", "unit"), ("master.reverb.decay", "log")] if "reverb" in master else []
    hp = [("master.highpass", "log")] if "highpass" in master else []
    return (gains + rv + shape + env_keys + hp)[:MAX_FREE]


def _quick_m(x, sr):
    """The doctor metrics ref_compare reads, without the pitch track (pitch is locked during a fit)."""
    peak = max((abs(v) for v in x), default=0.0) or EPS
    n = len(x)
    m = {"duration": n / sr,
         "lead_ms": 1000 * next((i for i, v in enumerate(x) if abs(v) > peak * 0.01), 0) / sr,
         "tail_ms": 1000 * (n - 1 - max((i for i, v in enumerate(x) if abs(v) > peak * 1e-3), default=n - 1)) / sr}
    m.update(doctor.envelope_stats(x, sr))
    return m


def _band_rows(x, sr, hop_s=0.02):
    """1/3-octave band levels (dB) in 20 ms frames from the first onset."""
    t0 = (onsets(x, sr) or [0.0])[0]
    a = max(0, int((t0 - 0.01) * sr))
    times, mags = frames(x[a:], sr, 1024, int(hop_s * sr))
    bands = _bands(sr, 1024)
    return [band_db(mg, bands) for mg in mags]


def band_time_gap(rows, ref_rows):
    """RMS dB gap over bands x frames (both from their first onset), level-matched by the median gap; a frame missing on
    one side counts at 50 dB under the loudest; cells under that floor on both sides are skipped; gaps clipped at +-20."""
    top = max(max(r) for r in rows + ref_rows)
    floor = top - 50
    nb = len(rows[0])
    pad = [floor] * nb
    diffs = []
    for i in range(max(len(rows), len(ref_rows))):
        a = rows[i] if i < len(rows) else pad
        b = ref_rows[i] if i < len(ref_rows) else pad
        diffs += [max(va, floor) - max(vb, floor) for va, vb in zip(a, b) if va > floor or vb > floor]
    if not diffs:
        return 0.0
    mid = doctor.median(diffs)
    return math.sqrt(sum(max(-20, min(20, d - mid)) ** 2 for d in diffs) / len(diffs))


def _spectra(x):
    return {n: doctor.avg_spectrum(x, size=n) for n in (256, 1024, 4096)}


def check(x, sr, target):
    """Check metric, never optimized: mean over FFT sizes 256 / 1024 / 4096 of the RMS dB gap between average spectra
    (50 Hz - 16 kHz, level-matched by the median, clipped at +-30)."""
    out = []
    for n, ref in target.spectra.items():
        mine = doctor.avg_spectrum(x, size=n)
        df = sr / n
        d = [10 * math.log10((a + EPS) / (b + EPS)) for k, (a, b) in enumerate(zip(mine, ref)) if 50 <= k * df <= 16000]
        mid = doctor.median(d)
        out.append(math.sqrt(sum(max(-30, min(30, v - mid)) ** 2 for v in d) / len(d)))
    return sum(out) / len(out)


class Target:
    """The example, measured once: what distance() and check() compare every render with."""

    def __init__(self, x, sr, path="example"):
        self.x, self.sr, self.path = x, sr, path
        self.ref = {"path": path, "sr": sr, "m": _quick_m(x, sr), "power": doctor.avg_spectrum(x)}
        self.rows = _band_rows(x, sr)
        self.spectra = _spectra(x)


def distance(x, sr, target):
    """What fit minimizes: doctor's ref distance (1/3-octave average spectrum, decay, attack, length, hits) plus the
    time-aligned band gap / 3 (an average spectrum can't see a sweep's direction; this can)."""
    _, d, _ = doctor.ref_compare(x, sr, _quick_m(x, sr), target.ref)
    return d + band_time_gap(_band_rows(x, sr), target.rows) / 3


# ---------------------------------------------------------------- fit: optimizers

PATIENCE = 40  # evaluations without improvement before a run stops


class _Budget:
    """Counts evaluations, keeps the best, says when to stop (budget spent or PATIENCE evaluations without a gain)."""

    def __init__(self, f, budget):
        self.f, self.budget, self.n, self.best, self.bu, self.since = f, budget, 0, math.inf, None, 0

    def __call__(self, u):
        u = [min(1.0, max(0.0, v)) for v in u]
        fu = self.f(u)
        self.n += 1
        if fu < self.best - 1e-9:
            self.best, self.bu, self.since = fu, u, 0
        else:
            self.since += 1
        return fu

    def done(self):
        return self.n >= self.budget or self.since >= PATIENCE


def nelder_mead(f, u0, budget, step=0.15):
    """Nelder-Mead simplex in [0, 1]^n (points clamped) -> (best u, its value, evaluations)."""
    ev = _Budget(f, budget)
    n = len(u0)
    pts = [list(u0)] + [[v + (step if j == i else 0) * (1 if v < 0.5 else -1) for j, v in enumerate(u0)] for i in range(n)]
    vals = [ev(p) for p in pts]
    while not ev.done():
        order = sorted(range(n + 1), key=lambda i: vals[i])
        pts, vals = [pts[i] for i in order], [vals[i] for i in order]
        c = [sum(p[j] for p in pts[:-1]) / n for j in range(n)]
        refl = [c[j] + (c[j] - pts[-1][j]) for j in range(n)]
        fr = ev(refl)
        if fr < vals[0]:
            exp = [c[j] + 2 * (c[j] - pts[-1][j]) for j in range(n)]
            fe = ev(exp)
            pts[-1], vals[-1] = (exp, fe) if fe < fr else (refl, fr)
        elif fr < vals[-2]:
            pts[-1], vals[-1] = refl, fr
        else:
            con = [c[j] + 0.5 * (pts[-1][j] - c[j]) for j in range(n)]
            fc = ev(con)
            if fc < vals[-1]:
                pts[-1], vals[-1] = con, fc
            else:  # shrink toward the best
                for i in range(1, n + 1):
                    if ev.done():
                        break
                    pts[i] = [pts[0][j] + 0.5 * (pts[i][j] - pts[0][j]) for j in range(n)]
                    vals[i] = ev(pts[i])
    return ev.bu, ev.best, ev.n


def _objective(patch, params, target):
    x0 = [get(patch, a) for a, _ in params]

    def build(u):
        p = patch
        for (a, kind), v, b in zip(params, u, x0):
            val = decode(v, kind, b)
            p = put(p, a, round(val, 1) if kind == "db" else float(f"{val:.3g}"))  # 3 significant digits: 124 Hz, 0.171 s
        return p

    def f(u):
        return distance(sfx.render(build(u), seed=0), SR, target)

    u0 = [encode(b, kind, b) for (_, kind), b in zip(params, x0)]
    return f, build, u0, x0


def _search(patch, params, target, budget, step=0.15):
    """Nelder-Mead from `patch`, re-centred: a parameter's range is x0 / 4 .. x0 * 4 (or +-12 dB) around where the run
    starts, and examples far from the draft push the best to an edge (seen on CC0 recordings: damping x4, highpass /4).
    When the best ends within 2% of an edge, the ranges are centred on it and the search goes on, while it still improves
    and renders are left. -> (start distance, best distance, best patch, renders)."""
    f, build, u0, _ = _objective(patch, params, target)
    start = best = f(u0)
    used, best_p = 1, patch
    while params and used < budget:
        u, val, n = nelder_mead(f, u0, budget - used, step)
        used += n
        if u is None or val >= best - 1e-9:
            break
        best, best_p = val, build(u)
        if not any(kind != "unit" and (v < 0.02 or v > 0.98) for v, (_, kind) in zip(u, params)):
            break
        f, build, u0, _ = _objective(best_p, params, target)
    return start, best, best_p, used


def fit_patches(patches, target, budget=200, free=None, log=None):
    """Fit each candidate patch to the target. With several, successive halving: each gets min(30, budget // n)
    renders, then the best continues from its best point with what is left. -> results, best first:
    [{"name", "start", "end", "evals", "patch", "moved": [text, ...], "params"}].
    Nelder-Mead: in a round-trip benchmark (tests/bench_match.py) it tied a diagonal CMA-ES on struck objects and beat it
    on whooshes, where CMA-ES stalled at 150 renders; see the spec's Benchmark section."""
    first = budget if len(patches) == 1 else min(30, budget // len(patches))
    res = []
    for p in patches:
        params = free_params(p, free)
        start, end, best_p, n = _search(p, params, target, first)
        res.append({"name": p.get("name", "patch"), "start": start, "end": end, "evals": n, "patch": best_p,
                    "params": params, "orig": p})
        if log:
            log(f"  {res[-1]['name']}: distance {start:.2f} -> {end:.2f} in {n} renders")
    res.sort(key=lambda r: r["end"])
    left = budget - sum(r["evals"] for r in res)
    top = res[0]
    if len(res) > 1 and left > 8 and top["params"]:
        _, end, best_p, n = _search(top["patch"], top["params"], target, left, step=0.08)
        if end < top["end"]:
            top["end"], top["patch"] = end, best_p
        top["evals"] += n
        if log:
            log(f"  {top['name']}: continued, distance -> {top['end']:.2f} ({top['evals']} renders in all)")
    for r in res:
        moved = []
        for a, kind in r["params"]:
            b, v = get(r["orig"], a), get(r["patch"], a)
            size = abs(math.log(max(v, EPS) / max(b, EPS))) if kind == "log" else abs(v - b) / (12 if kind == "db" else 0.5)
            moved.append((size, f"{a} {b:g} -> {v:g}"))
        r["moved"] = [t for s, t in sorted(moved, reverse=True)[:4] if s > 0.05]
        del r["orig"]
    return res


def load(path):
    """The example as mono samples at sfx.SR (any rate or format the doctor reads)."""
    try:
        x = doctor.read_wav_at(path, SR)
    except (OSError, doctor.AudioError) as ex:
        sys.exit(str(ex))
    if not any(x):
        sys.exit(f"{path}: the file is silent")
    return x


def fit_cli(args):
    import time
    files, missing = doctor.expand(args.patches)
    if missing:
        sys.exit("no patch matches " + ", ".join(missing))
    patches = []
    for path in files:
        with open(path, encoding="utf-8") as f:
            p = json.load(f)
        try:
            sfx.validate(p)
        except ValueError as ex:
            sys.exit(f"{path}: {ex}")
        # Candidates go by their file name: copies of one draft share a "name", and <name>_fit.json would collide.
        p["name"] = os.path.splitext(os.path.basename(path))[0]
        patches.append(p)
    try:  # worked out first: an example on another drive has no relative path, and fit must not fail after the search
        rel = os.path.relpath(os.path.abspath(args.ref), os.path.abspath(args.out))
    except ValueError:
        rel = os.path.abspath(args.ref)
    x = load(args.ref)
    target = Target(x, SR, args.ref)
    free = [a.strip() for a in args.free.split(",")] if args.free else None
    if free:
        for p in patches:
            free_params(p, free)  # exits on an address that is not a number
    t = time.time()
    distance(sfx.render(patches[0], seed=0), SR, target)
    each = time.time() - t
    # a candidate always gets its starting simplex: free parameters + 2 renders
    renders = max(args.budget, sum(len(free_params(p, free)) + 2 for p in patches))
    print(f"fit {len(patches)} candidate(s) to {args.ref}, {renders} renders, about {each * renders / 60:.1f} min")
    res = fit_patches(patches, target, args.budget, free, log=print)
    os.makedirs(args.out, exist_ok=True)
    print(f"{'candidate':24} {'start':>7} {'end':>7} {'renders':>8}  moved most")
    for r in res:
        print(f"{r['name'][:24]:24} {r['start']:7.2f} {r['end']:7.2f} {r['evals']:8d}  " + "; ".join(r["moved"]))
    best = res[0]
    p = best["patch"]
    orig = next(q for q in patches if q["name"] == best["name"])
    y = sfx.render(p, seed=0)
    c0, c1 = check(sfx.render(orig, seed=0), SR, target), check(y, SR, target)
    m, _ = doctor.analyze(y, SR)
    _, dd, _ = doctor.ref_compare(y, SR, m, doctor.ref_load(args.ref))
    out = os.path.join(args.out, f"{p['name']}_fit.json")
    p = {**p, "name": p["name"] + "_fit",
         "description": (p.get("description", "") + f" Fit to {os.path.basename(args.ref)}: distance "
                         f"{best['start']:.1f} -> {best['end']:.1f}.").strip(),
         "expect": {**p.get("expect", {}), "ref": rel.replace(os.sep, "/"), "ref_distance": math.ceil(dd + 1)}}
    try:
        sfx.validate(p)
    except ValueError as ex:
        sys.exit(f"the fitted patch does not validate ({ex}); nothing written. Fit fewer or other --free numbers.")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(p, f, indent=2)
        f.write("\n")
    print(f"best: {best['name']} -> {out}  (doctor ref distance {dd:.1f}, pinned at {math.ceil(dd + 1)})")
    print(f"check metric (not optimized): {c0:.2f} -> {c1:.2f}")
    if c1 > c0 + 0.5:
        print("  WARN the check metric rose while the distance fell: the fit may be gaming the distance. "
              "Look at both spectrograms (doctor.py --png --ref) before trusting it.")
    print("next: listen. review.py with the example next to the render; the ear decides.")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="explain how an example sound is built; --json writes the draft patch")
    a.add_argument("file")
    a.add_argument("--json", help="write the draft patch here")
    a.add_argument("--png", action="store_true", help="write <name>_analysis.png (the doctor's spectrogram)")
    fp = sub.add_parser("fit", help="tune candidate patches toward the example; writes <name>_fit.json")
    fp.add_argument("patches", nargs="+", help="candidate patch JSONs (globs work)")
    fp.add_argument("--ref", required=True, help="the example sound")
    fp.add_argument("--budget", type=int, default=200, help="renders in all (default 200)")
    fp.add_argument("--free", help="comma-separated addresses to fit instead of the defaults, e.g. 0.env.release,1.gain_db")
    fp.add_argument("-o", "--out", default=".", help="folder for <name>_fit.json (default: here)")
    args = ap.parse_args(argv)
    if args.cmd == "fit":
        return fit_cli(args)
    if args.cmd == "analyze":
        x = load(args.file)
        res = analyze(x, SR)
        name = os.path.splitext(os.path.basename(args.file))[0]
        print(f"{args.file}:")
        for line in res["lines"]:
            print("  " + line)
        if args.json:
            draft = {**res["draft"], "name": name + "_draft",
                     "description": f"Draft from match.py analyze of {os.path.basename(args.file)}; refine with match.py fit."}
            with open(args.json, "w", encoding="utf-8", newline="\n") as f:
                json.dump(draft, f, indent=2)
                f.write("\n")
            print(f"  draft patch -> {args.json}")
        if args.png:
            out = os.path.join(os.path.dirname(args.json) if args.json else ".", name + "_analysis.png")
            doctor.write_png(x, SR, out)
            print(f"  spectrogram -> {out}")


if __name__ == "__main__":
    main()
