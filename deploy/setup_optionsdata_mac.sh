#!/bin/bash
# One-time setup of the ThetaData Terminal and the options download on the owner's Mac (DATA-PLAN-2026-12-05,
# build spec item 1). The owner runs it once after buying ThetaData Options Standard (or Claude runs it by computer
# use while the owner types the key). Safe to re-run. Each check stops with a one-line reason before it changes
# anything. No Homebrew, no sudo. The key or password is typed by the owner, written to an owner-only file and never
# shown.
#
#   bash deploy/setup_optionsdata_mac.sh
#
# Ends with a test: list SPY expirations, then count one known day (2024-03-15) of 1-minute quotes: PASS or FAIL.
set -euo pipefail
umask 077
TT="${OPTPLAT_THETA_DIR:-$HOME/Applications/ThetaTerminal}"
APP="${OPTPLAT_APP_DIR:-$HOME/Applications/OptionsPlatform}"
DATA="${OPTPLAT_DATA_DIR:-$HOME/Library/Application Support/OptionsPlatform}"
OD="${OPTPLAT_OPTIONSDATA_DIR:-$HOME/OptionsData}"
AGENTS="$HOME/Library/LaunchAgents"
PY="$APP/.venv/bin/python"
PORT=25503
TERMINAL=com.optionsplatform.thetaterminal
JOB=com.optionsplatform.optionsdata
JAR_URL="https://downloads.thetadata.us/ThetaTerminalv3.jar"
JRE_META="https://api.adoptium.net/v3/assets/latest/21/hotspot?architecture=aarch64&image_type=jre&os=mac&vendor=eclipse"
DOMAIN="gui/$(id -u)"
fail() { echo "STOP: $*" >&2; exit 1; }
say() { echo "== $*"; }
listening() { lsof -nP -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | awk 'NR>1{print $9}' || true; }

[ "$(uname -s)" = Darwin ] || fail "this script is for the Mac"
[ "$(uname -m)" = arm64 ] || fail "expected an Apple silicon Mac (arm64)"
[ -x "$PY" ] || fail "the platform is not installed at $APP (run deploy/install_mac.sh first)"
"$PY" -c "import optplat.optionsdata.job" 2>/dev/null || fail "the installed platform is older than the options download; wait for it to update from stable"
mkdir -p "$OD" "$DATA" "$AGENTS" && chmod 700 "$OD"

if launchctl print "$DOMAIN/$TERMINAL" >/dev/null 2>&1; then
  say "the Terminal is already set up and loaded; running the test only"
else
  # 1. one Terminal per account: two kick each other off, so only launchd may start it
  if pgrep -f ThetaTerminal >/dev/null 2>&1; then
    fail "a ThetaTerminal is already running (pid $(pgrep -f ThetaTerminal | head -1)); quit it first, then re-run"
  fi
  holder=$(lsof -nP -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | awk 'NR==2{print $1" (pid "$2")"}' || true)
  [ -z "$holder" ] || fail "port $PORT is already taken by $holder"

  # 2. Java 21 or newer: an existing one, else Temurin 21 JRE into $TT/jre, checked against Adoptium's SHA-256
  find_java() {
    local j v
    for j in "$TT/jre/Contents/Home/bin/java" "$(/usr/libexec/java_home -v 21+ 2>/dev/null || true)/bin/java"; do
      [ -x "$j" ] || continue
      v=$("$j" -version 2>&1 | awk -F'"' '/version/{print $2; exit}' | cut -d. -f1)
      if [ -n "$v" ] && [ "$v" -ge 21 ] 2>/dev/null; then echo "$j"; return 0; fi
    done
    return 1
  }
  mkdir -p "$TT" && chmod 700 "$TT"
  if ! JAVA=$(find_java); then
    say "downloading the Temurin 21 Java runtime"
    meta=$(curl -fsSL "$JRE_META") || fail "could not reach api.adoptium.net"
    url=$(printf '%s' "$meta" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)[0]["binary"]["package"]["link"])') \
      || fail "unexpected answer from api.adoptium.net"
    want=$(printf '%s' "$meta" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)[0]["binary"]["package"]["checksum"])') \
      || fail "unexpected answer from api.adoptium.net"
    tmp=$(mktemp -d)
    curl -fsSL -o "$tmp/jre.tar.gz" "$url" || fail "the Java download failed"
    got=$(shasum -a 256 "$tmp/jre.tar.gz" | awk '{print $1}')
    [ "$got" = "$want" ] || fail "the Java download does not match its published SHA-256"
    rm -rf "$TT/jre" && mkdir -p "$TT/jre" && tar -xzf "$tmp/jre.tar.gz" -C "$TT/jre" --strip-components 1
    rm -rf "$tmp"
    xattr -dr com.apple.quarantine "$TT/jre" 2>/dev/null || true
    JAVA=$(find_java) || fail "Java 21 is still not usable after the download"
  fi
  say "Java: $JAVA"

  # 3. the Terminal jar (curl downloads carry no quarantine flag; cleared anyway)
  if [ ! -f "$TT/ThetaTerminalv3.jar" ]; then
    curl -fsSL -o "$TT/ThetaTerminalv3.jar.part" "$JAR_URL" || fail "the ThetaTerminal download failed"
    mv "$TT/ThetaTerminalv3.jar.part" "$TT/ThetaTerminalv3.jar"
  fi
  xattr -d com.apple.quarantine "$TT/ThetaTerminalv3.jar" 2>/dev/null || true

  # 4. login, typed by the owner, never echoed
  if [ ! -f "$TT/.env" ] && [ ! -f "$TT/creds.txt" ]; then
    echo "ThetaData login. Paste the API key if your account page offers one; otherwise press Enter for email + password."
    read -r -s -p "API key (hidden): " KEY; echo
    if [ -n "$KEY" ]; then
      printf 'THETADATA_API_KEY=%s\n' "$KEY" > "$TT/.env" && chmod 600 "$TT/.env"
    else
      read -r -p "ThetaData email: " EMAIL
      read -r -s -p "ThetaData password (hidden): " PASS; echo
      printf '%s\n%s\n' "$EMAIL" "$PASS" > "$TT/creds.txt" && chmod 600 "$TT/creds.txt"
    fi
    unset KEY PASS
  fi

  # 5. first start writes the config next to the jar; then bind it to 127.0.0.1
  say "first start of the Terminal (up to 3 minutes)"
  (cd "$TT" && exec "$JAVA" -jar ThetaTerminalv3.jar >"$DATA/thetaterminal-setup.log" 2>&1) &
  first=$!
  for _ in $(seq 1 90); do [ -n "$(listening)" ] && break; kill -0 "$first" 2>/dev/null || break; sleep 2; done
  up=$(listening)
  kill "$first" 2>/dev/null || true; wait "$first" 2>/dev/null || true
  [ -n "$up" ] || fail "the Terminal did not start; read $DATA/thetaterminal-setup.log (login or Java problem)"
  CFG=$(grep -l -E '^[[:space:]]*port[[:space:]]*=' "$TT"/*.toml "$TT"/*.properties 2>/dev/null | head -1 || true)
  [ -n "$CFG" ] || fail "the Terminal wrote no config file next to the jar; read $DATA/thetaterminal-setup.log"
  grep -q -E '^[[:space:]]*host[[:space:]]*=' "$CFG" || fail "no host line in $CFG; set host to 127.0.0.1 there and re-run"
  case "$CFG" in
    *.toml) sed -i '' -E 's/^([[:space:]]*host[[:space:]]*=[[:space:]]*).*/\1"127.0.0.1"/' "$CFG" ;;
    *) sed -i '' -E 's/^([[:space:]]*host[[:space:]]*=[[:space:]]*).*/\1127.0.0.1/' "$CFG" ;;
  esac

  # 6. pin: run the jar the bootstrap put in lib/ (no auto-update on start); update deliberately, monthly
  PINNED=$(ls -t "$TT"/lib/*.jar 2>/dev/null | head -1 || true)
  if [ -n "$PINNED" ]; then say "pinned to $PINNED"; RUNJAR="$PINNED"
  else say "no lib/ jar found: running the bootstrap jar (it auto-updates on start)"; RUNJAR="$TT/ThetaTerminalv3.jar"; fi

  # 7. LaunchAgent for the Terminal: launchd is the only thing that starts it
  cat >"$AGENTS/$TERMINAL.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$TERMINAL</string>
  <key>ProgramArguments</key><array><string>$JAVA</string><string>-jar</string><string>$RUNJAR</string></array>
  <key>WorkingDirectory</key><string>$TT</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>60</integer>
  <key>StandardOutPath</key><string>$DATA/thetaterminal.log</string>
  <key>StandardErrorPath</key><string>$DATA/thetaterminal.log</string>
</dict></plist>
EOF
  plutil -lint "$AGENTS/$TERMINAL.plist" >/dev/null || fail "the Terminal LaunchAgent is not valid"
  launchctl bootstrap "$DOMAIN" "$AGENTS/$TERMINAL.plist" || fail "launchd would not load $TERMINAL"
fi

# 8. the Terminal must answer on 127.0.0.1 only
for _ in $(seq 1 90); do [ -n "$(listening)" ] && break; sleep 2; done
addrs=$(listening)
[ -n "$addrs" ] || fail "the Terminal is not listening on $PORT; read $DATA/thetaterminal.log"
for a in $addrs; do
  case "$a" in 127.0.0.1:*|\[::1\]:*) ;; *) fail "the Terminal listens on $a, not only on 127.0.0.1; fix host in its config" ;; esac
done

# 9. test before the download job is switched on
say "test: SPY expirations, then one day (2024-03-15) of 1-minute quotes, counted only"
if ! "$PY" -m optplat.optionsdata check-day SPY 2024-03-15; then
  fail "the test did not pass (see the line above); the download job was not switched on"
fi

# 10. the download job: every 15 minutes, one batch of at most ~14 minutes
if ! launchctl print "$DOMAIN/$JOB" >/dev/null 2>&1; then
  cat >"$AGENTS/$JOB.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$JOB</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>-m</string><string>optplat.optionsdata</string><string>run</string></array>
  <key>WorkingDirectory</key><string>$APP</string>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>900</integer>
  <key>StandardOutPath</key><string>$DATA/optionsdata.log</string>
  <key>StandardErrorPath</key><string>$DATA/optionsdata.log</string>
</dict></plist>
EOF
  plutil -lint "$AGENTS/$JOB.plist" >/dev/null || fail "the download LaunchAgent is not valid"
  launchctl bootstrap "$DOMAIN" "$AGENTS/$JOB.plist" || fail "launchd would not load $JOB"
fi
say "PASS: ThetaData Terminal on 127.0.0.1:$PORT, download job every 15 minutes. Progress: $PY -m optplat.optionsdata status"
