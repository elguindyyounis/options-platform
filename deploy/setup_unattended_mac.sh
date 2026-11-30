#!/bin/bash
# One-time setup so the platform keeps running while the owner sleeps (owner request 2026-12-01, items 1-3):
#   1. IB Gateway, logged in to the PAPER account by IBC: daily auto-restart, weekly full re-login, restarted if it stops.
#   2. The Mac stays awake during US market hours (and wakes itself shortly before them).
#   3. An alarm when IBKR data stops during market hours (Mac notification; phone push if a ntfy topic is set).
# Safe to re-run. It never prints the password. Usage:
#   bash ~/Applications/OptionsPlatform/deploy/setup_unattended_mac.sh
#
# Before running: download "IB Gateway - Stable" for macOS from interactivebrokers.com and install it (it goes to
# ~/Applications/IB Gateway <version>), then QUIT Trader Workstation: one paper username cannot be logged in twice.
set -euo pipefail
umask 077
APP="${OPTPLAT_APP_DIR:-$HOME/Applications/OptionsPlatform}"
DATA="${OPTPLAT_DATA_DIR:-$HOME/Library/Application Support/OptionsPlatform}"
AGENTS="$HOME/Library/LaunchAgents"
IBC_VERSION="3.24.2"                       # IBC is retired (1 Sep 2026); this is its final release
IBC_DIR="$HOME/Applications/IBC"
IBC_INI="$HOME/ibc/config.ini"
API_PORT=7497                              # the port the platform (and the Alerter) already use; a paper port
mkdir -p "$DATA" "$AGENTS" "$HOME/ibc/logs"

# ---- 1. IB Gateway + IBC -------------------------------------------------------------------------------------------
GW_DIR="$(ls -d "$HOME/Applications/IB Gateway "*/ 2>/dev/null | sort -V | tail -n1 || true)"
if [ -z "$GW_DIR" ] || [ ! -d "$GW_DIR/jars" ]; then
  echo "IB Gateway is not installed. Download 'IB Gateway - Stable' for macOS from interactivebrokers.com, install it,"
  echo "then run this script again."; exit 1
fi
GW_VERSION="$(basename "$GW_DIR" | sed 's/^IB Gateway //')"
echo "Found IB Gateway $GW_VERSION"
if pgrep -f "Trader Workstation" >/dev/null 2>&1; then
  echo "Trader Workstation is running. Quit it first (File > Exit): the paper login can only be used once."; exit 1
fi

if [ ! -x "$IBC_DIR/scripts/ibcstart.sh" ]; then
  echo "Installing IBC $IBC_VERSION into $IBC_DIR"
  tmp="$(mktemp -d)"
  curl -fsSL -o "$tmp/ibc.zip" "https://github.com/IbcAlpha/IBC/releases/download/$IBC_VERSION/IBCMacos-$IBC_VERSION.zip"
  mkdir -p "$IBC_DIR" && unzip -q -o "$tmp/ibc.zip" -d "$IBC_DIR" && rm -rf "$tmp"
  chmod u+x "$IBC_DIR"/*.sh "$IBC_DIR"/scripts/*.sh
fi

if [ ! -f "$IBC_INI" ]; then
  echo "Your IBKR PAPER trading login (the paper username, not your live one). Nothing is shown while you type the password."
  read -r -p "Paper username: " IB_USER
  read -r -s -p "Paper password: " IB_PW; echo
  [ -n "$IB_USER" ] && [ -n "$IB_PW" ] || { echo "Both are needed."; exit 1; }
  {
    echo "# Written by setup_unattended_mac.sh. Holds your paper password: keep it private (mode 600)."
    echo "IbLoginId=$IB_USER"
    echo "IbPassword=$IB_PW"
    echo "TradingMode=paper"
    echo "AcceptNonBrokerageAccountWarning=yes"       # the 'this is a paper account' notice
    echo "ExistingSessionDetectedAction=primary"
    echo "ReadOnlyApi=no"
    echo "OverrideTwsApiPort=$API_PORT"
    echo "AcceptIncomingConnectionAction=reject"      # only this computer connects (localhost needs no dialog)
    echo "AllowBlindTrading=no"
    echo "AutoRestartTime=11:30 AM"                   # daily restart, Bangkok time, outside US hours; no re-login
    echo "ColdRestartTime=14:00"                      # Sundays after 01:00 New York: the weekly full login
    echo "ReloginAfterSecondFactorAuthenticationTimeout=no"
    echo "LoginDialogDisplayTimeout=60"
    echo "MinimizeMainWindow=yes"
    echo "CommandServerPort=0"
    echo "SuppressInfoMessages=yes"
  } >"$IBC_INI"
  unset IB_PW
fi
chmod 600 "$IBC_INI"

cat >"$HOME/ibc/run-gateway.sh" <<EOF
#!/bin/bash
# Started by launchd (com.optionsplatform.ibgateway). IBC logs in and restarts the Gateway each day by itself.
exec "$IBC_DIR/scripts/ibcstart.sh" "$GW_VERSION" --gateway "--tws-path=$HOME/Applications" "--ibc-path=$IBC_DIR" \\
  "--ibc-ini=$IBC_INI" --mode=paper --on2fatimeout=exit
EOF
chmod 700 "$HOME/ibc/run-gateway.sh"

write_plist() {  # label, extra keys, program arguments...
  local label="$1"; shift; local extra="$1"; shift
  { echo '<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict>'
    echo "<key>Label</key><string>$label</string><key>ProgramArguments</key><array>"
    for a in "$@"; do echo "<string>$a</string>"; done
    echo "</array>$extra<key>RunAtLoad</key><true/><key>StandardOutPath</key><string>$DATA/$label.log</string><key>StandardErrorPath</key><string>$DATA/$label.log</string></dict></plist>"; } >"$AGENTS/$label.plist"
}
# KeepAlive: if IBC ever exits (weekly re-login, a crash), launchd starts it again a minute later.
write_plist com.optionsplatform.ibgateway '<key>KeepAlive</key><true/><key>ThrottleInterval</key><integer>60</integer>' \
  /bin/bash "$HOME/ibc/run-gateway.sh"

# ---- 2. Stay awake in US hours -------------------------------------------------------------------------------------
write_plist com.optionsplatform.awake '<key>KeepAlive</key><true/>' /bin/bash "$APP/deploy/stay_awake.sh"

# ---- 3. Data alarm (every 5 minutes) -------------------------------------------------------------------------------
write_plist com.optionsplatform.feedalarm '<key>StartInterval</key><integer>300</integer>' \
  "$APP/.venv/bin/python" -m optplat.feed_alarm
if ! grep -q '^OPTPLAT_ALERT_NTFY_TOPIC=' "$DATA/config.env" 2>/dev/null; then
  TOPIC="optplat-$("$APP/.venv/bin/python" -c 'import secrets;print(secrets.token_hex(8))')"
  echo "OPTPLAT_ALERT_NTFY_TOPIC=$TOPIC" >>"$DATA/config.env"
fi
TOPIC="$(sed -n 's/^OPTPLAT_ALERT_NTFY_TOPIC=//p' "$DATA/config.env" | head -n1)"

for l in com.optionsplatform.ibgateway com.optionsplatform.awake com.optionsplatform.feedalarm; do
  launchctl bootout "gui/$(id -u)/$l" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$AGENTS/$l.plist"
done

echo
echo "Done. IB Gateway is starting and logging in to the paper account (about a minute)."
echo "Wake before US hours: macOS asks for YOUR MAC password once to schedule it."
sudo pmset repeat wakeorpoweron MTWRF 20:15:00 || echo "Skipped: the Mac will not wake itself; keep it awake in the evening."
echo
echo "Phone alerts: install the free 'ntfy' app and subscribe to this topic (keep it private):"
echo "    $TOPIC"
echo "Keep the Mac plugged in, with the lid open (a closed MacBook lid sleeps anyway)."
