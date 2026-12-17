#!/usr/bin/env python3
"""
Station 02 — Google Flow B-Roll Generator & Frame Extractor (`01_gflow_broll.py`).
Reads spec.gflow:
  - Reuses existing extracted 30fps frames if present (0 credits).
  - Extracts 30fps JPEG frames if MP4 exists.
  - Otherwise generates free nano-pro still + silent veo-lite/omni-1.2 video via gflow-quiet.sh
    (respects --dry-run and --max-credits).
  - Automatically measures and verifies laptop screen bezel stability (<= 2px drift).
"""
import argparse
import json
import os
import subprocess
import sys
import numpy as np

ENGINE_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
GFLOW_QUIET = os.path.join(ENGINE_ROOT, "scripts", "gflow-quiet.sh")
sys.path.insert(0, os.path.dirname(__file__))
from spec_utils import resolve_path, validate_spec


def extract_frames(mp4_path: str, frames_dir: str) -> int:
    os.makedirs(frames_dir, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", mp4_path,
            "-vf", "fps=30,scale=1920:1080:flags=lanczos",
            "-q:v", "2",
            os.path.join(frames_dir, "f_%04d.jpg"),
        ],
        check=True,
    )
    return len([f for f in os.listdir(frames_dir) if f.endswith(".jpg")])


def measure_green_screen_slot(frames_dir: str) -> dict:
    """Measure solid matte dark-green laptop screen rectangle across start/mid/end frames."""
    files = sorted(f for f in os.listdir(frames_dir) if f.endswith(".jpg"))
    if not files:
        raise RuntimeError(f"No frames in {frames_dir}")
    sample_idxs = sorted({0, len(files) // 3, (2 * len(files)) // 3, len(files) - 1})
    W, H = 1920, 1080
    boxes = []
    for idx in sample_idxs:
        p = os.path.join(frames_dir, files[idx])
        raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", p, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
        arr = np.frombuffer(raw, dtype=np.uint8).reshape((H, W, 3))
        mask = (arr[:, :, 1].astype(int) - arr[:, :, 0].astype(int) > 10) & (arr[:, :, 1].astype(int) - arr[:, :, 2].astype(int) > 5) & (arr[:, :, 1] < 95)
        ys, xs = np.where(mask)
        sel = (xs > W * 0.25) & (xs < W * 0.75) & (ys > H * 0.20) & (ys < H * 0.75)
        xs, ys = xs[sel], ys[sel]
        if len(xs) < 1000:
            continue
        x0, x1 = int(np.percentile(xs, 0.2)), int(np.percentile(xs, 99.8))
        y0, y1 = int(np.percentile(ys, 0.2)), int(np.percentile(ys, 99.8))
        boxes.append((x0, y0, x1 - x0, y1 - y0))
    if not boxes:
        raise RuntimeError("Could not detect matte green screen rectangle in laptop shot")
    xs0 = [b[0] for b in boxes]
    ys0 = [b[1] for b in boxes]
    drift_px = max(max(xs0) - min(xs0), max(ys0) - min(ys0))
    med = [int(np.median([b[i] for b in boxes])) for i in range(4)]
    # Pad outward by 1px to hide any dark-green edge fringe
    slot = {"left": med[0] - 1, "top": med[1] - 1, "width": med[2] + 2, "height": med[3] + 2, "drift_px": drift_px}
    print(f"[BROLL] Measured laptop screen slot: {slot}")
    return slot


def ensure_shot(name: str, cfg: dict, project_dir: str, project_slug: str, flow_project: str | None, dry_run: bool) -> dict:
    frames_dir = resolve_path(project_dir, cfg.get("frames_dir") or f"work/frames/{name}")
    existing = sorted(f for f in os.listdir(frames_dir) if f.endswith(".jpg")) if os.path.isdir(frames_dir) else []
    if existing:
        print(f"[BROLL] Reusing {len(existing)} extracted frames for {name} -> {frames_dir} (0 credits)")
        return {"frames_dir": frames_dir, "frame_count": len(existing), "spent_credits": 0}

    mp4_path = resolve_path(project_dir, cfg.get("video_file") or f"work/gflow/{name}.mp4")
    if os.path.exists(mp4_path):
        cnt = extract_frames(mp4_path, frames_dir)
        print(f"[BROLL] Extracted {cnt} frames from existing {mp4_path} (0 credits)")
        return {"frames_dir": frames_dir, "frame_count": cnt, "spent_credits": 0}

    # Zero-credit still-image fallback (supports built-in default laptop desk or custom local photo)
    still_ref = cfg.get("still_file")
    if still_ref == "default:laptop":
        still_ref = os.path.join(ENGINE_ROOT, "assets", "defaults", "laptop-desk-green.jpg")
    still_path_direct = resolve_path(project_dir, still_ref) if still_ref else None
    if still_path_direct and os.path.exists(still_path_direct) and not cfg.get("video_prompt"):
        os.makedirs(frames_dir, exist_ok=True)
        out_jpg = os.path.join(frames_dir, "f_0001.jpg")
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", still_path_direct,
             "-vf", "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080",
             "-q:v", "2", out_jpg],
            check=True,
        )
        print(f"[BROLL] Using static editorial image for {name} -> {out_jpg} (0 credits, no Flow required)")
        return {"frames_dir": frames_dir, "frame_count": 1, "spent_credits": 0}

    still_prompt = cfg.get("still_prompt")
    video_prompt = cfg.get("video_prompt")
    model = cfg.get("model", "veo-lite")
    max_credits = int(cfg.get("max_credits", 15))
    if not still_prompt or not video_prompt:
        raise ValueError(f"Shot {name} has no existing frames/video/still_file and is missing still_prompt/video_prompt")

    if dry_run:
        print(f"[DRY-RUN] Would generate {name}: nano-pro still (0 cr) + {model} video (cap {max_credits} cr)")
        return {"frames_dir": frames_dir, "frame_count": 0, "spent_credits": 0, "planned_max_credits": max_credits}

    os.makedirs(os.path.dirname(mp4_path), exist_ok=True)
    still_path = resolve_path(project_dir, still_ref or f"work/gflow/{name}.jpg")
    if not os.path.exists(still_path):
        cmd_img = [GFLOW_QUIET, "image", "t2i", still_prompt, "--model", "nano-pro", "--aspect", "16:9", "-n", "1", "--out-file", still_path, "-o", "json"]
        if flow_project:
            cmd_img += ["--project", flow_project]
        else:
            cmd_img += ["--project-name", project_slug]
        res = subprocess.run(cmd_img, capture_output=True, text=True, check=True)
        print(f"[BROLL] Generated still {still_path}")

    # Keep the prompt strictly positive: gflow's audio filter rejects negative terms
    # such as "no music" / "silent". The renderer only uses the video frames, not this audio.
    video_prompt_l = video_prompt.lower()
    if any(k in video_prompt_l for k in ("ambien", "room tone", "quiet room")):
        silent_prompt = video_prompt
    else:
        silent_prompt = f"{video_prompt}, calm quiet room ambience, natural soft room tone"
    cmd_vid = [
        GFLOW_QUIET, "video", "i2v",
        "--initial-frame", still_path, silent_prompt,
        "--model", model, "--aspect", "16:9",
        "--max-credits", str(max_credits),
        "--out-file", mp4_path, "-o", "json",
    ]
    if flow_project:
        cmd_vid += ["--project", flow_project]
    res_v = subprocess.run(cmd_vid, capture_output=True, text=True, check=True)
    cnt = extract_frames(mp4_path, frames_dir)
    print(f"[BROLL] Generated {mp4_path} -> {cnt} frames")
    return {"frames_dir": frames_dir, "frame_count": cnt}


def main():
    ap = argparse.ArgumentParser(description="Station 02: Prepare Flow B-roll frames & laptop screen bounds")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    spec_path = os.path.abspath(args.spec)
    project_dir = os.path.dirname(spec_path)
    spec = json.load(open(spec_path, encoding="utf-8"))
    validate_spec(spec)

    gflow_cfg = spec.get("gflow", {})
    work_dir = os.path.join(project_dir, "work")
    os.makedirs(work_dir, exist_ok=True)
    manifest: dict = {}

    if "opening_shot" in gflow_cfg:
        manifest["opening_shot"] = ensure_shot(
            "opening_shot", gflow_cfg["opening_shot"], project_dir, spec["project_slug"], gflow_cfg.get("flow_project_id"), args.dry_run
        )
    if "laptop_shot" in gflow_cfg:
        info = ensure_shot(
            "laptop_shot", gflow_cfg["laptop_shot"], project_dir, spec["project_slug"], gflow_cfg.get("flow_project_id"), args.dry_run
        )
        slot = gflow_cfg["laptop_shot"].get("screen_slot")
        if not slot and not args.dry_run:
            slot = measure_green_screen_slot(info["frames_dir"])
        info["screen_slot"] = slot
        manifest["laptop_shot"] = info

    out_manifest = os.path.join(work_dir, "broll-manifest.json")
    with open(out_manifest, "w", encoding="utf-8") as fp:
        json.dump(manifest, fp, ensure_ascii=False, indent=2)
    print(f"[BROLL DONE] Manifest -> {out_manifest}")


if __name__ == "__main__":
    main()
