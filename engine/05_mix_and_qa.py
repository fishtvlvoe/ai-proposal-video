#!/usr/bin/env python3
"""
Station 05 — Auto SFX Scheduling, Multi-Version Audio Mix & Post-Render QA (`05_mix_and_qa.py`).
Generates synced sfx-events.json from video-spec.json + timeline.json, invokes shared
scripts/audio_mix.py with lossless video copy (-c:v copy), runs ffprobe & volumedetect,
and extracts 6 representative scene keyframes to work/qa/ for visual verification.
"""
import argparse
import json
import os
import subprocess
import sys

ENGINE_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
AUDIO_MIX = os.path.join(ENGINE_ROOT, "scripts", "audio_mix.py")
sys.path.insert(0, os.path.dirname(__file__))
from spec_utils import build_sfx_events, resolve_path, validate_spec


def ffprobe_summary(mp4_path: str) -> dict:
    raw = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", mp4_path],
        text=True,
    )
    data = json.loads(raw)
    v = next((s for s in data["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in data["streams"] if s["codec_type"] == "audio"), {})
    return {
        "file": mp4_path,
        "size_mb": round(os.path.getsize(mp4_path) / (1024 * 1024), 2),
        "duration_s": round(float(data["format"]["duration"]), 3),
        "video": f"{v.get('codec_name')} {v.get('width')}x{v.get('height')} {v.get('pix_fmt')} {v.get('r_frame_rate')}",
        "audio": f"{a.get('codec_name')} {a.get('sample_rate')}Hz {a.get('channels')}ch",
    }


def volumedetect(mp4_path: str) -> dict:
    res = subprocess.run(
        ["ffmpeg", "-i", mp4_path, "-af", "volumedetect", "-vn", "-sn", "-dn", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    out = {}
    for line in res.stderr.splitlines():
        if "mean_volume:" in line:
            out["mean_db"] = line.split("mean_volume:")[-1].strip()
        elif "max_volume:" in line:
            out["max_db"] = line.split("max_volume:")[-1].strip()
    return out


def main():
    ap = argparse.ArgumentParser(description="Station 05: Mix customizable audio variants & run post-render QA")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out-dir", default=os.path.expanduser("~/Downloads"))
    ap.add_argument("--version-tag", default=None, help="Optional suffix e.g. 'v5' (defaults to spec.version_tag or 'v1')")
    ap.add_argument("--mode", default=None, help="Override spec.audio.mode (vo-only|vo-sfx|vo-bgm|full|both)")
    args = ap.parse_args()
    os.makedirs(os.path.abspath(args.out_dir), exist_ok=True)

    spec_path = os.path.abspath(args.spec)
    project_dir = os.path.dirname(spec_path)
    spec = json.load(open(spec_path, encoding="utf-8"))
    validate_spec(spec)

    work_dir = os.path.join(project_dir, "work")
    tl_path = os.path.join(work_dir, "audio", "timeline.json")
    vo_path = os.path.join(work_dir, "audio", "voiceover-full.wav")
    raw_mp4 = os.path.join(work_dir, "raw-video.mp4")
    sfx_path = os.path.join(work_dir, "audio", "sfx-events.json")
    stems_dir = os.path.join(work_dir, "audio", "mix_stems")
    qa_dir = os.path.join(work_dir, "qa")
    os.makedirs(qa_dir, exist_ok=True)

    timeline = json.load(open(tl_path, encoding="utf-8"))
    events = build_sfx_events(spec, timeline)
    with open(sfx_path, "w", encoding="utf-8") as fp:
        json.dump(events, fp, ensure_ascii=False, indent=2)
    print(f"[MIX] Auto-generated {len(events)} synced SFX events -> {sfx_path}")

    audio_cfg = spec.get("audio", {})
    mode = args.mode or audio_cfg.get("mode", "both")
    vtag = args.version_tag or spec.get("version_tag", "v1")
    out_prefix = os.path.join(args.out_dir, f"{spec['project_slug']}-{vtag}")

    bgm_arg = audio_cfg.get("bgm", "auto")
    if bgm_arg != "auto":
        bgm_arg = resolve_path(project_dir, bgm_arg)

    cmd = [
        sys.executable, AUDIO_MIX,
        "--in-video", raw_mp4,
        "--in-vo", vo_path,
        "--out-prefix", out_prefix,
        "--mode", mode,
        "--bgm", bgm_arg,
        "--bgm-idle-db", str(audio_cfg.get("bgm_idle_db", -18.5)),
        "--bgm-duck-db", str(audio_cfg.get("bgm_duck_db", -7.0)),
        "--sfx-events", sfx_path,
        "--sfx-density", audio_cfg.get("sfx_density", "standard"),
        "--sfx-gain-db", str(audio_cfg.get("sfx_gain_db", -9.5)),
        "--save-stems-dir", stems_dir,
    ]
    subprocess.run(cmd, check=True)

    suffixes = ["-vo-only", "-bgm-sfx"] if mode == "both" else [{"vo-only": "-vo-only", "vo-sfx": "-sfx", "vo-bgm": "-bgm", "full": "-bgm-sfx"}[mode]]
    deliverables = []
    for suf in suffixes:
        mp4 = f"{out_prefix}{suf}.mp4"
        info = ffprobe_summary(mp4)
        info["volume"] = volumedetect(mp4)
        deliverables.append(info)

    # Extract 6 representative QA keyframes across chapters from the primary deliverable
    primary_mp4 = deliverables[-1]["file"]
    dur = float(timeline["total_duration"])
    sample_ts = [
        ("01_opening", min(3.0, dur * 0.05)),
        ("02_pain", min(13.0, dur * 0.12)),
        ("03_laptop", min(19.5, dur * 0.17)),
        ("04_mid_a", dur * 0.48),
        ("05_mid_b", dur * 0.72),
        ("06_closing", max(0.0, dur - 4.0)),
    ]
    keyframes = []
    for label, ts in sample_ts:
        jpg = os.path.join(qa_dir, f"qa-{label}.jpg")
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", primary_mp4, "-vframes", "1", jpg],
            check=True,
        )
        keyframes.append({"label": label, "t": round(ts, 2), "path": jpg})

    report = {
        "project_slug": spec["project_slug"],
        "ssot_verified": timeline.get("ssot_verified", False),
        "gate5_verified": timeline.get("gate5_verified", False),
        "gate5_blips_trimmed": timeline.get("gate5_blips_trimmed", 0),
        "sfx_event_count": len(events),
        "deliverables": deliverables,
        "keyframes": keyframes,
    }
    report_path = os.path.join(qa_dir, "qa-report.json")
    with open(report_path, "w", encoding="utf-8") as fp:
        json.dump(report, fp, ensure_ascii=False, indent=2)
    print(f"[QA DONE] Report -> {report_path}")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
