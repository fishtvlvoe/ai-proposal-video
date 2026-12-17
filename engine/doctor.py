#!/usr/bin/env python3
"""Environment health check (`doctor.py`) for Proposal Video Engine."""
import importlib.util
import os
import shutil
import subprocess
import sys

ENGINE_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def check_cmd(name: str, required: bool, hint: str) -> bool:
    path = shutil.which(name)
    status = "PASS" if path else ("FAIL" if required else "OPT ")
    detail = path or f"missing -> {hint}"
    print(f"[{status}] {name:14s} {detail}")
    return bool(path) or (not required)


def check_py_mod(mod: str, required: bool, hint: str) -> bool:
    ok = importlib.util.find_spec(mod) is not None
    status = "PASS" if ok else ("FAIL" if required else "OPT ")
    detail = "installed" if ok else f"missing -> {hint}"
    print(f"[{status}] py:{mod:11s} {detail}")
    return ok or (not required)


def main():
    print(f"=== Proposal Video Engine Doctor ({ENGINE_ROOT}) ===")
    ok = True
    ok &= check_cmd("ffmpeg", True, "brew install ffmpeg (macOS) / winget install Gyan.FFmpeg (Windows)")
    ok &= check_cmd("ffprobe", True, "bundled with ffmpeg")
    ok &= check_cmd("node", True, "https://nodejs.org (v20+)")
    ok &= check_cmd("pnpm", True, "npm install -g pnpm")
    ok &= check_py_mod("numpy", True, "uv sync")
    ok &= check_py_mod("scipy", True, "uv sync")
    ok &= check_py_mod("soundfile", True, "uv sync")
    ok &= check_py_mod("edge_tts", False, "uv sync (free cross-platform TTS)")
    check_cmd("gflow", False, "uv tool install gflow-cli (optional, for AI B-roll)")
    check_py_mod("bluemagpie", False, "optional Apple Silicon local Taiwan Mandarin TTS")

    pw_dir = os.path.join(ENGINE_ROOT, "node_modules", "playwright-core")
    pw_ok = os.path.isdir(pw_dir)
    print(f"[{'PASS' if pw_ok else 'FAIL'}] playwright-core {'installed' if pw_ok else 'missing -> run: pnpm install'}")
    ok &= pw_ok

    # Check Chromium binary via node
    if pw_ok and shutil.which("node"):
        res = subprocess.run(
            ["node", "-e", "import('playwright-core').then(async p=>{const o={headless:true}; if(process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH) o.executablePath=process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH; const b=await p.chromium.launch(o); await b.close(); console.log('ok');})"],
            cwd=ENGINE_ROOT, capture_output=True, text=True,
        )
        cr_ok = res.returncode == 0
        print(f"[{'PASS' if cr_ok else 'FAIL'}] chromium       {'launchable' if cr_ok else 'run: pnpm exec playwright-core install chromium (or set PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH to an existing Chromium/Chrome)'}")
        ok &= cr_ok

    print("----------------------------------------------------")
    print("RESULT:", "READY" if ok else "ISSUES FOUND (see [FAIL] items above)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
