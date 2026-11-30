#!/bin/bash
# Keeps the Mac awake during US market hours (owner request 2026-12-01). launchd keeps this running
# (com.optionsplatform.awake). Each minute inside the window it holds a 150-second "no sleep" assertion, so the
# assertions overlap; outside the window it holds none and the Mac sleeps as usual.
# Window: Monday-Friday 09:00-16:30 New York time (holidays included; harmless). The Mac's own wake schedule
# (pmset repeat, set by setup_unattended_mac.sh) wakes it shortly before.
set -uo pipefail
in_window() {
  local dow hm
  dow="$(TZ=America/New_York date +%u)"          # 1 = Monday ... 7 = Sunday
  hm="$(TZ=America/New_York date +%H%M)"
  [ "$dow" -le 5 ] && [ "$((10#$hm))" -ge 900 ] && [ "$((10#$hm))" -lt 1630 ]
}
[ "${1:-}" = "--check" ] && { in_window && echo in || echo out; exit 0; }
while true; do
  if in_window; then
    caffeinate -i -s -t 150 &                    # idle and system sleep (system sleep only on power)
  fi
  sleep 60
done
