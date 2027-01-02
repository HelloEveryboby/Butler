#!/usr/bin/env python3
"""Original procedural cinematic hybrid BGM generator for generic product promos.

No samples, no vocals, copyright-safe synthesis. Works for any duration by rounding
to whole bars: BARS = round(duration / (4*60/BPM)).

Usage:
  python scripts/synth_bgm.py --duration 60 --bpm 112 --out /tmp/promo_bgm.wav
Requires: numpy, scipy
"""
import argparse
import os
import numpy as np
from scipy.signal import butter, sosfilt, fftconvolve
from scipy.io import wavfile


def _parse_args():
    ap = argparse.ArgumentParser(description="Procedural cinematic BGM (112 BPM default, A minor)")
    ap.add_argument("--duration", type=float, default=60.0, help="target seconds (rounded to whole bars)")
    ap.add_argument("--bpm", type=float, default=112.0)
    ap.add_argument("--out", default="/tmp/promo_bgm.wav")
    ap.add_argument("--sr", type=int, default=44100)
    ap.add_argument("--seed", type=int, default=20270102)
    ap.add_argument("--quiet", action="store_true")
    return ap.parse_args()


ARGS = _parse_args()
SR = ARGS.sr
BPM = ARGS.bpm
BEAT = 60.0 / BPM
BAR = 4 * BEAT
BARS = max(1, int(round(ARGS.duration / BAR)))
DUR = BARS * BAR
N = int(round(DUR * SR))
rng = np.random.default_rng(ARGS.seed)

def midi(m): return 440.0 * 2 ** ((m - 69) / 12.0)
def filt(x, kind, fc, order=2):
    if isinstance(fc, (tuple, list)):
        wn = [c / (SR / 2) for c in fc]
    elif kind == "bandpass":
        wn = [fc * 0.55 / (SR / 2), min(0.98, fc * 1.8 / (SR / 2))]
    else:
        wn = fc / (SR / 2)
    sos = butter(order, wn, btype=kind, output="sos")
    return sosfilt(sos, x)

def env_exp(length, decay, attack=0.002):
    t = np.arange(length) / SR
    e = np.exp(-t / decay)
    a = int(SR * attack)
    if a > 0:
        e[:a] *= np.linspace(0, 1, a)
    return e

def add(buf, start, sig, gain=1.0, pan=0.0):
    i = int(round(start * SR))
    if i >= N or i + len(sig) <= 0: return
    s0 = max(0, -i); i = max(0, i)
    seg = sig[s0:s0 + (N - i)]
    if buf.ndim == 2:
        l = np.sqrt((1 - pan) / 2) * np.sqrt(2)
        r = np.sqrt((1 + pan) / 2) * np.sqrt(2)
        buf[i:i + len(seg), 0] += seg * gain * l
        buf[i:i + len(seg), 1] += seg * gain * r
    else:
        buf[i:i + len(seg)] += seg * gain

def saw(freq, dur, detune=0.0, phase=0.0):
    t = np.arange(int(dur * SR)) / SR
    return 2 * ((t * freq * (1 + detune) + phase) % 1.0) - 1

def supersaw(freq, dur, voices=5, spread=0.012):
    out = np.zeros(int(dur * SR))
    for k in range(voices):
        d = (k - (voices - 1) / 2) / max(1, (voices - 1) / 2) * spread
        out += saw(freq, dur, d, rng.random())
    return out / voices

# ---------------- rhythm instruments ----------------
def kick():
    dur = 0.42; n = int(dur * SR); t = np.arange(n) / SR
    f = 46 + 110 * np.exp(-t / 0.032)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.16)
    click = rng.standard_normal(n) * np.exp(-t / 0.004) * 0.22
    return np.tanh((body + click) * 1.5) * 0.95

def snare():
    dur = 0.28; n = int(dur * SR); t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    noise = filt(filt(noise, "highpass", 900), "lowpass", 6500) * np.exp(-t / 0.085)
    tone = np.sin(2 * np.pi * 185 * t) * np.exp(-t / 0.045) * 0.5
    return (noise * 0.85 + tone) * 0.8

def clap():
    dur = 0.3; n = int(dur * SR); t = np.arange(n) / SR
    e = np.zeros(n)
    for off in [0, 0.012, 0.024]:
        i = int(off * SR)
        e[i:] += np.exp(-(t[:n - i]) / 0.055)
    nz = filt(rng.standard_normal(n), "bandpass", 1800, 2)
    return nz * e * 0.5

def hat(open_=False):
    dur = 0.16 if open_ else 0.055
    n = int(dur * SR); t = np.arange(n) / SR
    nz = rng.standard_normal(n)
    nz = filt(nz, "highpass", 7500, 2)
    return nz * np.exp(-t / (0.055 if open_ else 0.018)) * 0.38

def bass_note(freq, dur, drive=1.2, cutoff=520):
    n = int(dur * SR); t = np.arange(n) / SR
    osc = 0.65 * saw(freq, dur) + 0.35 * np.sign(np.sin(2 * np.pi * freq * t))
    osc = filt(osc, "lowpass", cutoff, 2)
    env = np.minimum(1, t / 0.008) * np.exp(-t / 0.28)
    return np.tanh(osc * env * drive) * 0.75

def pluck(freq, dur, bright=2800, gain=1.0):
    n = int(dur * SR); t = np.arange(n) / SR
    x = supersaw(freq, dur, voices=3, spread=0.006) * 0.8 + 0.2 * np.sin(2 * np.pi * freq * t)
    # simple filter envelope: crossfade dark/bright
    dark = filt(x, "lowpass", 900, 2); brightx = filt(x, "lowpass", bright, 2)
    mix = np.clip(t / 0.09, 0, 1)
    y = dark * (1 - mix) + brightx * mix
    env = np.minimum(1, t / 0.003) * np.exp(-t / 0.12)
    return y * env * gain * 0.5

def pad_chord(freqs, dur, cutoff=1300, attack=0.5, release=0.7):
    n = int(dur * SR); out = np.zeros(n)
    for f in freqs:
        out += supersaw(f, dur, voices=5, spread=0.015)
    out = filt(out, "lowpass", cutoff, 2)
    env = np.ones(n)
    a = int(attack * SR); r = int(release * SR)
    env[:min(a, n)] = np.linspace(0, 1, min(a, n)) ** 1.5
    env[-min(r, n):] *= np.linspace(1, 0, min(r, n)) ** 1.2
    return out * env * 0.28

def lead_note(m, dur, gain=1.0):
    f = midi(m); n = int(dur * SR); t = np.arange(n) / SR
    vib = 1 + 0.004 * np.sin(2 * np.pi * 5.2 * t) * np.clip(t / 0.2, 0, 1)
    x = np.zeros(n)
    for d in [-0.008, 0, 0.008]:
        x += 2 * ((t * f * vib * (1 + d)) % 1.0) - 1
    x = filt(x / 3, "lowpass", 3600, 2)
    env = np.minimum(1, t / 0.025) * np.minimum(1, (dur - t) / 0.09) * (0.75 + 0.25 * np.exp(-t / 0.5))
    return x * env * gain * 0.42

def riser(dur, gain=0.35):
    n = int(dur * SR); t = np.arange(n) / SR
    nz = rng.standard_normal(n)
    # rising highpass approximation via incremental crossfade of 3 filtered bands
    lo = filt(nz, "bandpass", 500, 1); mid = filt(nz, "bandpass", 1800, 1); hi = filt(nz, "highpass", 5000, 1)
    p = t / dur
    x = lo * np.clip(1 - p * 2, 0, 1) + mid * np.clip(1 - np.abs(p - .55) * 3, 0, 1) + hi * np.clip(p * 2 - 1, 0, 1)
    env = p ** 2.2
    return x * env * gain

def impact(gain=0.6):
    dur = 1.5; n = int(dur * SR); t = np.arange(n) / SR
    f = 38 + 50 * np.exp(-t / 0.05)
    boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.38)
    crash = filt(rng.standard_normal(n), "highpass", 3000, 2) * np.exp(-t / 0.45) * 0.35
    return np.tanh((boom + crash) * 1.4) * gain

def whoosh(dur=0.45, gain=0.28):
    n = int(dur * SR); t = np.arange(n) / SR; p = t / dur
    nz = rng.standard_normal(n)
    lo = filt(nz, "bandpass", 700, 1); hi = filt(nz, "highpass", 3500, 1)
    x = lo * (1 - p) + hi * p
    env = np.sin(np.pi * p) ** 1.5
    return x * env * gain

# ---------------- harmony ----------------
# per bar chord cycle: Am, F, C, G
chords = [
    dict(root=33, pad=[57, 60, 64], arp=[69, 72, 76, 81], lead=[76, 74, 72, 69]),   # Am
    dict(root=29, pad=[53, 57, 60], arp=[65, 69, 72, 77], lead=[69, 72, 77, 76]),   # F
    dict(root=36, pad=[48, 52, 55, 60], arp=[72, 76, 79, 84], lead=[67, 72, 76, 74]),# C
    dict(root=31, pad=[43, 47, 50, 55], arp=[67, 71, 74, 79], lead=[74, 71, 67, 69]),# G
]
# progression: Am F C G repeated
def chord_for_bar(b): return chords[b % 4]

# Stem arrays
drums = np.zeros(N, dtype=np.float32)
bass = np.zeros(N, dtype=np.float32)
pad = np.zeros(N, dtype=np.float32)
arp = np.zeros((N, 2), dtype=np.float32)
lead = np.zeros((N, 2), dtype=np.float32)
fx = np.zeros((N, 2), dtype=np.float32)

kick_sig = kick(); snare_sig = snare(); clap_sig = clap()
hat_c = hat(False); hat_o = hat(True)

# ducking envelope from kicks
duck = np.ones(N)
def add_duck(time, depth=0.52, decay=0.115):
    i = int(time * SR)
    if i >= N: return
    n = min(int(0.38 * SR), N - i)
    t = np.arange(n) / SR
    curve = 1 - depth * np.exp(-t / decay)
    duck[i:i + n] = np.minimum(duck[i:i + n], curve)

# Sections by proportional bar position (56-bar film boundaries scaled to any BARS)
def section(b):
    if BARS <= 1:
        return "final"
    if b == BARS - 1:
        return "final"
    p = b / float(BARS)
    if p < 4 / 56: return "intro"
    if p < 15 / 56: return "grooveA"
    if p < 26 / 56: return "grooveB"
    if p < 37 / 56: return "lift"
    if p < 42 / 56: return "break"
    if p < 50 / 56: return "lift"
    return "final"

_BREAK_BARS = [b for b in range(BARS) if section(b) == "break"]
BREAK_FIRST = _BREAK_BARS[0] if _BREAK_BARS else -1
BREAK_LAST = _BREAK_BARS[-1] if _BREAK_BARS else -1
ROLL_START = max(BREAK_FIRST, BREAK_LAST - 1) if _BREAK_BARS else -1
ACT_BARS = [0] + [b for b in range(1, BARS) if section(b) != section(b - 1)]

for b in range(BARS):
    sec = section(b)
    c = chord_for_bar(b)
    t_bar = b * BAR
    # ---- drums ----
    if sec in ("grooveA", "grooveB", "lift", "final"):
        for beat in range(4):
            tb = t_bar + beat * BEAT
            add(drums, tb, kick_sig, 0.92 if sec != "break" else 0.4)
            if b < 26:
                add_duck(tb, 0.55 if sec != "lift" else 0.62, 0.12)
        if sec in ("grooveB", "lift", "final"):
            for beat in (1, 3):
                add(drums, t_bar + beat * BEAT, snare_sig, 0.55)
                add(drums, t_bar + beat * BEAT + 0.004, clap_sig, 0.3, pan=0.1)
        # hats: 8th notes, with 16th ghost
        for i in range(16):
            th = t_bar + i * BEAT / 4
            if i % 2 == 0:
                add(drums, th, hat_c, 0.26 if i % 4 else 0.34, pan=0.18 if i % 4 else -0.15)
            elif sec in ("lift", "final") and i % 4 == 3:
                add(drums, th, hat_c, 0.2, pan=0.25)
            elif sec == "grooveB" and i % 4 == 1:
                add(drums, th, hat_c, 0.12, pan=-0.2)
        # open hat on offbeat in lift/final
        if sec in ("lift", "final"):
            for beat in range(4):
                add(drums, t_bar + beat * BEAT + BEAT / 2, hat_o, 0.22, pan=0.2)
    elif sec == "break":
        # sparse heartbeat on the first break bar
        if b == BREAK_FIRST:
            add(drums, t_bar, kick_sig, 0.55)
            add(drums, t_bar + 2 * BEAT, kick_sig, 0.45)
    elif sec == "intro" and b >= 1:
        # building heartbeat under the opening titles
        add(drums, t_bar, kick_sig, 0.26 + b * 0.035)
        add(drums, t_bar + 2 * BEAT, kick_sig, 0.2 + b * 0.03)

    # ---- bass ----
    if sec in ("grooveA", "grooveB", "lift", "final"):
        root = c["root"]
        pattern = [0, 0, 12, 0, 0, 12, 0, 7]  # eighth-note pattern: root/root/octave...
        if sec in ("lift", "final"):
            pattern = [0, 12, 0, 12, 0, 12, 7, 12]
        for i, off in enumerate(pattern):
            tb = t_bar + i * BEAT / 2
            f = midi(root + off)
            dur = BEAT / 2 * 0.92
            cut = 420 if sec == "grooveA" else (560 if sec == "grooveB" else 760)
            add(bass, tb, bass_note(f, dur, drive=1.25, cutoff=cut), 0.78)
    elif sec == "break" and b == BREAK_LAST:
        add(bass, t_bar, bass_note(midi(c["root"]), BAR * 0.9, drive=0.8, cutoff=220), 0.55)

    # ---- pad ----
    if sec != "break":
        cut = 1100 if sec in ("intro", "grooveA") else (1500 if sec == "grooveB" else 2000)
        add(pad, t_bar, pad_chord([midi(m) for m in c["pad"]], BAR + 0.35, cutoff=cut, attack=0.35, release=0.5), 0.55)
    else:
        add(pad, t_bar, pad_chord([midi(m) for m in c["pad"]], BAR + 0.45, cutoff=1800, attack=0.25, release=0.8), 0.72)

    # ---- arp (16th) ----
    if sec != "break" or True:
        notes = [midi(m) for m in c["arp"]]
        idxs = [0, 1, 2, 3, 2, 1, 0, 1, 2, 3, 2, 1, 0, 2, 1, 2]
        if sec == "intro":
            idxs = [0, 1, 2, 3, 2, 1, 0, 1, 2, 3, 2, 1, 0, 2, 1, 2]
        for i, idx in enumerate(idxs):
            # skip some notes in intro/break for breathing
            if sec == "intro" and i % 2 == 1 and b == 0: continue
            if sec == "break" and i % 4 in (1, 2): continue
            ta = t_bar + i * BEAT / 4
            f = notes[idx]
            if sec in ("lift", "final") and i % 8 == 4: f *= 2
            bright = 1400 if sec == "intro" else (2600 if sec == "grooveA" else 3800)
            g = 0.34 if sec == "intro" else (0.42 if sec == "grooveA" else (0.46 if sec == "grooveB" else 0.5))
            if sec == "break": g = 0.34; bright = 2200
            pan = 0.35 * np.sin(i * 0.9)
            sig = pluck(f, BEAT / 4 * 1.6, bright=bright, gain=g)
            add(arp, ta, sig, 1.0, pan=pan)

    # ---- lead melody ----
    if sec in ("grooveB", "lift", "final"):
        ld = c["lead"]
        rhythm = [(0, 0.75, ld[0]), (0.75, 0.25, ld[1]), (1.0, 0.5, ld[1]), (1.5, 0.5, ld[2]), (2.0, 0.75, ld[3]), (2.75, 0.25, ld[2]), (3.0, 0.9, ld[0])]
        for beat, ln, m in rhythm:
            if sec == "final":
                m2 = m + 12 if beat in (0, 2) else m
            else:
                m2 = m
            add(lead, t_bar + beat * BEAT, lead_note(m2, ln * BEAT * 0.94, gain=0.56 if sec == "grooveB" else 0.7), 1.0, pan=0.12)

# Section transition FX at structural boundaries
cuts = [b * BAR for b in ACT_BARS[1:]]
for i, ct in enumerate(cuts):
    add(fx, max(0, ct - 0.9), riser(0.9, gain=0.32), 1.0, pan=-0.1 if i % 2 else 0.1)
    add(fx, max(0, ct - 0.18), whoosh(0.55, gain=0.32), 1.0, pan=0.2 if i % 2 else -0.2)
    add(fx, ct, impact(0.55 if i not in (0, len(cuts)-1) else 0.7), 1.0)
# opening boom
add(fx, 0.05, impact(0.72), 1.0)
# ending final hit on the last bar
end_hit = max(0.0, (BARS - 1) * BAR)
add(fx, end_hit, impact(0.55), 1.0)
add(fx, max(0, end_hit - 0.8), riser(0.8, gain=0.25), 1.0)

# sidechain on tonal layers
duck2 = duck.astype(np.float32)
pad *= duck2[None, :] ** 0.85 if False else duck2  # mono pad * duck
bass *= duck2
arp[:, 0] *= (duck2 ** 0.55); arp[:, 1] *= (duck2 ** 0.55)
lead[:, 0] *= (duck2 ** 0.35); lead[:, 1] *= (duck2 ** 0.35)

# ping-pong delay for arp & lead
def stereo_delay(st, delay_s=0.75 * BEAT, fb=0.32, mix=0.25):
    d = int(delay_s * SR)
    out = st.copy()
    tapL = np.zeros(N); tapR = np.zeros(N)
    srcL, srcR = st[:, 0].copy(), st[:, 1].copy()
    for k in range(1, 5):
        sh = d * k
        if sh >= N: break
        att = float(mix * (fb ** (k - 1)))
        if k % 2 == 1:
            tapL[sh:] += srcR[:N - sh] * att
            tapR[sh:] += srcL[:N - sh] * att * 0.6
        else:
            tapL[sh:] += srcL[:N - sh] * att * 0.6
            tapR[sh:] += srcR[:N - sh] * att
    out[:, 0] += tapL; out[:, 1] += tapR
    return out

arp = stereo_delay(arp, 0.75 * BEAT, 0.34, 0.22)
lead = stereo_delay(lead, 0.75 * BEAT, 0.3, 0.2)

# Reverb (synthetic impulse response, fft convolution) on pad/lead/arp send
def make_ir(seconds=2.2, decay=2.8, width=0.7):
    n = int(seconds * SR); t = np.arange(n) / SR
    env = np.exp(-t * decay)
    ir = np.zeros((n, 2), dtype=np.float32)
    nz = rng.standard_normal(n)
    ir[:, 0] = nz * env
    ir[:, 1] = rng.standard_normal(n) * env
    # darken tail
    ir[:, 0] = filt(ir[:, 0], "lowpass", 5500); ir[:, 1] = filt(ir[:, 1], "lowpass", 5500)
    ir /= np.sqrt(np.sum(ir ** 2, axis=0, keepdims=True))
    return ir * width

ir = make_ir()
def reverb(st, wet=0.22):
    out = st.copy()
    for ch in range(2):
        w = fftconvolve(st[:, ch], ir[:, ch], mode="full")[:N].astype(np.float32)
        out[:, ch] += w * wet
    return out

pad_st = np.stack([pad, pad], axis=1) * 0.75
wet_bus = pad_st + arp * 0.5 + lead * 0.55
wet_bus = reverb(wet_bus, 0.24)


# ---------------- Hollywood hybrid trailer layers ----------------
orch = np.zeros((N, 2), dtype=np.float32)

def braam(m=33, dur=2.2, gain=0.7):
    f = midi(m) * 2  # 110Hz-ish low brass
    n = int(dur * SR); t = np.arange(n) / SR
    x = np.zeros(n)
    for d in [-0.016, -0.007, 0.0, 0.008, 0.017]:
        x += 2 * ((t * f * (1 + d) + rng.random()) % 1.0) - 1
    x /= 5
    x = filt(x, "lowpass", 520, 2)
    x = np.tanh(x * 3.2)
    env = np.minimum(1, t / 0.035) * np.exp(-t / 0.72)
    return x * env * gain

def taiko(freq=54, dur=0.6, gain=0.7):
    n = int(dur * SR); t = np.arange(n) / SR
    f = freq * (1 + 1.1 * np.exp(-t / 0.035))
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.19)
    thump = filt(rng.standard_normal(n), "lowpass", 180, 2) * np.exp(-t / 0.035) * 0.45
    return np.tanh((body + thump) * 1.5) * gain

def spicc(m, dur=0.17, gain=0.5, cutoff=3200):
    f = midi(m); n = int(dur * SR); t = np.arange(n) / SR
    x = np.zeros(n)
    for d in [-0.010, 0, 0.010]:
        x += 2 * ((t * f * (1 + d)) % 1.0) - 1
    x /= 3
    x = filt(x, "lowpass", cutoff, 2)
    env = np.minimum(1, t / 0.004) * np.exp(-t / 0.058)
    return x * env * gain

def brass(m, dur, gain=0.5):
    f = midi(m); n = int(dur * SR); t = np.arange(n) / SR
    vib = 1 + 0.003 * np.sin(2 * np.pi * 5.0 * t)
    x = np.zeros(n)
    for d in [-0.010, -0.004, 0.0, 0.005, 0.011]:
        x += 2 * ((t * f * vib * (1 + d)) % 1.0) - 1
    x = filt(x / 5, "lowpass", 1250, 2)
    x = np.tanh(x * 2.0)
    env = np.minimum(1, t / 0.06) * np.minimum(1, (dur - t) / 0.14) * (0.82 + 0.18 * np.exp(-t / 0.5))
    return x * env * gain * 0.5

def choir_chord(freqs, dur, gain=0.45):
    n = int(dur * SR); t = np.arange(n) / SR
    out = np.zeros(n)
    for f in freqs:
        out += supersaw(f, dur, voices=5, spread=0.013)
    out /= len(freqs)
    low = filt(out, "lowpass", 1900, 2)
    form = filt(out, "bandpass", [500, 1500], 2)
    out = low * 0.7 + form * 0.55
    env = np.minimum(1, t / 0.35) * np.minimum(1, (dur - t) / 0.55)
    return out * env * gain

def giant_crash(gain=0.45):
    dur = 2.2; n = int(dur * SR); t = np.arange(n) / SR
    nz = rng.standard_normal(n)
    hi = filt(nz, "highpass", 4200, 2) * np.exp(-t / 0.7)
    shimmer = filt(nz, "bandpass", [2500, 9000], 2) * np.exp(-t / 0.35) * 0.5
    return (hi * 0.65 + shimmer) * gain

# braams / crashes at act starts (dynamic for any BARS)
_BRAAM_GAINS = [.8, .7, .75, .85, .9, .8, .95]
_CRASH_GAINS = [.55, .4, .45, .5, .55, .45, .65]
for i, b in enumerate(ACT_BARS):
    c = chord_for_bar(b)
    add(orch, b * BAR, braam(c["root"], 2.4, _BRAAM_GAINS[i % len(_BRAAM_GAINS)]), 1.0, pan=0.0)
    add(orch, b * BAR, giant_crash(_CRASH_GAINS[i % len(_CRASH_GAINS)]), 1.0, pan=0.15 if b % 2 else -0.15)

# per-bar orchestral layers
for b in range(BARS):
    sec = section(b); c = chord_for_bar(b); t_bar = b * BAR
    # taiko downbeats (cinematic weight)
    if sec in ("grooveA", "grooveB", "lift", "final"):
        hits = [(0, .55), (2, .36)] if sec in ("grooveA", "grooveB") else [(0, .6), (1.5, .32), (2, .45), (3.5, .3)]
        for beat, g in hits:
            add(orch, t_bar + beat * BEAT, taiko(50 if beat == 0 else 60, 0.6, g), 1.0, pan=0.0)
    elif sec == "break":
        add(orch, t_bar, taiko(48, .8, .62), 1.0, pan=0.0)
        add(orch, t_bar + 2 * BEAT, taiko(58, .6, .38), 1.0, pan=0.0)
        if b >= ROLL_START:
            add(orch, t_bar + 3 * BEAT, taiko(64, .45, .3), 1.0, pan=-.2)
            add(orch, t_bar + 3.5 * BEAT, taiko(64, .45, .34), 1.0, pan=.2)
    # string ostinato (16ths)
    if sec != "break":
        tones = [m - 12 for m in c["arp"]]
        pattern = [0, 0, 1, 0, 2, 0, 1, 0, 0, 0, 1, 0, 3, 0, 2, 0]
        g = {"intro": .24, "grooveA": .34, "grooveB": .44, "lift": .56, "final": .62}[sec]
        cut = {"intro": 1900, "grooveA": 2600, "grooveB": 3200, "lift": 4200, "final": 4600}[sec]
        for i, idx in enumerate(pattern):
            if sec == "intro" and i % 2 == 1: continue
            if sec == "lift" and i % 4 == 2: idx = (idx + 1) % 4
            m = tones[idx] + (12 if sec in ("lift", "final") and i % 8 == 6 else 0)
            add(orch, t_bar + i * BEAT / 4, spicc(m, BEAT / 4 * 1.2, g, cut), 1.0, pan=0.42 * np.sin(i * 0.8))
    # choir
    if sec in ("grooveB", "lift", "final"):
        g = 0.36 if sec == "grooveB" else (0.46 if sec == "lift" else 0.55)
        add(orch, t_bar, choir_chord([midi(m) for m in c["pad"]] + [midi(c["pad"][0] + 12)], BAR + 0.25, g), 1.0, pan=0.0)
    elif sec == "break":
        add(orch, t_bar, choir_chord([midi(m) for m in c["pad"]] + [midi(c["pad"][1] + 12)], BAR + 0.3, 0.58), 1.0, pan=0.0)
    # heroic brass theme
    if sec in ("grooveB", "lift", "final"):
        r = c["root"]
        notes = [(0, 1.5, r + 24), (1.5, 0.5, r + 31), (2.0, 1.4, r + 24)] if sec != "lift" else [(0, 1.0, r + 24), (1.0, 0.5, r + 31), (1.5, 0.5, r + 36), (2.0, 1.6, r + 43)]
        g = 0.38 if sec == "grooveB" else (0.5 if sec == "lift" else 0.62)
        for beat, ln, m in notes:
            add(orch, t_bar + beat * BEAT, brass(m, ln * BEAT * 0.96, g), 1.0, pan=0.0)
    # snare roll build in the last 2 bars of break
    if sec == "break" and _BREAK_BARS and b >= ROLL_START:
        roll_bars = max(1, BREAK_LAST - ROLL_START + 1)
        prog = (b - ROLL_START) / float(roll_bars)
        steps = 16 if b == ROLL_START else 32
        for i in range(steps):
            frac = prog + (i / steps) * (0.5 / roll_bars)
            g = 0.06 + 0.34 * min(1.0, frac) ** 1.6
            tt = t_bar + i * BEAT / (steps / 4)
            add(drums, tt, snare_sig, g, pan=(-0.2 if i % 2 else 0.2))

# long epic riser into final drop (from the last break bar)
if _BREAK_BARS:
    add(fx, max(0.0, (BREAK_LAST - 0.65) * BAR), riser(min(1.65 * BAR, DUR * 0.2), gain=0.45), 1.0, pan=0.0)
# deep sub boom at act starts
for b in ACT_BARS[1:]:
    add(orch, b * BAR, impact(0.55), 1.0, pan=0.0)

# reverb send for orchestral layers
orch_wet = reverb((orch + np.stack([pad, pad], axis=1) * 0.25), 0.28)

# Mix
mix = np.zeros((N, 2), dtype=np.float32)
mix[:, 0] += drums * 0.9
mix[:, 1] += drums * 0.9
mix[:, 0] += bass * 0.92
mix[:, 1] += bass * 0.92
mix += wet_bus * 0.85
mix += orch_wet * 0.78
mix += fx * 1.0
# gentle stereo widening for drums hats omitted (mono drums) — add subtle width via short delay on side
side = np.zeros(N, dtype=np.float32)
side[int(0.006 * SR):] = drums[:N - int(0.006 * SR)] * 0.14
mix[:, 0] += side
mix[:, 1] -= side

# High-pass at 28Hz to remove DC, master EQ
for ch in range(2):
    mix[:, ch] = filt(mix[:, ch], "highpass", 28, 2)
    mix[:, ch] = filt(mix[:, ch], "highshelf" if False else "lowpass", 16000, 2) if False else mix[:, ch]

# soft limiter / normalize
peak = np.max(np.abs(mix))
mix = np.tanh(mix / peak * 1.35) / np.tanh(1.35) * 0.92
# fades (scaled so short clips still work)
fi = min(int(0.08 * SR), max(1, N // 8)); fo = min(int(2.0 * SR), max(1, N // 4))
mix[:fi] *= np.linspace(0, 1, fi)[:, None]
mix[-fo:] *= (np.linspace(1, 0, fo) ** 1.5)[:, None]
# final trim exactly DUR
mix = mix[:N].astype(np.float32)
out_path = os.path.abspath(os.path.expanduser(ARGS.out))
os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
wavfile.write(out_path, SR, (mix * 32767).astype(np.int16))
if not ARGS.quiet:
    print(f"wrote {out_path} | bpm={BPM:g} bars={BARS} dur={N / SR:.3f}s sr={SR} peak={float(np.max(np.abs(mix))):.3f}")
