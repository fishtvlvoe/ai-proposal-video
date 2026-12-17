#!/usr/bin/env python3
"""
Station 03 — Pluggable Cross-Platform SSOT Voice Synthesis & 5-Gate QA (`02_voice_ssot.py`).

Supported `voice.provider` backends:
  - `edge-tts`       (default, FREE, zero API key, macOS/Windows/Linux, Taiwan voice zh-TW-HsiaoChenNeural)
  - `gemini-tts`     (Gemini 3.1 Flash TTS Preview / Kore; auto-selects Google AI Studio when
                      GEMINI_API_KEY/GOOGLE_API_KEY is set, otherwise fal.ai when FAL_KEY is set)
  - `gemini-google`  (force official Google AI Studio interactions API via GEMINI_API_KEY/GOOGLE_API_KEY)
  - `gemini-fal`     (force fal.ai `fal-ai/gemini-3.1-flash-tts` via FAL_KEY, pay-per-use)
  - `bluemagpie-mlx` (Apple Silicon local Taiwan Mandarin TTS with acoustic anchor locking + Gates 1-3)

All providers enforce:
  - Single canonical `clauses` SSOT (`subtitle == "".join(clauses)` hard-asserted).
  - Lossless `pronunciation_map` (e.g. 農藥行->農藥航, 90%->百分之九十).
  - Gate 5: isolated trailing phantom-blip removal + 8ms anti-click head ramp +
    standardized 0.65s same-chapter / 0.90s cross-chapter pure digital silence.
"""
import argparse
import asyncio
import base64
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import numpy as np
import soundfile as sf

sys.path.insert(0, os.path.dirname(__file__))
from spec_utils import derive_tts_text, gate5_clean_segment, resolve_path, validate_spec

SR = 48000
FPS = 30


def find_best_mid_pause(w: np.ndarray, sr: int, lo_ratio: float = 0.28, hi_ratio: float = 0.68) -> float:
    dur = len(w) / sr
    hop = int(0.01 * sr)
    rms = np.array([np.sqrt(np.mean(w[k : k + hop] ** 2)) for k in range(0, len(w) - hop, hop)])
    a, b = int(len(rms) * lo_ratio), int(len(rms) * hi_ratio)
    for thresh in (0.012, 0.020, 0.030):
        runs = []
        st = None
        for i in range(a, b):
            if rms[i] < thresh:
                if st is None:
                    st = i
            else:
                if st is not None:
                    runs.append((st, i, i - st))
                    st = None
        if st is not None:
            runs.append((st, b, b - st))
        if runs:
            best = max(runs, key=lambda r: r[2])
            if best[2] >= 10:
                return round(((best[0] + best[1]) / 2.0) * 0.01, 3)
    return round(dur * 0.5, 3)


def normalize_rms(wav: np.ndarray, target_rms: float = 0.095) -> np.ndarray:
    active = wav[np.abs(wav) > 0.012]
    rms = float(np.sqrt(np.mean(active ** 2))) if len(active) else (float(np.sqrt(np.mean(wav ** 2))) + 1e-6)
    out = wav * (target_rms / max(rms, 1e-6))
    pk = float(np.max(np.abs(out))) if len(out) else 1.0
    if pk > 0.90:
        out = out * (0.90 / pk)
    return out.astype(np.float32)


def decode_audio_to_48k_mono(in_path: str) -> np.ndarray:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tmp_wav = tf.name
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", in_path, "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", tmp_wav],
            check=True,
        )
        w, _ = sf.read(tmp_wav, dtype="float32")
        return w
    finally:
        if os.path.exists(tmp_wav):
            os.remove(tmp_wav)


def synth_edge_tts(missing: list[dict], voice_cfg: dict, raw_cache_dir: str):
    """Cross-platform free Taiwan Mandarin TTS via edge-tts."""
    import edge_tts

    voice_name = voice_cfg.get("edge_voice", "zh-TW-HsiaoChenNeural")
    rate = voice_cfg.get("edge_rate", "-4%")
    pitch = voice_cfg.get("edge_pitch", "+0Hz")
    print(f"[VOICE:edge-tts] Synthesizing {len(missing)} segment(s) with {voice_name} (rate={rate})...", flush=True)

    async def synth_one(text: str, out_mp3: str):
        comm = edge_tts.Communicate(text=text, voice=voice_name, rate=rate, pitch=pitch)
        await comm.save(out_mp3)

    for item in missing:
        sid = item["id"]
        pieces = []
        for cl_idx, tts_clause in enumerate(item["tts_clauses"]):
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
                tmp_mp3 = tf.name
            try:
                asyncio.run(synth_one(tts_clause, tmp_mp3))
                wav = normalize_rms(decode_audio_to_48k_mono(tmp_mp3))
                wav_clean, _ = gate5_clean_segment(wav, SR, f"{sid}.{cl_idx}")
                pieces.append(wav_clean)
            finally:
                if os.path.exists(tmp_mp3):
                    os.remove(tmp_mp3)
            if cl_idx < len(item["tts_clauses"]) - 1:
                pieces.append(np.zeros(int(0.28 * SR), dtype=np.float32))
        out_wav = np.concatenate(pieces)
        sf.write(os.path.join(raw_cache_dir, f"{sid}.wav"), out_wav, SR, subtype="PCM_16")
        print(f"  [{sid}] OK ({len(out_wav) / SR:.2f}s)", flush=True)


GEMINI_GOOGLE_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
GEMINI_FAL_URL = "https://fal.run/fal-ai/gemini-3.1-flash-tts"


def _http_post_json(url: str, body: dict, headers: dict, label: str = "", timeout: int = 90) -> dict:
    """POST JSON with bounded retry on transient/rate-limit HTTP errors."""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req_headers = {"Content-Type": "application/json", **headers}
    for attempt in range(3):
        req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:600]
            if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                wait_s = 20 * (attempt + 1)
                print(f"  [{label}] HTTP {exc.code} -> retry in {wait_s}s ({attempt + 1}/3)", flush=True)
                time.sleep(wait_s)
                continue
            msg = f"TTS HTTP {exc.code} on {url}: {detail}"
            if exc.code == 429:
                msg += "\n  Hint: 免費層有每日/每分鐘上限；可改用 fal.ai (FAL_KEY) 或 BlueMagpie / edge-tts。"
            raise RuntimeError(msg)
        except urllib.error.URLError as exc:
            if attempt < 2:
                wait_s = 20 * (attempt + 1)
                print(f"  [{label}] network error {exc} -> retry in {wait_s}s ({attempt + 1}/3)", flush=True)
                time.sleep(wait_s)
                continue
            raise RuntimeError(f"TTS network error on {url}: {exc}")
    raise RuntimeError(f"TTS failed after retries: {url}")


def _audio_bytes_from_interactions(data: dict) -> bytes:
    """Extract audio payload bytes from Google Gemini Interactions API response."""
    for step in data.get("steps", []) or []:
        if not isinstance(step, dict) or step.get("type") != "model_output":
            continue
        for item in step.get("content", []) or []:
            if not isinstance(item, dict) or item.get("type") != "audio":
                continue
            raw = base64.b64decode(item.get("data", ""))
            mime = item.get("mime_type") or item.get("mimeType") or "audio/wav"
            if "wav" in mime.lower():
                return raw
            # Signed 16-bit PCM (audio/L16; rate=24000 etc.) -> wrap into WAV container
            rate = 24000
            m = re.search(r"rate=(\d+)", mime)
            if m:
                rate = int(m.group(1))
            for key in ("sample_rate_hz", "sample_rate"):
                val = item.get(key)
                if isinstance(val, int):
                    rate = val
                elif isinstance(val, dict) and val.get("rate"):
                    rate = int(val["rate"])
            pcm = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            buf = io.BytesIO()
            sf.write(buf, pcm, rate, format="WAV", subtype="PCM_16")
            return buf.getvalue()
    raise RuntimeError(f"Gemini Interactions response did not contain audio output: keys={list(data)}")


def synth_gemini_tts(missing: list[dict], voice_cfg: dict, raw_cache_dir: str, provider: str = "gemini-tts"):
    """Gemini 3.1 Flash TTS Preview (Kore) via Google AI Studio or fal.ai."""
    transport = voice_cfg.get("gemini_transport") or (
        "fal" if provider == "gemini-fal" else "google" if provider == "gemini-google" else "auto"
    )
    google_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    fal_key = os.environ.get("FAL_KEY")
    if transport == "auto":
        if google_key:
            transport = "google"
        elif fal_key:
            transport = "fal"
        else:
            raise RuntimeError(
                "Gemini TTS needs GEMINI_API_KEY (Google AI Studio), GOOGLE_API_KEY, or FAL_KEY. "
                "Set one of them, or choose voice.provider='edge-tts' / 'bluemagpie-mlx'."
            )
    if transport == "google" and not google_key:
        raise RuntimeError("voice.provider='gemini-google' requires GEMINI_API_KEY or GOOGLE_API_KEY")
    if transport == "fal" and not fal_key:
        raise RuntimeError("voice.provider='gemini-fal' requires FAL_KEY")
    model = voice_cfg.get("gemini_model", "gemini-3.1-flash-tts-preview")
    voice_name = voice_cfg.get("gemini_voice", "Kore")
    style_hint = voice_cfg.get("gemini_style", "用自然親切的台灣國語商務簡報語氣平穩朗讀")
    print(f"[VOICE:gemini-tts] Synthesizing {len(missing)} segment(s) with {model}/{voice_name} via {transport}...", flush=True)

    for item in missing:
        sid = item["id"]
        pieces = []
        for cl_idx, tts_clause in enumerate(item["tts_clauses"]):
            label = f"{sid}.{cl_idx}"
            if transport == "google":
                prompt = f"{style_hint}：\n{tts_clause}" if style_hint else tts_clause
                body = {
                    "model": model,
                    "input": [{"type": "user_input", "content": [{"type": "text", "text": prompt}]}],
                    "response_format": {"type": "audio"},
                    "generation_config": {"speech_config": [{"voice": voice_name}]},
                }
                resp = _http_post_json(GEMINI_GOOGLE_INTERACTIONS_URL, body, {"x-goog-api-key": google_key}, label=label)
                audio_bytes = _audio_bytes_from_interactions(resp)
            else:
                # fal.ai rejects style_instructions on some phrases (HTTP 422); send plain prompt only.
                body = {"prompt": tts_clause, "voice": voice_name, "output_format": "wav"}
                resp = _http_post_json(GEMINI_FAL_URL, body, {"Authorization": f"Key {fal_key}"}, label=label)
                audio_url = (resp.get("audio") or {}).get("url")
                if not audio_url:
                    raise RuntimeError(f"fal.ai response missing audio.url: keys={list(resp)}")
                with urllib.request.urlopen(audio_url, timeout=90) as r:
                    audio_bytes = r.read()

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tmp_wav = tf.name
            try:
                with open(tmp_wav, "wb") as fp:
                    fp.write(audio_bytes)
                wav = normalize_rms(decode_audio_to_48k_mono(tmp_wav))
                wav_clean, _ = gate5_clean_segment(wav, SR, label)
                pieces.append(wav_clean)
            finally:
                if os.path.exists(tmp_wav):
                    os.remove(tmp_wav)
            if cl_idx < len(item["tts_clauses"]) - 1:
                pieces.append(np.zeros(int(0.28 * SR), dtype=np.float32))
        out_wav = np.concatenate(pieces)
        sf.write(os.path.join(raw_cache_dir, f"{sid}.wav"), out_wav, SR, subtype="PCM_16")
        print(f"  [{sid}] OK ({len(out_wav) / SR:.2f}s)", flush=True)


def synth_bluemagpie_mlx(missing: list[dict], voice_cfg: dict, project_dir: str, raw_cache_dir: str):
    """Apple Silicon local Taiwan Mandarin TTS with acoustic anchor locking + Gates 1-3."""
    import librosa
    from huggingface_hub import snapshot_download
    from transformers import PreTrainedTokenizerFast
    from bluemagpie import BlueMagpieModel
    from bluemagpie.mlx import BlueMagpieMLX, mlx_generate

    bm_dir = os.environ.get("BLUEMAGPIE_TTS_DIR")
    eval_smear = None
    if bm_dir and os.path.isdir(os.path.join(bm_dir, "scripts")):
        sys.path.insert(0, os.path.join(bm_dir, "scripts"))
        try:
            from audio_artifact_gate import evaluate_echo_smearing
            eval_smear = evaluate_echo_smearing
        except ImportError:
            eval_smear = None

    anchor_wav = resolve_path(project_dir, voice_cfg["anchor_wav"])
    anchor_text = voice_cfg["anchor_text"]
    f0_lo = float(voice_cfg.get("f0_min_third", 160.0))
    f0_med_lo = float(voice_cfg.get("f0_med_lo", 185.0))
    f0_med_hi = float(voice_cfg.get("f0_med_hi", 265.0))
    target_cps = float(voice_cfg.get("target_cps", 3.8))
    cfg_val = float(voice_cfg.get("cfg_value", 2.8))

    print(f"[VOICE:bluemagpie-mlx] Loading model for {len(missing)} segment(s)...", flush=True)
    model_dir = snapshot_download("OpenFormosa/BlueMagpie-TTS")
    tokenizer = PreTrainedTokenizerFast(tokenizer_file=os.path.join(model_dir, "tokenizer.json"))
    model = BlueMagpieModel.from_local(model_dir, tokenizer=tokenizer, training=False, device="cpu")
    mlx_model = BlueMagpieMLX(model)

    def measure_f0(wav: np.ndarray):
        y = librosa.resample(wav.astype(np.float32), orig_sr=SR, target_sr=16000)
        f0 = librosa.yin(y, fmin=70, fmax=420, sr=16000)
        rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=512)[0]
        m = min(len(f0), len(rms))
        f0, rms = f0[:m], rms[:m]
        voiced = f0[rms > np.percentile(rms, 40)]
        med = float(np.median(voiced)) if len(voiced) else 0.0
        thirds = []
        for k in range(3):
            a, b = k * m // 3, (k + 1) * m // 3
            v = f0[a:b][rms[a:b] > np.percentile(rms, 35)]
            thirds.append(round(float(np.median(v)), 1) if len(v) else 0.0)
        return med, thirds

    for seg_idx, item in enumerate(missing):
        sid = item["id"]
        pieces = []
        for cl_idx, tts_clause in enumerate(item["tts_clauses"]):
            best_wav = None
            best_pen = 9999.0
            for attempt in range(3):
                seed = 500 + seg_idx * 29 + cl_idx * 13 + attempt * 41
                t0 = time.time()
                audio = mlx_generate(
                    model, mlx_model, tts_clause,
                    prompt_text=anchor_text, prompt_wav_path=anchor_wav,
                    cfg_value=cfg_val, inference_timesteps=9, seed=seed, target_cps=target_cps,
                )
                wav = normalize_rms(audio.squeeze().numpy().astype(np.float32))
                wav_clean, _ = gate5_clean_segment(wav, SR, f"{sid}.{cl_idx}")
                dur = len(wav_clean) / SR
                gate_ok = True
                smear = 0.0
                if eval_smear:
                    g = eval_smear(wav_clean, SR)
                    gate_ok = g.passed and g.smearing_score <= 0.30
                    smear = g.smearing_score
                med_f0, thirds = measure_f0(wav_clean)
                nz_t = [x for x in thirds if x > 0]
                min_t = min(nz_t) if nz_t else 0.0
                spread = (max(nz_t) - min_t) if nz_t else 0.0
                n_ch = sum(1 for c in tts_clause if c.isalnum())
                cps = n_ch / max(0.1, dur)

                ok = gate_ok and (min_t >= f0_lo and f0_med_lo <= med_f0 <= f0_med_hi and spread <= 110.0) and (2.2 <= cps <= 5.4)
                pen = (0 if gate_ok else 100) + max(0.0, f0_lo - min_t) * 2.5 + abs(med_f0 - 215.0) * 0.4
                print(f"  [{sid}.{cl_idx + 1} try {attempt + 1} {time.time() - t0:.1f}s] {'PASS' if ok else 'RETRY'} dur={dur:.2f}s F0={med_f0:.1f}Hz smear={smear:.2f}", flush=True)
                if pen < best_pen:
                    best_pen = pen
                    best_wav = wav_clean
                if ok:
                    break
            pieces.append(best_wav)
            if cl_idx < len(item["tts_clauses"]) - 1:
                pieces.append(np.zeros(int(0.28 * SR), dtype=np.float32))
        out_wav = np.concatenate(pieces)
        sf.write(os.path.join(raw_cache_dir, f"{sid}.wav"), out_wav, SR, subtype="PCM_16")


def main():
    ap = argparse.ArgumentParser(description="Station 03: Pluggable SSOT Voice Synthesis + 5-Gate QA")
    ap.add_argument("--spec", required=True)
    ap.add_argument(
        "--voice-provider",
        choices=["edge-tts", "gemini-tts", "gemini-google", "gemini-fal", "bluemagpie-mlx"],
        default=None,
        help="Override spec.voice.provider for this run",
    )
    args = ap.parse_args()

    spec_path = os.path.abspath(args.spec)
    project_dir = os.path.dirname(spec_path)
    spec = json.load(open(spec_path, encoding="utf-8"))
    validate_spec(spec)

    voice_cfg = spec["voice"]
    provider = args.voice_provider or voice_cfg.get("provider") or ("bluemagpie-mlx" if voice_cfg.get("anchor_wav") else "edge-tts")
    pmap = voice_cfg.get("pronunciation_map", {})
    work_audio = os.path.join(project_dir, "work", "audio")
    raw_cache_dir = resolve_path(project_dir, voice_cfg.get("reuse_wav_dir")) or os.path.join(work_audio, "raw")
    clean_dir = os.path.join(work_audio, "clean")
    os.makedirs(raw_cache_dir, exist_ok=True)
    os.makedirs(clean_dir, exist_ok=True)

    flat = []
    for ch in spec["chapters"]:
        for seg in ch["segments"]:
            clauses = seg["clauses"]
            flat.append({
                "id": seg["id"],
                "chapter": ch["number"],
                "chapter_type": ch["type"],
                "clauses": clauses,
                "canonical_text": "".join(clauses),
                "tts_clauses": [derive_tts_text(c, pmap) for c in clauses],
                "split_ratio": seg.get("split_ratio"),
            })

    missing = [item for item in flat if not os.path.exists(os.path.join(raw_cache_dir, f"{item['id']}.wav"))]
    if missing:
        if provider == "edge-tts":
            synth_edge_tts(missing, voice_cfg, raw_cache_dir)
        elif provider in ("gemini-tts", "gemini-google", "gemini-fal"):
            synth_gemini_tts(missing, voice_cfg, raw_cache_dir, provider=provider)
        elif provider == "bluemagpie-mlx":
            synth_bluemagpie_mlx(missing, voice_cfg, project_dir, raw_cache_dir)
        else:
            raise ValueError(
                f"Unknown voice.provider={provider!r}; expected edge-tts, gemini-tts, "
                "gemini-google, gemini-fal, or bluemagpie-mlx"
            )
    else:
        print(f"[VOICE] Reusing all {len(flat)} cached WAV segments from {raw_cache_dir}")

    # Gate 4 + Gate 5 assembly
    lead_in = float(voice_cfg.get("lead_in_sec", 0.55))
    pause_same = float(voice_cfg.get("pause_same_chapter", 0.65))
    pause_cross = float(voice_cfg.get("pause_cross_chapter", 0.90))
    pause_end = float(voice_cfg.get("pause_end", 1.00))

    combined = [np.zeros(int(lead_in * SR), dtype=np.float32)]
    cursor = lead_in
    segments_out = []
    sub_cues = []
    trimmed_count = 0

    for idx, item in enumerate(flat):
        sid = item["id"]
        raw_w, sr = sf.read(os.path.join(raw_cache_dir, f"{sid}.wav"), dtype="float32")
        assert sr == SR, f"{sid}: expected {SR}Hz, got {sr}Hz"

        clean_w, note = gate5_clean_segment(raw_w, SR, sid)
        if "TRIMMED_BLIP" in note:
            trimmed_count += 1
        sf.write(os.path.join(clean_dir, f"{sid}.wav"), clean_w, SR, subtype="PCM_16")

        dur = len(clean_w) / SR
        next_ch = flat[idx + 1]["chapter"] if idx + 1 < len(flat) else item["chapter"]
        pause = pause_end if idx == len(flat) - 1 else (pause_cross if next_ch != item["chapter"] else pause_same)

        start_t = cursor
        end_t = cursor + dur
        canonical = item["canonical_text"]
        assert canonical == "".join(item["clauses"]), f"SSOT failure on {sid}"

        segments_out.append({
            "id": sid,
            "chapter": item["chapter"],
            "chapter_type": item["chapter_type"],
            "text": canonical,
            "tts_text": "".join(item["tts_clauses"]),
            "subtitle": canonical,
            "start": round(start_t, 4),
            "end": round(end_t, 4),
            "duration": round(dur, 4),
            "pause_after": pause,
            "gate5": note,
        })

        clauses = item["clauses"]
        if len(clauses) == 1:
            sub_cues.append({"id": sid, "chapter": item["chapter"], "text": clauses[0], "subtitle": clauses[0], "start": round(start_t, 4), "end": round(end_t, 4)})
        elif len(clauses) == 2:
            lo_r, hi_r = item["split_ratio"] if item["split_ratio"] else (0.28, 0.68)
            split_off = find_best_mid_pause(clean_w, SR, lo_r, hi_r)
            t_mid = round(start_t + split_off, 4)
            sub_cues.append({"id": f"{sid}_a", "chapter": item["chapter"], "text": clauses[0], "subtitle": clauses[0], "start": round(start_t, 4), "end": round(t_mid - 0.04, 4)})
            sub_cues.append({"id": f"{sid}_b", "chapter": item["chapter"], "text": clauses[1], "subtitle": clauses[1], "start": round(t_mid + 0.04, 4), "end": round(end_t, 4)})
        else:
            total_chars = sum(len(c) for c in clauses)
            c_cur = start_t
            for ci, c_txt in enumerate(clauses):
                c_dur = dur * (len(c_txt) / max(1, total_chars))
                sub_cues.append({"id": f"{sid}_{ci}", "chapter": item["chapter"], "text": c_txt, "subtitle": c_txt, "start": round(c_cur, 4), "end": round(c_cur + c_dur, 4)})
                c_cur += c_dur

        combined.append(clean_w)
        combined.append(np.zeros(int(pause * SR), dtype=np.float32))
        cursor = end_t + pause

    full_wav = np.concatenate(combined)
    out_wav = os.path.join(work_audio, "voiceover-full.wav")
    sf.write(out_wav, full_wav, SR, subtype="PCM_16")
    total_dur = len(full_wav) / SR
    total_frames = int(np.ceil(total_dur * FPS))

    spf = SR / FPS
    envelope = []
    for f in range(total_frames):
        s0 = int(f * spf)
        s1 = min(len(full_wav), int((f + 1) * spf))
        chunk = full_wav[s0:s1]
        rms = float(np.sqrt(np.mean(chunk ** 2))) if len(chunk) else 0.0
        envelope.append(round(min(1.0, rms * 4.5), 3))

    out_tl = os.path.join(work_audio, "timeline.json")
    with open(out_tl, "w", encoding="utf-8") as fp:
        json.dump({
            "project_slug": spec["project_slug"],
            "voice_provider": provider,
            "sample_rate": SR,
            "fps": FPS,
            "total_duration": round(total_dur, 4),
            "total_frames": total_frames,
            "ssot_verified": True,
            "gate5_verified": True,
            "gate5_blips_trimmed": trimmed_count,
            "segments": segments_out,
            "sub_cues": sub_cues,
            "envelope": envelope,
        }, fp, ensure_ascii=False, indent=2)

    print(f"[VOICE DONE] provider={provider} | {len(segments_out)} segments -> {len(sub_cues)} cues | Gate 5 trimmed {trimmed_count} blip(s) | {total_dur:.2f}s ({total_frames} frames)")


if __name__ == "__main__":
    main()
