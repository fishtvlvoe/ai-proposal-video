#!/usr/bin/env bash
# Cross-platform gflow wrapper (v2 — PID-scoped macOS AppKit backgrounder):
# On macOS, detects ONLY Chrome/Chromium processes spawned for `gflow-cli/profile_*`,
# hides those exact PIDs via native AppKit NSRunningApplication.hide() so they never
# block the user's active window (even if the user is using their own Google Chrome!),
# and immediately restores whatever app the user was just operating.
# Interactive `gflow auth login` is passed through visibly untouched.
set -euo pipefail

GFLOW_BIN="${GFLOW_BIN:-$(command -v gflow || true)}"
if [ -z "$GFLOW_BIN" ]; then
  echo "ERROR: 'gflow' not found in PATH. Install via: uv tool install gflow-cli" >&2
  exit 127
fi

# Interactive auth login is always visible. Other commands default to headless so
# B-roll generation never steals desktop focus; set GFLOW_CLI_BROWSER_VISIBILITY=headed
# to force a visible browser when a UI flow is not yet supported headless.
if [ "${1:-}" = "auth" ] && [ "${2:-}" = "login" ]; then
  exec "$GFLOW_BIN" "$@"
fi
export GFLOW_CLI_BROWSER_VISIBILITY="${GFLOW_CLI_BROWSER_VISIBILITY:-headless}"

# Non-macOS or headless mode: no browser window to hide, exec directly
if [ "$(uname -s)" != "Darwin" ] || [ "$GFLOW_CLI_BROWSER_VISIBILITY" = "headless" ]; then
  exec "$GFLOW_BIN" "$@"
fi

# Single lightweight JXA/AppKit watcher (zero per-tick subprocess fork storm)
osascript -l JavaScript - "${GFLOW_QUIET_DEBUG:-0}" << 'JXA_EOF' &
ObjC.import("AppKit");
ObjC.import("Foundation");

function run(argv) {
  const debug = argv[0] === "1";
  const ws = $.NSWorkspace.sharedWorkspace;
  const app = Application.currentApplication();
  app.includeStandardAdditions = true;

  function findGflowBrowserPids() {
    try {
      const out = app.doShellScript("ps -eo pid=,args= | grep 'gflow-cli/profile_' | grep -v -- '--type=' | grep -v grep | awk '{print $1}' || true");
      if (!out) return [];
      return out.split(/\s+/).map(s => parseInt(s, 10)).filter(n => !isNaN(n) && n > 0);
    } catch (e) {
      return [];
    }
  }

  let lastUserPid = ws.frontmostApplication ? ws.frontmostApplication.processIdentifier : 0;
  const hiddenOnce = new Set();

  while (true) {
    const gflowPids = findGflowBrowserPids();
    const gflowSet = new Set(gflowPids);
    const frontApp = ws.frontmostApplication;
    const frontPid = frontApp ? frontApp.processIdentifier : 0;

    if (frontPid > 0 && !gflowSet.has(frontPid)) {
      lastUserPid = frontPid;
    }

    for (const pid of gflowPids) {
      const target = $.NSRunningApplication.runningApplicationWithProcessIdentifier(pid);
      if (target && !target.isNil()) {
        if (!target.hidden) {
          target.hide;
          if (debug && !hiddenOnce.has(pid)) {
            console.log("[gflow-quiet] hid Flow Chrome pid=" + pid + " (kept user pid=" + lastUserPid + ")");
            hiddenOnce.add(pid);
          }
        }
      }
      if (frontPid === pid && lastUserPid > 0 && lastUserPid !== pid) {
        const userApp = $.NSRunningApplication.runningApplicationWithProcessIdentifier(lastUserPid);
        if (userApp && !userApp.isNil()) {
          userApp.activateWithOptions($.NSApplicationActivateIgnoringOtherApps);
          if (debug) {
            console.log("[gflow-quiet] restored focus to user pid=" + lastUserPid);
          }
        }
      }
    }
    $.NSThread.sleepForTimeInterval(0.08);
  }
}
JXA_EOF
WATCHER_PID=$!

cleanup() {
  kill "$WATCHER_PID" 2>/dev/null || true
}
trap cleanup EXIT

exec_status=0
"$GFLOW_BIN" "$@" || exec_status=$?
exit "$exec_status"
