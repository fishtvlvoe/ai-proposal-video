#!/usr/bin/env bash
# One-command local setup for the ai-proposal-video skill pack.
# Installs Python deps (uv), Node deps (pnpm), Playwright Chromium, then runs doctor.
set -euo pipefail
cd "$(dirname "$0")/.."

missing=0
check_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "MISSING: $1 — $2" >&2
    missing=1
  fi
}

check_cmd uv "install uv: https://docs.astral.sh/uv/getting-started/installation/"
check_cmd node "install Node.js 20 LTS or newer: https://nodejs.org/"
check_cmd pnpm "run: npm install -g pnpm"
check_cmd ffmpeg "macOS: brew install ffmpeg / Debian: sudo apt install ffmpeg"
check_cmd ffprobe "bundled with ffmpeg"

if [ "$missing" -ne 0 ]; then
  echo "Please install the missing tools above, then run scripts/setup.sh again." >&2
  exit 1
fi

echo "[1/4] uv sync"
uv sync

echo "[2/4] pnpm install"
pnpm install

if [ -n "${PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH:-}" ]; then
  if [ ! -x "${PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH}" ]; then
    echo "MISSING: PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=${PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH} is not executable" >&2
    exit 1
  fi
  echo "[3/4] Playwright Chromium: using ${PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH} (skip download)"
else
  echo "[3/4] Playwright Chromium"
  pnpm exec playwright-core install chromium
fi

echo "[4/4] doctor"
uv run python engine/doctor.py

echo "Setup complete. Optional AI B-roll: uv tool install gflow-cli && gflow auth login"
