#!/usr/bin/env python3
"""
Reusable 3-track audio mixing & procedural SFX/BGM engine for proposal-video pipeline.

Supports customizable output modes for every video project:
  --mode vo-only | vo-sfx | vo-bgm | full | both
  --bgm auto | /path/to/custom-bgm.mp3
  --sfx-density standard | minimal | off
  --bgm-idle-db -20.0   (BGM level during pauses; auto-ducks ~6 dB under speech)
  --sfx-gain-db -15.0   (Subtle micro-SFX level under voiceover)

Zero-copyright 48kHz stereo DSP synthesis:
  - Warm 78 BPM Rhodes electric piano + soft acoustic pluck corporate Lo-Fi BGM
  - 5 restrained Apple/Linear-style UI micro-SFX: whoosh, pop, click, alert, chime
  - Broadcast vocal-pocket EQ (-3dB @ 2.5kHz on BGM) + smooth sidechain ducking
  - Lossless video stream copy (-c:v copy) so re-mixing takes <10 seconds.
"""
import argparse
import json
import os
import subprocess
import tempfile
import numpy as np
import soundfile as sf
from scipy.signal import butter, filtfilt, sosfiltfilt

SR = 48000


def db_to_lin(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def lowpass(sig: np.ndarray, cutoff_hz: float, sr: int = SR, order: int = 4) -> np.ndarray:
    sos = butter(order, min(cutoff_hz, sr * 0.45), btype="low", fs=sr, output="sos")
    return sosfiltfilt(sos, sig, axis=0).astype(np.float32)


def bandpass(sig: np.ndarray, lo_hz: float, hi_hz: float, sr: int = SR, order: int = 3) -> np.ndarray:
    sos = butter(order, [max(20.0, lo_hz), min(hi_hz, sr * 0.45)], btype="band", fs=sr, output="sos")
    return sosfiltfilt(sos, sig, axis=0).astype(np.float32)


def peaking_cut(sig: np.ndarray, f0: float, q: float, gain_db: float, sr: int = SR) -> np.ndarray:
    """Gentle biquad peaking EQ cut to carve a vocal clarity pocket out of BGM."""
    A = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * np.pi * f0 / sr
    alpha = np.sin(w0) / (2.0 * q)
    b0 = 1.0 + alpha * A
    b1 = -2.0 * np.cos(w0)
    b2 = 1.0 - alpha * A
    a0 = 1.0 + alpha / A
    a1 = -2.0 * np.cos(w0)
    a2 = 1.0 - alpha / A
    b = np.array([b0, b1, b2]) / a0
    a = np.array([1.0, a1 / a0, a2 / a0])
    return filtfilt(b, a, sig, axis=0).astype(np.float32)


# ---------------------------------------------------------------------------
# 1. Warm Corporate Editorial BGM Generator (78 BPM, Rhodes + Soft Pluck + Pad)
# ---------------------------------------------------------------------------
def midi_to_hz(m: float) -> float:
    return 440.0 * (2.0 ** ((m - 69.0) / 12.0))


def rhodes_note(freq: float, dur_s: float, vel: float = 0.7, sr: int = SR) -> np.ndarray:
    """Warm Rhodes tine electric piano with soft attack and organic bell decay."""
    n = int(dur_s * sr)
    t = np.arange(n, dtype=np.float32) / sr
    # Fundamental + soft 2nd & 3rd harmonics + subtle gentle tine shimmer
    env_body = (1.0 - np.exp(-t / 0.014)) * np.exp(-t / max(0.6, dur_s * 0.65))
    env_tine = (1.0 - np.exp(-t / 0.005)) * np.exp(-t / 0.14)
    # Gentle warm tremolo
    trem = 1.0 + 0.035 * np.sin(2.0 * np.pi * 3.8 * t)
    sig = (
        1.00 * np.sin(2.0 * np.pi * freq * t) * env_body
        + 0.24 * np.sin(2.0 * np.pi * freq * 2.0 * t) * env_body * np.exp(-t / 0.9)
        + 0.07 * np.sin(2.0 * np.pi * freq * 3.0 * t) * env_tine
        + 0.035 * np.sin(2.0 * np.pi * freq * 6.0 * t) * env_tine
    ) * trem * vel
    fade = min(int(0.06 * sr), n // 4)
    if fade > 0:
        sig[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
    return sig.astype(np.float32)


def soft_pluck(freq: float, dur_s: float, vel: float = 0.45, sr: int = SR) -> np.ndarray:
    """Mellow nylon-guitar / kalimba-like soft pluck."""
    n = int(dur_s * sr)
    t = np.arange(n, dtype=np.float32) / sr
    env = (1.0 - np.exp(-t / 0.006)) * np.exp(-t / 0.38)
    sig = (
        0.85 * np.sin(2.0 * np.pi * freq * t)
        + 0.28 * np.sin(2.0 * np.pi * freq * 2.0 * t) * np.exp(-t / 0.16)
        + 0.08 * np.sin(2.0 * np.pi * freq * 3.0 * t) * np.exp(-t / 0.08)
    ) * env * vel
    return sig.astype(np.float32)


def synth_warm_corporate_bgm(total_dur: float, sr: int = SR, seed: int = 42) -> np.ndarray:
    """Generate a cohesive, warm 78 BPM stereo corporate editorial BGM track."""
    rng = np.random.default_rng(seed)
    n_total = int(np.ceil((total_dur + 1.0) * sr))
    L = np.zeros(n_total, dtype=np.float32)
    R = np.zeros(n_total, dtype=np.float32)

    bpm = 78.0
    beat = 60.0 / bpm          # ~0.769s
    bar = beat * 4.0           # ~3.077s

    # Warm, uplifting, non-fatiguing 8-bar progression in C major / A minor editorial mood
    # (Fmaj7 -> Em7 -> Dm7 -> Cmaj7 -> Fmaj7 -> G6 -> Em7 -> Am7)
    progression = [
        ([53, 57, 60, 64], 41, [69, 72, 67, 64]),  # Fmaj7
        ([52, 55, 59, 62], 40, [67, 71, 64, 62]),  # Em7
        ([50, 53, 57, 60], 38, [65, 69, 64, 60]),  # Dm7
        ([48, 52, 55, 59], 36, [64, 67, 71, 67]),  # Cmaj7
        ([53, 57, 60, 64], 41, [69, 67, 64, 60]),  # Fmaj7
        ([55, 59, 62, 64], 43, [71, 67, 64, 62]),  # G6
        ([52, 55, 59, 62], 40, [67, 64, 62, 59]),  # Em7
        ([57, 60, 64, 67], 45, [72, 69, 67, 64]),  # Am7
    ]

    def add_stereo(buf_l, buf_r, note_sig, start_s, pan=0.0):
        idx = int(start_s * sr)
        if idx >= n_total:
            return
        end = min(n_total, idx + len(note_sig))
        seg = note_sig[: end - idx]
        gl = float(np.sqrt(0.5 * (1.0 - pan)))
        gr = float(np.sqrt(0.5 * (1.0 + pan)))
        buf_l[idx:end] += seg * gl
        buf_r[idx:end] += seg * gr

    num_bars = int(np.ceil(total_dur / bar)) + 1
    for b in range(num_bars):
        chord, bass_m, arp = progression[b % len(progression)]
        bar_t = b * bar

        # 1. Warm Rhodes chord pad with slight human strum (25ms spread)
        for ci, m in enumerate(chord):
            jitter = float(rng.uniform(-0.008, 0.008))
            st = max(0.0, bar_t + ci * 0.028 + jitter)
            pan = -0.35 + (ci / max(1, len(chord) - 1)) * 0.70
            note = rhodes_note(midi_to_hz(m), bar * 1.08, vel=0.22)
            add_stereo(L, R, note, st, pan=pan)

        # Gentle re-articulation on beat 3.5 for subtle forward motion
        if b % 2 == 1:
            for ci, m in enumerate(chord[1:]):
                st = bar_t + beat * 2.5 + ci * 0.022
                note = rhodes_note(midi_to_hz(m), beat * 1.7, vel=0.11)
                add_stereo(L, R, note, st, pan=0.22 - ci * 0.22)

        # 2. Soft round sub-bass root (warm foundation, zero mud)
        bass_sig = rhodes_note(midi_to_hz(bass_m), bar * 0.96, vel=0.24)
        bass_sig = lowpass(bass_sig, 260.0, sr)
        add_stereo(L, R, bass_sig, bar_t, pan=0.0)

        # 3. Delicate melodic pluck arpeggio (gentle sparse pattern, stays out of voice way)
        pluck_beats = [0.5, 1.5, 2.5, 3.25] if (b % 2 == 0) else [0.5, 2.0, 3.0]
        for pi, pb in enumerate(pluck_beats):
            pm = arp[pi % len(arp)]
            st = bar_t + pb * beat + float(rng.uniform(-0.006, 0.006))
            p_sig = soft_pluck(midi_to_hz(pm), 0.75, vel=0.14)
            pan = 0.38 if (pi % 2 == 0) else -0.38
            add_stereo(L, R, p_sig, st, pan=pan)

        # 4. Ultra-subtle warm felt pulse on beat 1 & 3 (gives gentle editorial groove without drums)
        for kb in (0.0, 2.0):
            kt = bar_t + kb * beat
            kn = int(0.11 * sr)
            t_k = np.arange(kn, dtype=np.float32) / sr
            f_k = 78.0 * np.exp(-t_k / 0.035) + 46.0
            phase = 2.0 * np.pi * np.cumsum(f_k) / sr
            pulse = np.sin(phase) * np.exp(-t_k / 0.042) * (0.11 if kb == 0.0 else 0.07)
            add_stereo(L, R, pulse.astype(np.float32), kt, pan=0.0)

    stereo = np.stack([L, R], axis=1)[: int(np.ceil(total_dur * sr))]

    # Warm gentle air reverb (simple multi-tap early reflections + soft lowpass tail)
    wet = np.zeros_like(stereo)
    taps = [(0.029, 0.22, 1), (0.053, 0.16, 0), (0.089, 0.12, 1), (0.137, 0.08, 0)]
    for d_s, g, swap in taps:
        d = int(d_s * sr)
        if d < len(stereo):
            src = stereo[:-d, ::-1] if swap else stereo[:-d]
            wet[d:] += src * g
    stereo = stereo + lowpass(wet, 3200.0, sr)

    # Global warm lowpass so BGM never has harsh highs + vocal-pocket EQ cut (-3dB @ 2.5kHz)
    stereo = lowpass(stereo, 6800.0, sr)
    stereo = peaking_cut(stereo, f0=2500.0, q=0.9, gain_db=-3.5, sr=sr)

    # Fade in (1.2s) & Fade out (2.4s)
    fi = min(int(1.2 * sr), len(stereo) // 4)
    fo = min(int(2.4 * sr), len(stereo) // 3)
    stereo[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
    stereo[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]

    # Normalize RMS to 0.12 reference before master gain staging
    rms = float(np.sqrt(np.mean(stereo ** 2))) + 1e-8
    stereo = stereo * (0.12 / rms)
    return stereo.astype(np.float32)


# ---------------------------------------------------------------------------
# 2. Five Restrained Corporate Micro-SFX (Apple / Linear Style)
# ---------------------------------------------------------------------------
def make_sfx(kind: str, sr: int = SR) -> np.ndarray:
    """Return stereo float32 micro-SFX normalized to ~0.5 peak."""
    if kind == "whoosh":
        # Soft low-mid air sweep (240ms) for camera push-in / scene transition
        dur = 0.26
        n = int(dur * sr)
        rng = np.random.default_rng(101)
        noise = rng.standard_normal(n).astype(np.float32)
        t = np.linspace(0.0, 1.0, n, dtype=np.float32)
        env = np.maximum(0.0, np.sin(np.pi * t)) ** 1.8
        # Blend warm low-mid air + gentle resonant sweep
        air = bandpass(noise, 180.0, 1100.0, sr) * env
        tone_f = 150.0 + 190.0 * np.sin(np.pi * t)
        tone = np.sin(2.0 * np.pi * np.cumsum(tone_f) / sr) * env * 0.14
        mono = (air * 0.65 + tone).astype(np.float32)
        # Subtle L->R stereo glide
        pan = np.linspace(-0.35, 0.35, n, dtype=np.float32)
        st = np.stack([mono * np.sqrt(0.5 * (1 - pan)), mono * np.sqrt(0.5 * (1 + pan))], axis=1)

    elif kind == "pop":
        # Crisp warm wooden bubble pop (120ms) for floating cards & chips
        dur = 0.125
        n = int(dur * sr)
        t = np.arange(n, dtype=np.float32) / sr
        f = 360.0 + 340.0 * np.exp(-t / 0.016)
        env = (1.0 - np.exp(-t / 0.003)) * np.exp(-t / 0.032)
        body = np.sin(2.0 * np.pi * np.cumsum(f) / sr) * env
        over = 0.25 * np.sin(2.0 * np.pi * np.cumsum(f * 2.0) / sr) * np.exp(-t / 0.015)
        mono = (body + over).astype(np.float32)
        st = np.stack([mono, mono], axis=1)

    elif kind == "click":
        # Distinct tactile UI mouse click (65ms: crisp transient snap + warm wooden body)
        dur = 0.065
        n = int(dur * sr)
        t = np.arange(n, dtype=np.float32) / sr
        rng = np.random.default_rng(202)
        snap = bandpass(rng.standard_normal(n).astype(np.float32), 1400.0, 5200.0, sr) * np.exp(-t / 0.005)
        tick1 = np.sin(2.0 * np.pi * 1650.0 * t) * np.exp(-t / 0.0065)
        # Subtle 18ms release micro-tick (feels like a real physical mouse button)
        m2 = t >= 0.018
        tick2 = np.zeros(n, dtype=np.float32)
        tick2[m2] = np.sin(2.0 * np.pi * 1100.0 * (t[m2] - 0.018)) * np.exp(-(t[m2] - 0.018) / 0.006) * 0.45
        mono = (snap * 0.70 + tick1 * 0.65 + tick2).astype(np.float32)
        st = np.stack([mono, mono], axis=1)

    elif kind == "spotlight":
        # Bright warm glass-shimmer swell (190ms) when a feature spotlight box or modal highlights
        dur = 0.21
        n = int(dur * sr)
        t = np.arange(n, dtype=np.float32) / sr
        f1 = 587.33 + 120.0 * (1.0 - np.exp(-t / 0.045))  # D5 rising softly
        f2 = 880.00                                        # A5 crisp fifth
        env1 = (1.0 - np.exp(-t / 0.008)) * np.exp(-t / 0.065)
        env2 = (1.0 - np.exp(-t / 0.014)) * np.exp(-t / 0.075)
        mono = (
            0.70 * np.sin(2.0 * np.pi * np.cumsum(f1) / sr) * env1
            + 0.45 * np.sin(2.0 * np.pi * f2 * t) * env2
            + 0.16 * np.sin(2.0 * np.pi * f2 * 2.0 * t) * np.exp(-t / 0.035)
        ).astype(np.float32)
        mono = lowpass(mono, 5500.0, sr)
        st = np.stack([mono * 0.94, mono * 1.06], axis=1)

    elif kind == "alert":
        # Clear yet restrained double-pulse warning (360ms) for 94% credit-limit red alert
        dur = 0.38
        n = int(dur * sr)
        t = np.arange(n, dtype=np.float32) / sr
        mono = np.zeros(n, dtype=np.float32)
        for offset, freq in ((0.0, 440.0), (0.13, 349.23)):
            m = t >= offset
            tt = t[m] - offset
            env = (1.0 - np.exp(-tt / 0.005)) * np.exp(-tt / 0.075)
            mono[m] += (np.sin(2.0 * np.pi * freq * tt) + 0.32 * np.sin(2.0 * np.pi * freq * 2 * tt)) * env
        mono = lowpass(mono, 2800.0, sr)
        st = np.stack([mono, mono], axis=1)

    elif kind == "chime":
        # Warm uplifting major-9th soft double chime (420ms) for toast / closing CTA
        dur = 0.48
        n = int(dur * sr)
        t = np.arange(n, dtype=np.float32) / sr
        mono = np.zeros(n, dtype=np.float32)
        for offset, freq in ((0.0, 523.25), (0.09, 659.25), (0.18, 783.99)):
            m = t >= offset
            tt = t[m] - offset
            env = (1.0 - np.exp(-tt / 0.007)) * np.exp(-tt / 0.14)
            mono[m] += (np.sin(2.0 * np.pi * freq * tt) + 0.18 * np.sin(2.0 * np.pi * freq * 2 * tt)) * env * 0.6
        mono = lowpass(mono, 4200.0, sr)
        st = np.stack([mono * 0.96, mono * 1.04], axis=1)
    else:
        raise ValueError(f"Unknown SFX kind: {kind}")

    pk = float(np.max(np.abs(st))) + 1e-8
    return (st * (0.48 / pk)).astype(np.float32)


def render_sfx_track(events: list[dict], total_samples: int, density: str, sr: int = SR) -> np.ndarray:
    buf = np.zeros((total_samples, 2), dtype=np.float32)
    if density == "off":
        return buf
    cache: dict[str, np.ndarray] = {}
    # Per-type balance offsets (dB): clicks & feature spotlights sit crisp & clear above BGM
    type_trim_db = {
        "whoosh": -1.5,
        "pop": 0.0,
        "click": +1.0,
        "spotlight": -0.5,
        "alert": +1.5,
        "chime": +0.5,
    }
    used = 0
    for ev in events:
        if density == "minimal" and ev.get("tier", "standard") != "minimal":
            continue
        kind = ev["type"]
        if kind not in cache:
            cache[kind] = make_sfx(kind, sr)
        clip = cache[kind]
        gain = db_to_lin(type_trim_db.get(kind, 0.0) + float(ev.get("gain_db", 0.0)))
        idx = int(float(ev["t"]) * sr)
        if 0 <= idx < total_samples:
            end = min(total_samples, idx + len(clip))
            buf[idx:end] += clip[: end - idx] * gain
            used += 1
    print(f"[SFX] Rendered {used} events (density={density})")
    return buf


def build_smooth_duck_envelope(vo_mono: np.ndarray, sr: int = SR, duck_db: float = -6.5) -> np.ndarray:
    """Compute smooth look-ahead ducking gain curve (1.0 in silence, duck_lin under speech)."""
    hop = int(0.010 * sr)  # 10ms resolution
    n_frames = int(np.ceil(len(vo_mono) / hop))
    rms = np.zeros(n_frames, dtype=np.float32)
    for i in range(n_frames):
        a = i * hop
        b = min(len(vo_mono), a + hop)
        if b > a:
            rms[i] = float(np.sqrt(np.mean(vo_mono[a:b] ** 2)))

    # Speech presence mask (threshold well above digital silence, catches soft onsets)
    speaking = (rms > 0.012).astype(np.float32)

    # Look-ahead 60ms + hold 100ms so BGM blooms naturally during 0.65s/0.90s pauses
    pre_f = 6
    hold_f = 10
    held = np.zeros_like(speaking)
    for i in range(n_frames):
        lo = max(0, i - hold_f)
        hi = min(n_frames, i + pre_f + 1)
        if np.any(speaking[lo:hi] > 0.5):
            held[i] = 1.0

    # Smooth exponential attack (55ms) and release (140ms)
    att = np.exp(-0.010 / 0.055)
    rel = np.exp(-0.010 / 0.140)
    sm = np.zeros_like(held)
    cur = 0.0
    for i in range(n_frames):
        target = float(held[i])
        coeff = att if target > cur else rel
        cur = coeff * cur + (1.0 - coeff) * target
        sm[i] = cur

    duck_lin = db_to_lin(duck_db)
    gain_frames = 1.0 - sm * (1.0 - duck_lin)
    # Upsample cleanly to sample rate
    x_f = np.arange(n_frames, dtype=np.float32) * hop
    x_s = np.arange(len(vo_mono), dtype=np.float32)
    return np.interp(x_s, x_f, gain_frames).astype(np.float32)


def load_custom_bgm(bgm_path: str, total_dur: float, sr: int = SR) -> np.ndarray:
    """Load user-supplied MP3/WAV, loop seamlessly if shorter than video, apply vocal-pocket EQ + fades."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tmp_wav = tf.name
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", bgm_path,
             "-t", f"{total_dur:.3f}", "-ar", str(sr), "-ac", "2", tmp_wav],
            check=True,
        )
        bgm, _ = sf.read(tmp_wav, dtype="float32")
    finally:
        if os.path.exists(tmp_wav):
            os.remove(tmp_wav)
    if bgm.ndim == 1:
        bgm = np.stack([bgm, bgm], axis=1)
    bgm = peaking_cut(bgm, f0=2500.0, q=0.9, gain_db=-3.5, sr=sr)
    fi = min(int(1.0 * sr), len(bgm) // 4)
    fo = min(int(2.2 * sr), len(bgm) // 3)
    bgm[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
    bgm[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]
    rms = float(np.sqrt(np.mean(bgm ** 2))) + 1e-8
    return (bgm * (0.12 / rms)).astype(np.float32)


def mux_audio_with_video(in_video: str, wav_path: str, out_mp4: str):
    """Losslessly copy H.264 video stream and mux new 48kHz stereo AAC audio (<5s)."""
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", in_video,
            "-i", wav_path,
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", str(SR),
            "-ac", "2",
            "-movflags", "+faststart",
            "-shortest",
            out_mp4,
        ],
        check=True,
    )


def soft_limit(stereo: np.ndarray, ceiling: float = 0.891) -> np.ndarray:
    """Transparent soft-knee limiter keeping true peak strictly below -1.0 dBFS."""
    peak = float(np.max(np.abs(stereo)))
    if peak <= ceiling:
        return stereo
    # Gentle tanh soft clipping only on rare transients above 0.82
    thr = 0.82
    out = stereo.copy()
    mask = np.abs(out) > thr
    excess = (np.abs(out[mask]) - thr) / (ceiling - thr)
    out[mask] = np.sign(out[mask]) * (thr + (ceiling - thr) * np.tanh(excess))
    return out.astype(np.float32)


def main():
    ap = argparse.ArgumentParser(description="Modular 3-track BGM + SFX + VO mixer for proposal videos")
    ap.add_argument("--in-video", required=True, help="Rendered MP4 whose video stream will be copied losslessly")
    ap.add_argument("--in-vo", required=True, help="Clean Gate-5 verified voiceover WAV (48kHz)")
    ap.add_argument("--out-prefix", required=True, help="Output file prefix (e.g. ~/Downloads/project-v1)")
    ap.add_argument("--mode", choices=["vo-only", "vo-sfx", "vo-bgm", "full", "both"], default="both",
                    help="'both' exports both <prefix>-vo-only.mp4 and <prefix>-bgm-sfx.mp4")
    ap.add_argument("--bgm", default="auto", help="'auto' for procedural warm Rhodes BGM, or path to custom audio")
    ap.add_argument("--bgm-idle-db", type=float, default=-19.5, help="BGM level (dB relative to VO ref) in pauses")
    ap.add_argument("--bgm-duck-db", type=float, default=-6.5, help="Additional BGM ducking attenuation during speech")
    ap.add_argument("--sfx-events", default=None, help="Path to JSON list of {t, type, tier} animation SFX cues")
    ap.add_argument("--sfx-density", choices=["standard", "minimal", "off"], default="standard")
    ap.add_argument("--sfx-gain-db", type=float, default=-9.5, help="Micro-SFX master level under voiceover")
    ap.add_argument("--save-stems-dir", default=None, help="Optional dir to keep mixed WAV stems")
    args = ap.parse_args()
    out_parent = os.path.dirname(os.path.abspath(args.out_prefix))
    if out_parent:
        os.makedirs(out_parent, exist_ok=True)

    vo, sr = sf.read(args.in_vo, dtype="float32")
    if sr != SR:  # Gemini TTS 回傳 24kHz，先轉成混音用的取樣率
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(args.in_vo), "-ar", str(SR), "-f", "f32le", "-"],
                             check=True, capture_output=True).stdout
        vo = np.frombuffer(raw, dtype=np.float32).reshape((-1,) + vo.shape[1:]).copy()
        sr = SR
    vo_mono = vo[:, 0] if vo.ndim > 1 else vo
    total_samples = len(vo_mono)
    total_dur = total_samples / SR

    # Normalize VO active speech RMS to consistent broadcast reference (~0.095 -> ~-16 LUFS feel)
    active = vo_mono[np.abs(vo_mono) > 0.015]
    vo_rms = float(np.sqrt(np.mean(active ** 2))) if len(active) else 0.095
    vo_gain = 0.098 / max(vo_rms, 1e-6)
    vo_norm = (vo_mono * vo_gain).astype(np.float32)
    vo_stereo = np.stack([vo_norm, vo_norm], axis=1)

    events = json.load(open(args.sfx_events, encoding="utf-8")) if args.sfx_events else []

    modes_to_build = ["vo-only", "full"] if args.mode == "both" else [args.mode]
    stems_dir = args.save_stems_dir or tempfile.mkdtemp(prefix="audio_mix_")
    os.makedirs(stems_dir, exist_ok=True)

    # Pre-build BGM & SFX once if needed
    bgm_ducked = None
    sfx_track = None
    need_bgm = any(m in ("vo-bgm", "full") for m in modes_to_build)
    need_sfx = any(m in ("vo-sfx", "full") for m in modes_to_build)

    if need_bgm:
        raw_bgm = synth_warm_corporate_bgm(total_dur, SR) if args.bgm == "auto" else load_custom_bgm(args.bgm, total_dur, SR)
        raw_bgm = raw_bgm[:total_samples]
        if len(raw_bgm) < total_samples:
            raw_bgm = np.pad(raw_bgm, ((0, total_samples - len(raw_bgm)), (0, 0)))
        duck_curve = build_smooth_duck_envelope(vo_norm, SR, duck_db=args.bgm_duck_db)
        # Scale BGM relative to VO active RMS (~0.098)
        bgm_ref_scale = (0.098 / 0.12) * db_to_lin(args.bgm_idle_db)
        bgm_ducked = (raw_bgm * bgm_ref_scale * duck_curve[:, None]).astype(np.float32)
        sf.write(os.path.join(stems_dir, "stem-bgm-ducked.wav"), bgm_ducked, SR, subtype="PCM_16")

        # Report measured ducking proof
        spk_mask = duck_curve < 0.70
        sil_mask = duck_curve > 0.92
        r_spk = float(np.sqrt(np.mean(bgm_ducked[spk_mask] ** 2))) if np.any(spk_mask) else 1e-6
        r_sil = float(np.sqrt(np.mean(bgm_ducked[sil_mask] ** 2))) if np.any(sil_mask) else 1e-6
        vo_db = 20 * np.log10(0.098 + 1e-9)
        bgm_sil_db = 20 * np.log10(r_sil + 1e-9)
        bgm_spk_db = 20 * np.log10(r_spk + 1e-9)
        print(f"[BGM QA] VO={vo_db:.1f} dBFS | BGM(pause)={bgm_sil_db:.1f} dBFS ({bgm_sil_db-vo_db:.1f} dB rel) | "
              f"BGM(speech)={bgm_spk_db:.1f} dBFS ({bgm_spk_db-vo_db:.1f} dB rel, ducked {bgm_spk_db-bgm_sil_db:.1f} dB)")

    if need_sfx:
        sfx_raw = render_sfx_track(events, total_samples, args.sfx_density, SR)
        sfx_track = (sfx_raw * db_to_lin(args.sfx_gain_db)).astype(np.float32)
        sf.write(os.path.join(stems_dir, "stem-sfx.wav"), sfx_track, SR, subtype="PCM_16")

    suffix_map = {
        "vo-only": "-vo-only",
        "vo-sfx": "-sfx",
        "vo-bgm": "-bgm",
        "full": "-bgm-sfx",
    }

    for m in modes_to_build:
        mix = vo_stereo.copy()
        if m in ("vo-bgm", "full") and bgm_ducked is not None:
            mix += bgm_ducked
        if m in ("vo-sfx", "full") and sfx_track is not None:
            mix += sfx_track
        mix = soft_limit(mix, ceiling=0.891)
        assert np.all(np.isfinite(mix)), f"Non-finite audio samples detected in mode={m}"
        peak_db = 20 * np.log10(float(np.max(np.abs(mix))) + 1e-9)
        assert peak_db <= -0.95, f"Peak exceeded ceiling: {peak_db:.2f} dBFS"

        wav_out = os.path.join(stems_dir, f"master-{m}.wav")
        sf.write(wav_out, mix, SR, subtype="PCM_16")

        mp4_out = f"{args.out_prefix}{suffix_map[m]}.mp4"
        mux_audio_with_video(args.in_video, wav_out, mp4_out)
        size_mb = os.path.getsize(mp4_out) / (1024 * 1024)
        print(f"[DONE] mode={m:7s} | peak={peak_db:.2f} dBFS | {size_mb:.1f} MB -> {mp4_out}")


if __name__ == "__main__":
    main()
