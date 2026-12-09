#!/usr/bin/env python3
"""Check a sound without listening to it. Python 3.8+ stdlib only.

  python doctor.py sound.wav [more.wav ...] [--png | --png-dir DIR] [--duration A:B] [--centroid A:B] [--lufs A:B]
                   [--pitch rising|falling|steady] [--loop] [--set] [--allow harsh,flat,...]
                   [--ref example.wav [--ref-distance MAX]]

Prints peak and true peak, loudness, spectrum balance, attack/decay, hit count, pitch direction
and OK/WARN/FAIL findings. --loop checks the wrap point (automatic for WAVs with a smpl loop);
--set compares loudness across the files, for variants of one sound. --png writes
<name>.png next to each file, --png-dir DIR writes them into DIR instead (use it on a game's audio
folder: engines import a .png there as a texture, and an existing name.png would be overwritten): waveform strip on top, log-frequency spectrogram below with dotted
lines at 100 Hz, 1 kHz and 10 kHz, white ticks every 100 ms.
--ref example.wav adds a "ref:" line per file, the biggest differences from the example after matching
loudness (e.g. "ref: 3 dB darker above 8 kHz | decay 180 ms shorter | distance 4.2"; see ref_compare for the
distance), and with --png a strip on the right with both average spectra on the spectrogram's frequency
axis (orange = this file, cyan = the ref). The ref file is only read locally.
"""
import argparse
import cmath
import glob
import math
import operator
import os
import struct
import sys
import zlib


class AudioError(ValueError):
    """A file this script cannot decode; callers report it per file and go on."""


def ffmpeg_decode(path, sr=None):
    """Decode anything ffmpeg reads (float WAV, OGG, MP3, FLAC, M4A...) -> (mono samples, sr, channels)."""
    import subprocess
    try:
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                                "stream=sample_rate,channels", "-of", "csv=p=0", path],
                               capture_output=True, text=True, check=True).stdout.split(",")
        src_sr, ch = int(probe[0]), int(probe[1])
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr or src_sr), "-f", "s16le", "-"],
                             capture_output=True, check=True).stdout
    except FileNotFoundError:
        raise AudioError(f"{path}: needs ffmpeg to read this format (https://ffmpeg.org); PCM and float WAV at any sample rate need none")
    except (subprocess.CalledProcessError, ValueError, IndexError):
        raise AudioError(f"{path}: not a readable audio file")
    return [v / 32768 for v in struct.unpack(f"<{len(raw) // 2}h", raw)], sr or src_sr, ch


def expand(patterns):
    """Paths and globs (incl. **) -> (files, patterns that matched nothing); Windows shells do not expand globs."""
    out, missing, seen = [], [], set()
    for pat in patterns:
        if glob.has_magic(pat) and not os.path.exists(pat):  # boss[1].wav is a file name
            hits = [h for h in sorted(glob.glob(pat, recursive=True), key=str.lower) if os.path.isfile(h)]
            missing += [] if hits else [pat]
        else:
            hits = [pat]  # a missing file or a folder fails with its own message when read
        for h in hits:  # each file once, however it was spelled
            key = os.path.normcase(os.path.abspath(h))
            if key not in seen:
                seen.add(key)
                out.append(h)
    return out, missing


def folder_hint(path):
    """A folder passed where a file belongs (Windows says 'Permission denied' for it): say what to pass instead."""
    if os.path.isdir(path):
        return f"{path} is a folder, pass a glob like {path.rstrip('/' + os.sep)}/*.wav"


def no_match(pat):
    return f"{pat}: no file matches" + ("\n  [ ] in a glob is a character set: write a literal [ as [[] (e.g. \"take[[]2]/*.wav\")"
                                       if "[" in pat else "")


_GUID_TAIL = b"\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"  # after the 2-byte format code


def riff_pcm(path):
    """PCM (8/16/24/32-bit) or float (32/64) WAV, also with a WAVE_FORMAT_EXTENSIBLE header or RF64 sizes ->
    (interleaved floats, sr, channels), or None for anything else (ADPCM, MP3 in a WAV, not RIFF...).
    Python 3.8-3.11's wave module rejects the 24-bit and float files most editors export."""
    with open(path, "rb") as f:
        head = f.read(12)
        if head[:4] not in (b"RIFF", b"RF64") or head[8:12] != b"WAVE":
            return None  # OGG, MP3...: do not read the whole file just to say no
        buf = f.read()
    pos, fmt, data, ds64 = 0, None, None, None
    while pos + 8 <= len(buf) and data is None:
        tag, size = buf[pos:pos + 4], struct.unpack("<I", buf[pos + 4:pos + 8])[0]
        if tag == b"data" and size == 0xFFFFFFFF and ds64:
            size = ds64  # RF64: the real data size lives in ds64
        body = buf[pos + 8:pos + 8 + size]  # a cut-off file keeps what is there
        if tag == b"fmt " and len(body) >= 16:
            fmt = struct.unpack("<HHIIHH", body[:16])
            if fmt[0] == 0xFFFE:  # extensible: the real format code opens the sub-format GUID
                if len(body) < 40 or body[26:40] != _GUID_TAIL:
                    return None
                fmt = (struct.unpack("<H", body[24:26])[0],) + fmt[1:]
        elif tag == b"ds64" and len(body) >= 16:
            ds64 = struct.unpack("<Q", body[8:16])[0]
        elif tag == b"data":
            data = body
        pos += 8 + size + (size & 1)
    if not fmt or data is None or fmt[1] < 1:
        return None
    kind, ch, sr, bits = fmt[0], fmt[1], fmt[2], fmt[5]
    if sr < 1:
        raise AudioError(f"{path}: the WAV header says sample rate {sr}")
    w = bits // 8
    if w and len(data) % w:
        data = data[:len(data) // w * w]
    if kind == 1 and bits in (8, 16, 24, 32):
        if w == 1:
            vals = [(b - 128) / 128 for b in data]
        elif w == 3:
            vals = [int.from_bytes(data[i:i + 3], "little", signed=True) / 8388608 for i in range(0, len(data), 3)]
        else:
            inv = 1.0 / 2 ** (bits - 1)  # a power of two: v * inv equals v / 2**(bits-1) exactly, without a pow() per sample
            vals = [v * inv for v in struct.unpack(f"<{len(data) // w}{'h' if w == 2 else 'i'}", data)]
    elif kind == 3 and bits in (32, 64):
        vals = list(struct.unpack(f"<{len(data) // w}{'f' if w == 4 else 'd'}", data))
    else:
        return None
    return vals, sr, ch


def to_mono(vals, ch):
    if ch == 2:  # the common case, without a slice per frame
        return [(a + b) / 2 for a, b in zip(vals[::2], vals[1::2])]
    return [sum(vals[i:i + ch]) / ch for i in range(0, len(vals) - ch + 1, ch)] if ch > 1 else vals


def read_wav(path):
    """Any audio file -> (mono samples, sample rate, channels). PCM and float WAV are read natively, the rest via ffmpeg."""
    got = riff_pcm(path)
    if not got:  # ADPCM WAV, OGG, MP3...
        return ffmpeg_decode(path)
    return to_mono(got[0], got[2]), got[1], got[2]


def resample(x, sr, to):
    """Windowed-sinc resampler (Blackman, 32 zero crossings each side, cutoff 97% of the lower Nyquist): going down
    aliases below -55 dB from 23 kHz up (22.5 kHz returns at -30 dB), going up leaves images about -95 dB down, rising to -23..-34 dB right at the old Nyquist. Kernels are tabled per output phase, so it is exact for
    rational ratios (48000 -> 44100 is 160:147) and fast enough for hits and loops."""
    if not x or sr == to:
        return list(x)
    g = math.gcd(sr, to)
    a, b = sr // g, to // g  # `a` input samples per `b` output samples
    if b > 4096:  # odd rates: quantize the phase: pitch error under 0.01 % near 44.1 kHz,
        # up to ~0.05 % (0.8 cent) for an 11 kHz source
        a, b = round(sr / to * 4096), 4096
    wc = min(1.0, b / a) * 0.97  # cutoff as a fraction of the input Nyquist
    h = int(32 / wc) + 1
    tables = []
    for ph in range(b):
        w = []
        for j in range(-h + 1, h + 1):
            d = j - ph / b
            t = wc * d
            s = wc * (math.sin(math.pi * t) / (math.pi * t) if t else 1.0)
            w.append(s * (0.42 + 0.5 * math.cos(math.pi * d / h) + 0.08 * math.cos(2 * math.pi * d / h)) if abs(d) < h else 0.0)
        tot = sum(w)
        tables.append([v / tot for v in w])  # unity gain at DC
    xp = [0.0] * h + list(x) + [0.0] * (h + 1)
    out = []
    for i in range(int((len(x) - 1) * b / a) + 1):
        k, ph = divmod(i * a, b)
        out.append(sum(map(operator.mul, tables[ph], xp[k + 1:k + 1 + 2 * h])))
    return out


def read_wav_at(path, to):
    """Mono samples at `to` Hz. WAV it can read is resampled here, so a render is the same on every machine;
    only what is not PCM/float WAV (OGG, MP3...) goes through ffmpeg."""
    got = riff_pcm(path)
    if got is None:
        return ffmpeg_decode(path, to)[0]
    return resample(to_mono(got[0], got[2]), got[1], to)


def biquad(x, b, a):
    b0, b1, b2 = (v / a[0] for v in b)
    a1, a2 = a[1] / a[0], a[2] / a[0]
    x1 = x2 = y1 = y2 = 0.0
    out = []
    for v in x:
        y = b0 * v + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, v, y1, y
        out.append(y)
    return out


def lufs(mean_square):
    return -0.691 + 10 * math.log10(mean_square) if mean_square > 0 else -120.0


def kweight(x, sr):
    """BS.1770 K-weighting: high-shelf +4 dB at 1.5 kHz, then high-pass at 38 Hz."""
    A = 10 ** (4.0 / 40)
    w = 2 * math.pi * 1500 / sr
    al = math.sin(w) / (2 * 0.7071)
    c, sa = math.cos(w), 2 * math.sqrt(A) * al
    y = biquad(x, (A * ((A + 1) + (A - 1) * c + sa), -2 * A * ((A - 1) + (A + 1) * c), A * ((A + 1) + (A - 1) * c - sa)),
               ((A + 1) - (A - 1) * c + sa, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - sa))
    w = 2 * math.pi * 38 / sr
    al, c = math.sin(w) / (2 * 0.5), math.cos(w)
    return biquad(y, ((1 + c) / 2, -(1 + c), (1 + c) / 2), (1 + al, -2 * c, 1 - al))


def loudness(x, sr, y=None):
    """BS.1770 K-weighted loudness in LUFS (gated; ungated if shorter than 400 ms)."""
    y = y or kweight(x, sr)
    size, step = int(0.4 * sr), int(0.1 * sr)
    if len(y) < size:
        return lufs(sum(v * v for v in y) / max(len(y), 1))
    blocks = [sum(v * v for v in y[i:i + size]) / size for i in range(0, len(y) - size + 1, step)]
    blocks = [b for b in blocks if lufs(b) > -70]
    if not blocks:
        return -120.0
    rel = lufs(sum(blocks) / len(blocks)) - 10
    blocks = [b for b in blocks if lufs(b) > rel]
    return lufs(sum(blocks) / len(blocks))


def momentary_max(y, sr):
    """Loudest 400 ms window of a K-weighted signal (BS.1770 momentary loudness), in LUFS.
    Most SFX are shorter than the 3 s short-term window, so this is the 'how loud does it hit' number."""
    size, step = int(0.4 * sr), int(0.1 * sr)
    y = list(y) + [0.0] * max(0, size - len(y))
    acc = [0.0]
    for v in y:
        acc.append(acc[-1] + v * v)
    return lufs(max((acc[i + size] - acc[i]) / size for i in range(0, len(y) - size + 1, step)))


def true_peak(x, over=4, taps=8):
    """Peak after 4x windowed-sinc upsampling (BS.1770 Annex 2 idea). Catches inter-sample overs that clip
    once the WAV is encoded to OGG/MP3 or resampled, even when every stored sample is under the ceiling."""
    peak = max((abs(v) for v in x), default=0.0)
    best, n = peak, len(x)
    span = range(-taps + 1, taps + 1)
    kernels = []
    for p in range(1, over):
        f = p / over
        kernels.append([(math.sin(math.pi * (f - k)) / (math.pi * (f - k))) * (0.5 + 0.5 * math.cos(math.pi * (f - k) / taps))
                        for k in span])
    for i in range(n - 1):
        if abs(x[i]) < 0.5 * peak and abs(x[i + 1]) < 0.5 * peak:
            continue  # an inter-sample over only happens next to loud samples
        lo, hi = i - taps + 1, i + taps + 1
        seg = x[max(lo, 0):min(hi, n)]
        off = max(lo, 0) - lo
        for kern in kernels:
            s = sum(a * b for a, b in zip(seg, kern[off:]))
            best = max(best, abs(s))
    return best


def envelope_stats(x, sr, hop_s=0.005):
    """Attack and decay of the loudest event (10%->90% rise, then peak -> 40 dB down), onset count and times (s)."""
    hop = max(1, int(hop_s * sr))
    pw = [sum(v * v for v in x[i:i + hop]) / hop for i in range(0, len(x), hop)]
    env = [math.sqrt(p) for p in pw]
    pk = max(env)
    ip = env.index(pk)
    i10 = ip
    while i10 > 0 and env[i10 - 1] >= 0.1 * pk:
        i10 -= 1
    i90 = next(i for i in range(i10, ip + 1) if env[i] >= 0.9 * pk)
    floor = pk * 10 ** (-40 / 20)
    end = next((i for i in range(ip, len(env)) if env[i] < floor), len(env))
    # Onsets. A 5 ms frame is shorter than a cycle below 200 Hz and wobbles on booms and narrow noise, so the slow
    # rule reads the power over the last 25 ms (stepping 5 ms). Fast strikes are read on the 5 ms frames themselves.
    win = max(1, round(0.025 / hop_s))  # frames in the 25 ms level
    fall = max(1, round(0.02 / hop_s))  # frames of steady fall before a fast strike's dip
    lvl = [sum(pw[max(0, i - win + 1):i + 1]) / win for i in range(len(pw))]
    db = lambda d: 10 ** (d / 10)  # dB -> power ratio
    gate = pk * pk * db(-30)
    # `low` is the baseline a hit must clear. While the level is still rising after a hit it holds the running top;
    # once the level has fallen 4 dB below that top (the hit's peak), it holds the lowest level since.
    hits, low, last, rising, top = 0, 0.0, -10 ** 9, False, 0.0
    times = []  # s, one per hit
    for i, (p, e) in enumerate(zip(pw, lvl)):
        # Slow rule: the 25 ms level is within 30 dB of the loudest frame and 6 dB over the baseline.
        slow = e > gate and e > db(6) * low
        click = strike = False
        if i > fall + 2:  # the dip d is i-1 or i-2 and the fall check reads back to pw[d - fall]: keep that >= 0
            d = i - 1 if pw[i - 1] <= pw[i - 2] else i - 2  # the dip: the lower of the two frames before this one
            fell = all(pw[j] <= pw[j - 1] for j in range(d - fall + 1, d + 1))  # 20 ms of steady fall into the dip
            # A click: the frame is 20 dB over the 25 ms level at the dip, i.e. it comes out of near-silence.
            click = p > db(20) * lvl[d]
            # A fast strike: 6 dB over the dip after a steady fall, 3 dB over the 25 ms level there (a beat inside
            # a ring is not enough), and no more than 15 dB under the loudest frame since the last hit.
            strike = fell and p > db(6) * pw[d] and p > db(3) * lvl[d] and p > db(-15) * top
        hit = slow or (p > gate and (click or strike))  # the 30 dB gate on the frame applies to the fast rules
        if hit and i - last >= 0.03 / hop_s:
            # Restart the baseline at this level: after a fast strike the 25 ms level is still low, and following
            # it up from there keeps the strike's own rise from counting again 30 ms later.
            hits, last, rising, top, low = hits + 1, i, True, 0.0, e
            times.append(i * hop_s)
        top = max(top, p)
        rising = rising and e >= db(-4) * low
        low = max(low, e) if rising else min(low, e)
    return {"attack_ms": (i90 - i10) * hop_s * 1000, "decay_ms": (end - ip) * hop_s * 1000, "hits": hits,
            "hit_times": times}


def pitch_track(x, sr, fmin=60.0, fmax=3000.0, max_frames=60, bests=None):
    """YIN pitch track -> [(time s, Hz), ...] over the frames where a pitch is clear. Noise gives few or none.
    `bests`, if a list, collects every loud frame's best CMNDF (0 = perfectly periodic, ~1 = noise)."""
    d = max(1, int(sr // 11025))
    if d > 1:  # anti-alias, then decimate to ~11 kHz: fast enough in pure Python, fine up to fmax
        w = 2 * math.pi * min(fmax * 1.3, 0.45 * sr / d) / sr
        al, c = math.sin(w) / (2 * 0.7071), math.cos(w)
        lp = (((1 - c) / 2, 1 - c, (1 - c) / 2), (1 + al, -2 * c, 1 - al))
        x = biquad(biquad(x, *lp), *lp)[::d]
    s = sr / d
    W = int(s / fmin) + 1
    tmin = max(2, int(s / fmax))
    hop = max(1, int(0.01 * s))
    starts = list(range(0, len(x) - 2 * W, hop))
    if not starts:
        return []
    loud = max(sum(v * v for v in x[st:st + W]) for st in starts)
    starts = [st for st in starts if sum(v * v for v in x[st:st + W]) > loud * 1e-3]  # within 30 dB of the loudest
    starts = starts[::max(1, len(starts) // max_frames)]
    track = []
    for st in starts:
        a, seg = x[st:st + W], x[st:st + 2 * W]
        diff = [sum((p - q) ** 2 for p, q in zip(a, seg[tau:tau + W])) for tau in range(W)]
        run, cmn = 0.0, [1.0]
        for tau in range(1, W):
            run += diff[tau]
            cmn.append(diff[tau] * tau / run if run else 1.0)
        best = min(cmn[tmin:W - 1])
        if bests is not None:
            bests.append(best)
        if best > 0.3:
            continue  # no clear period: noise or a chord

        def hz(tau):  # walk down to the dip's bottom, then refine it with a parabola
            while tau + 1 < W - 1 and cmn[tau + 1] < cmn[tau]:
                tau += 1
            a0, b0, c0 = cmn[tau - 1], cmn[tau], cmn[tau + 1]
            den = a0 - 2 * b0 + c0
            off = 0.5 * (a0 - c0) / den if den else 0.0
            return s / (tau + (off if abs(off) <= 1 else 0.0))  # a flat or odd dip can throw the parabola far off

        f = hz(next((t for t in range(tmin, W - 1) if cmn[t] < 0.15), cmn.index(best, tmin)))
        # Two notes at once (G6 over C6's ringing tail) repeat only at a common sub-multiple (C5): take the
        # highest shorter period that fits nearly as well. Not an octave of f, though: that is the same note's
        # own harmonic (FM bells, ~11 samples a period here, can't tell it from the note) or an octave leap.
        f = max((g for g in (hz(t) for t in range(tmin + 1, W - 1)
                             if cmn[t] < best + 0.3 and cmn[t] <= cmn[t - 1] and cmn[t] < cmn[t + 1])
                 if g > f * 1.06 and not octave(g / f, 0.5)), default=f)
        r = track[-1][1] / f if track else 1
        p = int(s / track[-1][1]) if track else 0  # the last note's period, in samples
        if r > 2.5 and abs(12 * math.log2(r / round(r))) < 0.5 and not octave(r, 0.5) \
                and min(cmn[max(tmin, p - 1):p + 2] or [9]) < 0.8:  # ...and that period still fits this frame
            f = track[-1][1]  # 3, 5, 6... times below the last note: its tail mixed with another, still that note
        if f > 0:
            track.append(((st + W / 2) / s, f))
    return snap_octaves(track)


def octave(r, tol):
    """True if the ratio r is a whole number of octaves (not 0), give or take `tol` semitones."""
    o = round(math.log2(r))
    return o != 0 and abs(12 * (math.log2(r) - o)) < tol


def snap_octaves(track):
    """Move a lone frame an octave (or two) off both neighbours, which agree with each other, back in line.
    The first and last frames are never moved: one side can't tell a slip from a real octave leap."""
    out = list(track)
    for i in range(1, len(track) - 1):
        a, f, b = track[i - 1][1], track[i][1], track[i + 1][1]
        if abs(12 * math.log2(a / b)) < 2 and octave(a / f, 1.5):
            out[i] = (track[i][0], f * 2 ** round(math.log2(a / f)))
    return out


def pitch_shape(track, bests=()):
    """Net pitch movement in semitones (median of the last quarter vs the first), or None if untracked.
    {"pitch_poly": True} for a chord or stacked notes (8+ frames): the loud frames are only half periodic
    (`bests` from pitch_track), or single frames keep jumping off their neighbours to unrelated pitches."""
    import statistics
    if len(track) < 3:
        return None
    st = [12 * math.log2(f / 440) for _, f in track]
    # a frame off both neighbours the same way; an octave off is a tracking slip, not a second note
    spikes = sum((b - a) * (b - c) > 0 and min(abs(b - a), abs(b - c)) > 1.5 and not octave(2 ** ((b - a) / 12), 1.5)
                 for a, b, c in zip(st, st[1:], st[2:]))
    if len(st) >= 8 and ((bests and statistics.median(bests) > 0.2) or spikes >= 0.15 * (len(st) - 2)):
        return {"pitch_poly": True}
    k = max(1, len(st) // 4)
    a, b = statistics.median(st[:k]), statistics.median(st[-k:])
    return {"pitch_st": b - a, "pitch_from": 440 * 2 ** (a / 12), "pitch_to": 440 * 2 ** (b / 12)}


def loop_seam(x):
    """How far the wrap point (last sample -> first) jumps off the waveform's own path,
    compared with the file's 99th-percentile step. A seamless loop scores about 1 or below."""
    if len(x) < 4:
        return 0.0
    jump = abs(x[0] - (2 * x[-1] - x[-2]))
    steps = sorted(abs(x[i + 1] - (2 * x[i] - x[i - 1])) for i in range(1, len(x) - 1))
    return jump / max(steps[int(0.99 * (len(steps) - 1))], 1e-4)


def wav_loop(path):
    """(start, end) sample frames of the first loop in a WAV's smpl chunk, or None."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    i = 12
    while i + 8 <= len(data):
        tag, size = data[i:i + 4], struct.unpack("<I", data[i + 4:i + 8])[0]
        if tag == b"smpl" and size >= 60 and struct.unpack("<I", data[i + 36:i + 40])[0]:
            return struct.unpack("<II", data[i + 52:i + 60])
        i += 8 + size + (size & 1)
    return None


def fft(a):
    n = len(a)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            a[i], a[j] = a[j], a[i]
    m = 2
    while m <= n:
        tw = [cmath.exp(-2j * math.pi * k / m) for k in range(m // 2)]
        for k in range(0, n, m):
            for t in range(m // 2):
                u, v = a[k + t], a[k + t + m // 2] * tw[t]
                a[k + t], a[k + t + m // 2] = u + v, u - v
        m <<= 1
    return a


def spectrogram(x, cols, size=512):
    """`cols` power spectra (size/2 bins each), Hann-windowed, evenly spread over x."""
    win = [0.5 - 0.5 * math.cos(2 * math.pi * i / size) for i in range(size)]
    out = []
    for c in range(cols):
        mid = int((c + 0.5) * len(x) / cols)
        frame = [complex(x[i] * win[k]) if 0 <= (i := mid - size // 2 + k) < len(x) else 0j for k in range(size)]
        out.append([abs(v) ** 2 for v in fft(frame)[: size // 2]])
    return out


PITCH_SHAPES = ("rising", "falling", "steady")
# ids for expect.allow / --allow: WARNs that are the design, not a mistake (FAILs can't be allowed)
WARNS = ("peak", "seam", "clicks", "dc", "silence", "tail", "flat", "air", "harsh", "untracked", "poly", "ref")


def analyze(x, sr, expect=None, loop=False, pitch_x=None):
    """Metrics + (level, message) findings. `expect` holds [lo, hi] ranges for numeric metrics,
    plus "pitch": rising | falling | steady, and "allow": WARN ids (WARNS) to let through.
    "ref": a ref_load() dict (compare against it, see ref_compare), "ref_distance": WARN above this distance.
    `loop` checks the wrap point instead of the end fades.
    `pitch_x`: track pitch on this signal instead (the patch's "lead" layers rendered alone)."""
    m, issues = {}, []
    n = len(x)
    peak = max((abs(v) for v in x), default=0.0)
    m["duration"] = n / sr
    if peak == 0:
        return m, [("FAIL", "file is silent")]
    rms = math.sqrt(sum(v * v for v in x) / n)
    m["peak_db"] = 20 * math.log10(peak)
    m["true_peak_db"] = 20 * math.log10(true_peak(x))
    m["crest_db"] = m["peak_db"] - 20 * math.log10(rms)
    m["dc"] = sum(x) / n
    y = kweight(x, sr)
    m["lufs"] = loudness(x, sr, y)
    m["mmax"] = momentary_max(y, sr)
    m.update(envelope_stats(x, sr))
    bests = []
    m.update(pitch_shape(pitch_track(x if pitch_x is None else pitch_x, sr, bests=bests), bests) or {})
    m["pitch_lead"] = pitch_x is not None
    if loop:
        m["seam"] = loop_seam(x)
    m["lead_ms"] = 1000 * next(i for i, v in enumerate(x) if abs(v) > peak * 0.01) / sr
    m["tail_ms"] = 1000 * (n - 1 - max(i for i, v in enumerate(x) if abs(v) > peak * 1e-3)) / sr

    run = clipped = 0
    for v in x:
        run = run + 1 if abs(v) >= 0.999 else 0
        clipped += run == 3

    size = 512
    power = [sum(col) for col in zip(*spectrogram(x, 48, size))]
    total = sum(power) or 1.0
    hz = [b * sr / size for b in range(len(power))]

    def band(lo, hi):
        return sum(p for p, f in zip(power, hz) if lo <= f < hi) / total

    m["centroid"] = sum(p * f for p, f in zip(power, hz)) / total
    m["low"], m["harsh"], m["air"] = band(0, 80), band(2000, 5000), band(16000, sr)

    expect = expect or {}
    allowed = {}

    def warn(key, msg):
        if key in expect.get("allow", ()):
            allowed[key] = True
        else:
            issues.append(("WARN", msg))

    if clipped:
        issues.append(("FAIL", f"{clipped} clipped run(s): lower gain"))
    if m["peak_db"] > -0.9:
        warn("peak", "peak above -1 dBFS ceiling")
    elif m["true_peak_db"] > -0.9:
        warn("peak", f"true peak {m['true_peak_db']:.1f} dBTP: inter-sample overs, will clip after OGG/MP3 encoding")
    if loop:
        if m["seam"] > 2:
            warn("seam", f"loop seam jumps {m['seam']:.1f}x the largest normal step: audible click on every repeat")
    elif abs(x[0]) > 0.02 or abs(x[-1]) > 0.02:
        warn("clicks", "starts/ends off zero: click risk, add attack/release fade")
    if abs(m["dc"]) > 0.01:
        warn("dc", "DC offset: high-pass at 20-40 Hz")
    if m["lead_ms"] > 10 and "lead_ms" not in expect and not loop:
        warn("silence", f"{m['lead_ms']:.0f} ms leading silence: trim, it reads as input lag")
    if m["tail_ms"] > 100 and "tail_ms" not in expect and not loop:
        warn("tail", f"{m['tail_ms']:.0f} ms silent tail: trim")
    if m["crest_db"] < 6:
        warn("flat", "crest < 6 dB: flat/droning, needs an envelope with a transient")
    if m["air"] > 0.05:
        warn("air", f"{m['air']:.0%} energy above 16 kHz: aliasing or hiss, low-pass 8-12 kHz")
    if m["harsh"] > 0.5:
        warn("harsh", f"{m['harsh']:.0%} energy in 2-5 kHz: harsh, ear-fatiguing")
    m["pitch"] = "polyphonic" if m.pop("pitch_poly", False) else shape(m.get("pitch_st"))
    if expect.get("ref"):
        m["ref_line"], m["ref_distance"], m["ref_power"] = ref_compare(x, sr, m, expect["ref"])
        limit = expect.get("ref_distance")
        if limit is not None and m["ref_distance"] > limit:
            warn("ref", f"distance {m['ref_distance']:.1f} is over the limit {limit:g}: move the render toward the reference (see the ref line)")
    for key, want in expect.items():
        if key == "pitch":
            if m["pitch"] == "polyphonic":
                warn("poly", "pitch polyphonic: expect.pitch not checked; " + (
                    "the lead layers are a chord themselves, mark only the melody" if pitch_x is not None
                    else 'mark the melody layer "lead"'))
            elif m["pitch"] is None:
                warn("untracked", f"expected pitch {want}, but no clear pitch to track (noise or too short)")
            elif m["pitch"] != want:
                issues.append(("FAIL", f"pitch is {m['pitch']} ({m['pitch_st']:+.1f} st), expected {want}"))
        elif key in m and key != "ref_distance":
            lo, hi = want
            if not lo <= m[key] <= hi:
                issues.append(("FAIL", f"{key} {m[key]:.3g} outside expected {lo}..{hi}"))
    if not any(lv in ("WARN", "FAIL") for lv, _ in issues):
        issues.append(("OK", f"(allowed: {', '.join(allowed)})" if allowed else "no problems found"))
    return m, issues


def shape(st):
    """Net semitone movement -> rising / falling / steady (None if the pitch couldn't be tracked)."""
    if st is None:
        return None
    return "rising" if st >= 1 else "falling" if st <= -1 else "steady"


def report(path, m, issues, name=None):
    """`name` replaces the file name in the header (doctor.py shows folders when names clash)."""
    if "peak_db" not in m:
        return f"{path}\n  " + "\n  ".join(f"{lv} {msg}" for lv, msg in issues)
    pitch = ("pitch polyphonic (a chord or stacked notes)" if m.get("pitch") == "polyphonic" else
             f"pitch {m['pitch']} {m['pitch_st']:+.1f} st ({m['pitch_from']:.0f}->{m['pitch_to']:.0f} Hz)"
             if m.get("pitch") else "pitch untracked (noise or too short)") + (" (lead)" if m.get("pitch_lead") else "")
    lines = [
        f"{name or os.path.basename(path)}  {m['duration']:.3f}s",
        f"  peak {m['peak_db']:.1f} dBFS (true {m['true_peak_db']:.1f}) | {m['lufs']:.1f} LUFS (max momentary {m['mmax']:.1f})"
        f" | crest {m['crest_db']:.1f} dB | centroid {m['centroid']:.0f} Hz",
        f"  energy <80Hz {m['low']:.0%} | 2-5kHz {m['harsh']:.0%} | >16kHz {m['air']:.1%} | silence {m['lead_ms']:.0f} ms",
        f"  attack {m['attack_ms']:.0f} ms | decay {m['decay_ms']:.0f} ms | hits {m['hits']} | {pitch}"
        + (f" | loop seam {m['seam']:.1f}" if "seam" in m else ""),
    ]
    if "ref_line" in m:
        lines.append("  " + m["ref_line"])
    return "\n".join(lines + [f"  {lv} {msg}" for lv, msg in issues])


def set_report(results, tolerance=1.5):
    """Loudness spread across a set (variants, one sound family). Files more than `tolerance` dB
    from the set's median LUFS stand out when the game plays them in turn. `results` names are shown as given."""
    import statistics
    vals = {p: m["lufs"] for p, m in results if "lufs" in m}
    if len(vals) < 2:
        return ""
    mid = statistics.median(vals.values())
    out = [f"set: {len(vals)} files, median {mid:.1f} LUFS, spread {max(vals.values()) - min(vals.values()):.1f} dB"]
    odd = [(p, v - mid) for p, v in vals.items() if abs(v - mid) > tolerance]
    out += [f"  WARN {p} is {d:+.1f} dB off the set: change its gain by {-d:+.1f} dB" for p, d in odd]
    return "\n".join(out + ([] if odd else [f"  OK every file within {tolerance} dB of the median"]))


REF_SIZE = 2048
# regions the ref line talks about: (upper edge Hz, wording, True if the wording is bright/dark)
REGIONS = [(200, "below 200 Hz", False), (800, "at 200-800 Hz", False), (3000, "at 0.8-3 kHz", False),
           (8000, "at 3-8 kHz", True), (float("inf"), "above 8 kHz", True)]


def avg_spectrum(x, size=REF_SIZE, frames=32):
    """Average power spectrum of the audible part of x (leading/trailing silence trimmed)."""
    peak = max(abs(v) for v in x)
    a = next(i for i, v in enumerate(x) if abs(v) > peak * 0.01)
    b = max(i for i, v in enumerate(x) if abs(v) > peak * 1e-3) + 1
    return [sum(col) for col in zip(*spectrogram(x[a:b], frames, size))]


def third_octaves(power, sr, size=REF_SIZE):
    """{center Hz: dB} per 1/3 octave from 63 Hz up to just under Nyquist: mean power per FFT bin in the band.
    A band with no FFT bin is skipped."""
    out, i, df = {}, 0, sr / size
    while True:
        c = 63 * 2 ** (i / 3)
        lo, hi = c / 2 ** (1 / 6), c * 2 ** (1 / 6)
        i += 1
        if hi > sr / 2 * 0.98:
            return out
        p = [v for k, v in enumerate(power) if lo <= k * df < hi]
        if p:
            out[c] = 10 * math.log10(sum(p) / len(p) + 1e-20)


def median(vals):
    v = sorted(vals)
    return (v[(len(v) - 1) // 2] + v[len(v) // 2]) / 2


def band_gaps(power, sr, ref_power, ref_sr, seconds):
    """[(center Hz, dB gap)] render minus ref over the bands both have. The level match is the median gap, not
    total power: energy outside the shared bands (sub-bass, a different sample rate) can't tilt every band.
    Bands whose bandwidth x `seconds` is under 4 are not reported (noise seed variation) but still
    count for the median, so a short click's lowpass slope can't pull the level match."""
    min_hz = 4 / (0.232 * max(seconds, 1e-3))
    a, b = third_octaves(power, sr), third_octaves(ref_power, ref_sr)
    raw = [(c, a[c] - b[c]) for c in a if c in b]
    if not raw:
        return []
    mid = median(d for _, d in raw)
    return [(c, max(-20.0, min(20.0, d - mid))) for c, d in raw if c >= min_hz]


def ref_load(path):
    """Read the reference once: {"path", "sr", "m", "power"}. Exits with a clear message when unusable."""
    if not os.path.isfile(path):
        sys.exit(f"reference file not found: {path}")
    try:
        x, sr, _ = read_wav(path)
    except (OSError, AudioError) as ex:
        sys.exit(str(ex))
    m, _ = analyze(x, sr)
    if "peak_db" not in m:
        sys.exit(f"reference {path}: the file is silent")
    return {"path": path, "sr": sr, "m": m, "power": avg_spectrum(x)}


def _octs(a, b, floor):
    return math.log2(max(a, floor) / max(b, floor))


def ref_compare(x, sr, m, ref):
    """How the render differs from the reference. Returns (line, distance, power of the render).

    distance = RMS over the shared 1/3-octave bands (from 63 Hz) of the dB gap in the average spectrum,
    after removing the median gap (the level match), plus penalties (each capped at 4):
    decay 2 per octave (factor 2) of length difference, attack 1 per octave, audible duration 1 per octave,
    hits 1 per hit of difference, pitch direction mismatch (both tracked) 2.  0 = same character; ~3 close, 6+ far.
    The line lists up to 4 of the biggest gaps, always as "the render is ... than the ref"."""
    rm = ref["m"]
    power = avg_spectrum(x)
    d_a, d_b = (mm["duration"] * 1000 - mm["lead_ms"] - mm["tail_ms"] for mm in (m, rm))  # audible length, ms
    gaps = band_gaps(power, sr, ref["power"], ref["sr"], min(d_a, d_b) / 1000)
    rms = math.sqrt(sum(d * d for _, d in gaps) / len(gaps)) if gaps else 0.0

    cands = []  # (score in dB-equivalents, text)
    lo = 0
    for hi, name, bright in REGIONS:
        d = [g for c, g in gaps if lo <= c < hi]
        lo = hi
        if d and abs(sum(d) / len(d)) >= 2.5:
            v = sum(d) / len(d)
            word = ("brighter" if v > 0 else "darker") if bright else ("more" if v > 0 else "less")
            cands.append((abs(v), f"{abs(v):.0f} dB {word} {name}"))
    pen = 0.0

    def ratio(key, label, floor_ms, per, min_ms, min_ratio, up, down):
        nonlocal pen
        a, b = m[key], rm[key]
        o = _octs(a, b, floor_ms)
        pen += min(4.0, per * abs(o))
        if abs(a - b) >= min_ms and abs(o) >= math.log2(min_ratio):
            cands.append((2 * per * abs(o), f"{label} {abs(a - b):.0f} ms {up if a > b else down}"))

    ratio("decay_ms", "decay", 10, 2, 40, 1.4, "longer", "shorter")
    ratio("attack_ms", "attack", 2, 1, 8, 2, "slower", "faster")
    o = _octs(d_a, d_b, 50)
    pen += min(4.0, abs(o))
    if abs(d_a - d_b) >= 80 and abs(o) >= math.log2(1.4):
        cands.append((3 * abs(o), f"{abs(d_a - d_b) / 1000:.2f} s {'longer' if d_a > d_b else 'shorter'} overall"))
    if m["hits"] != rm["hits"]:
        n = m["hits"]
        pen += min(4.0, abs(n - rm["hits"]))
        k = abs(n - rm["hits"])
        cands.append((3 * k, f"{n} hit{'s' * (n != 1)} vs {rm['hits']} ({k} too {'few' if n < rm['hits'] else 'many'})"))
    pa, pb = m.get("pitch"), rm.get("pitch")
    if pa in PITCH_SHAPES and pb in PITCH_SHAPES and pa != pb:
        pen += 2
        cands.append((4, f"pitch {pa} vs {pb}"))
    dist = rms + pen
    top = [t for _, t in sorted(cands, key=lambda c: -c[0])[:4]]
    return f"ref: {' | '.join(top) if top else 'close match'} | distance {dist:.1f}", dist, power


COLORS = [(0, 0, 0), (40, 0, 110), (190, 30, 70), (250, 150, 0), (255, 255, 210)]


def color(t):
    t = min(max(t, 0.0), 1.0) * (len(COLORS) - 1)
    i = min(int(t), len(COLORS) - 2)
    f = t - i
    return bytes(int(a + (b - a) * f) for a, b in zip(COLORS[i], COLORS[i + 1]))


def ref_panel(power, sr, ref_power, ref_sr, rows_hz, width=120, span=60.0):
    """Right-hand strip, one pixel row per spectrogram row (same log-frequency axis): render in orange,
    ref in cyan, level in dB (matched by the median gap like the ref line, the right edge = the louder peak)."""
    def curve(pw, rate):  # dB per row (mean power per bin); None above the file's own Nyquist
        df = rate / (2 * len(pw))
        out = []
        for f in rows_hz:
            if f > rate / 2 * 0.98:
                out.append(None)
                continue
            v = [p for k, p in enumerate(pw) if f / 2 ** (1 / 6) <= k * df < f * 2 ** (1 / 6)] or [pw[min(int(f / df), len(pw) - 1)]]
            out.append(10 * math.log10(sum(v) / len(v) + 1e-20))
        return out
    cur = [curve(power, sr), curve(ref_power, ref_sr)]
    both = [a - b for a, b in zip(*cur) if a is not None and b is not None]
    mid = median(both) if both else 0.0  # the same level match as band_gaps
    cur[0] = [None if v is None else v - mid for v in cur[0]]
    top = max(v for c in cur for v in c if v is not None)
    xs = [[None if v is None else min(width - 1, max(0, int((v - top + span) / span * (width - 1)))) for v in c] for c in cur]
    paint = [bytes((255, 150, 0)), bytes((0, 210, 255))]
    out = []
    for r in range(len(rows_hz)):
        row = [bytes((16, 16, 24))] * width
        for xc, rgb in zip(xs, paint):
            if xc[r] is None:
                continue
            prev = xc[max(r - 1, 0)] if xc[max(r - 1, 0)] is not None else xc[r]
            for px in range(min(xc[r], prev), max(xc[r], prev) + 1):
                row[px] = rgb
        out.append(b"".join(row))
    return out


def write_png(x, sr, path, cols=400, wave_h=48, spec_h=200, size=512, ref=None):
    """`ref`: (render power, ref dict) from ref_compare/ref_load, adds the overlaid-spectra strip on the right."""
    spec = spectrogram(x, cols, size)
    db = [[10 * math.log10(p + 1e-12) for p in col] for col in spec]
    top = max(max(col) for col in db)
    nyq, fmin = sr / 2, 50.0
    rows_hz = [fmin * (nyq / fmin) ** ((spec_h - 1 - r) / (spec_h - 1)) for r in range(spec_h)]
    grid = {min(range(spec_h), key=lambda r: abs(rows_hz[r] - g)) for g in (100, 1000, 10000) if g < nyq}

    chunk = len(x) / cols
    peaks = [max((abs(v) for v in x[int(c * chunk):int((c + 1) * chunk) + 1]), default=0) for c in range(cols)]
    ticks = {int(t * cols / (len(x) / sr)) for t in [i * 0.1 for i in range(int(len(x) / sr / 0.1) + 1)]}

    rows = []
    for r in range(wave_h):
        amp = abs(r - wave_h / 2) / (wave_h / 2)
        rows.append(b"".join(
            b"\xff\xff\xff" if c in ticks and r >= wave_h - 4 else
            b"\x60\xc0\xff" if peaks[c] >= amp else b"\x10\x10\x18" for c in range(cols)))
    for r in range(spec_h):
        b = min(int(rows_hz[r] * size / sr), size // 2 - 1)
        rows.append(b"".join(
            b"\x90\x90\x90" if r in grid and c % 4 < 2 else color((db[c][b] - top + 80) / 80) for c in range(cols)))

    def chunk_(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    h, w = wave_h + spec_h, cols
    if ref:
        panel = ref_panel(ref[0], sr, ref[1]["power"], ref[1]["sr"], rows_hz)
        blank = bytes((16, 16, 24)) * (len(panel[0]) // 3)
        rows = [r + blank for r in rows[:wave_h]] + [r + p for r, p in zip(rows[wave_h:], panel)]
        w = cols + len(panel[0]) // 3
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk_(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk_(b"IDAT", zlib.compress(b"".join(b"\x00" + row for row in rows), 9)) + chunk_(b"IEND", b""))


RANGES = ("duration", "centroid", "lufs")


def glue_ranges(argv):
    """`--lufs -20:-14` -> `--lufs=-20:-14`: argparse takes a value that starts with '-' for another flag."""
    out = []
    for i, a in enumerate(argv):
        if i and argv[i - 1] in [f"--{k}" for k in RANGES]:
            out[-1] += "=" + a
        else:
            out.append(a)
    return out


def main():
    getattr(sys.stdout, "reconfigure", lambda **k: None)(errors="replace")  # paths may hold characters a console cannot print; a captured stdout has no reconfigure
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--png", action="store_true")
    ap.add_argument("--png-dir", metavar="DIR", help="write the PNGs here (implies --png), not next to the audio")
    for key in RANGES:
        ap.add_argument(f"--{key}", metavar="A:B")
    ap.add_argument("--pitch", choices=PITCH_SHAPES, help="FAIL unless the pitch moves this way")
    ap.add_argument("--loop", action="store_true", help="check the wrap point (automatic for WAVs with a smpl loop)")
    ap.add_argument("--set", action="store_true", help="also compare loudness across the files (variants, one family)")
    ap.add_argument("--ref", metavar="FILE", help="compare against this example sound: how the files differ (brightness, low end, decay, hits), one line each")
    ap.add_argument("--ref-distance", type=float, metavar="MAX", help="with --ref: WARN (id ref) when the distance is above MAX")
    ap.add_argument("--allow", metavar="ID,ID", help=f"let these WARNs through: {', '.join(WARNS)}")
    args = ap.parse_args(glue_ranges(sys.argv[1:]))
    expect = {}
    for k in RANGES:
        if getattr(args, k) is not None:
            try:
                lo, hi = (float(v) for v in getattr(args, k).split(":"))
            except ValueError:
                ap.error(f"--{k} expects A:B (two numbers, e.g. 0.1:0.5), got {getattr(args, k)!r}")
            expect[k] = [lo, hi]
    if args.pitch:
        expect["pitch"] = args.pitch
    if args.allow:
        expect["allow"] = [a.strip() for a in args.allow.split(",") if a.strip()]
        if set(expect["allow"]) - set(WARNS):
            ap.error(f"--allow: unknown id(s) {', '.join(sorted(set(expect['allow']) - set(WARNS)))}, use {', '.join(WARNS)}")

    if args.ref:
        expect["ref"] = ref_load(args.ref)  # read locally, never sent anywhere
        if args.ref_distance is not None:
            expect["ref_distance"] = args.ref_distance
    elif args.ref_distance is not None:
        ap.error("--ref-distance needs --ref")
    if args.ref_distance is not None and args.ref_distance <= 0:
        ap.error("--ref-distance must be above 0")
    files, missing = expand(args.files)
    for pat in missing:
        print(no_match(pat), file=sys.stderr)
    failed, results = bool(missing), []
    labels = {}
    if len({os.path.basename(p).lower() for p in files}) < len(files):  # hit.wav in two folders: tell them apart by folder
        dirs = [os.path.dirname(os.path.abspath(p)) for p in files]
        try:
            root = os.path.commonpath(dirs)
            labels = {p: os.path.relpath(os.path.abspath(p), root) for p in files}
        except ValueError:  # different drives
            labels = {p: os.path.abspath(p).replace(":", "").lstrip("\\/") for p in files}
    def png_path(p, keep_ext=False):
        name = labels.get(p) or os.path.basename(p)  # folders mirrored when names clash
        if args.png_dir:
            return os.path.join(args.png_dir, (name if keep_ext else os.path.splitext(name)[0]) + ".png")
        return (p if keep_ext else os.path.splitext(p)[0]) + ".png"

    want = [os.path.normcase(os.path.abspath(png_path(p))) for p in files] if args.png or args.png_dir else []
    pngs = {p: png_path(p, want.count(w) > 1) for p, w in zip(files, want)}  # hit.wav + hit.ogg: hit.wav.png, hit.ogg.png
    for path in files:
        try:
            if folder_hint(path):
                raise AudioError(folder_hint(path))
            x, sr, ch = read_wav(path)
        except (OSError, AudioError) as ex:  # missing file, a folder, needs ffmpeg: say so and go on with the rest
            print(ex if isinstance(ex, AudioError) else f"{path}: {ex.strerror or ex}", file=sys.stderr)
            failed = True
            continue
        loop = args.loop or wav_loop(path) is not None
        m, issues = analyze(x, sr, expect, loop)
        print(report(path, m, issues, labels.get(path)) + (f"\n  INFO {'stereo' if ch == 2 else f'{ch}-channel'} file analyzed as mono sum" if ch > 1 else ""))
        if (args.png or args.png_dir) and x:  # no samples, nothing to draw
            png = pngs[path]
            if args.png_dir:
                os.makedirs(os.path.dirname(png), exist_ok=True)
            write_png(x, sr, png, ref=(m["ref_power"], expect["ref"]) if args.ref and "ref_power" in m else None)
        failed |= any(lv == "FAIL" for lv, _ in issues)
        results.append((labels.get(path) or os.path.basename(path), m))
    if args.set:
        print(set_report(results))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
