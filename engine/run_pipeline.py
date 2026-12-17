#!/usr/bin/env python3
"""
Master Pipeline CLI (`run_pipeline.py`) for Proposal Video Engine.
Run all stages or any subset from a single `video-spec.json`:
  python3 engine/run_pipeline.py --spec projects/<client>/video-spec.json
  python3 engine/run_pipeline.py --spec projects/<client>/video-spec.json --steps mix --mode both
  python3 engine/run_pipeline.py --spec projects/<client>/video-spec.json --dry-run
"""
import argparse
import os
import subprocess
import sys

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
ALL_STEPS = ["broll", "voice", "render", "mix"]


def main():
    ap = argparse.ArgumentParser(description="Run reusable Hybrid C-Mode proposal video pipeline")
    ap.add_argument("--spec", required=True, help="Path to project video-spec.json")
    ap.add_argument("--steps", default="broll,voice,render,mix", help="Comma-separated subset of: broll,voice,render,mix")
    ap.add_argument("--out-dir", default=os.path.expanduser("~/Downloads"), help="Final MP4 output directory")
    ap.add_argument("--version-tag", default=None, help="Output version suffix (e.g. 'v1', 'v5')")
    ap.add_argument("--mode", default=None, help="Override audio mode (vo-only|vo-sfx|vo-bgm|full|both)")
    ap.add_argument("--dry-run", action="store_true", help="Validate spec & preview Flow credit plan without generating")
    args = ap.parse_args()

    spec_path = os.path.abspath(args.spec)
    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    for s in steps:
        if s not in ALL_STEPS:
            raise SystemExit(f"Unknown step {s!r}; valid steps: {ALL_STEPS}")

    if "broll" in steps:
        cmd = [sys.executable, os.path.join(ENGINE_DIR, "01_gflow_broll.py"), "--spec", spec_path]
        if args.dry_run:
            cmd.append("--dry-run")
        subprocess.run(cmd, check=True)
        if args.dry_run:
            print("[DRY-RUN] Validation and B-roll quote check passed. Stopping before synthesis/render.")
            return

    if "voice" in steps:
        subprocess.run([sys.executable, os.path.join(ENGINE_DIR, "02_voice_ssot.py"), "--spec", spec_path], check=True)

    if "render" in steps:
        subprocess.run(["node", os.path.join(ENGINE_DIR, "04_render.mjs"), "--spec", spec_path], check=True)

    if "mix" in steps:
        cmd = [sys.executable, os.path.join(ENGINE_DIR, "05_mix_and_qa.py"), "--spec", spec_path, "--out-dir", args.out_dir]
        if args.version_tag:
            cmd += ["--version-tag", args.version_tag]
        if args.mode:
            cmd += ["--mode", args.mode]
        subprocess.run(cmd, check=True)

    print("[PIPELINE COMPLETE]")


if __name__ == "__main__":
    main()
