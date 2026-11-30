#!/bin/zsh
# Reefy launcher.  ./reefy.sh start | stop | status | login-on | login-off
# start: builds the two small binaries if needed, starts the input helper (unless one is
# already answering) and puts the wallpaper behind your desktop icons.
set -e
DIR="${0:A:h}"
PORT="${REEFY_PORT:-8765}"
BUILD="$DIR/.build"
AGENT="$HOME/Library/LaunchAgents/com.reefy.wallpaper.plist"

build() {
  mkdir -p "$BUILD"
  for name in helper wallpaper; do
    if [[ ! -x "$BUILD/reefy-$name" || "$DIR/$name.swift" -nt "$BUILD/reefy-$name" ]]; then
      echo "building reefy-$name ..."
      swiftc -O "$DIR/$name.swift" -o "$BUILD/reefy-$name"
    fi
  done
}
helper_up() { curl -s -m 2 -o /dev/null "http://127.0.0.1:$PORT/state"; }

case "${1:-start}" in
  start)
    build
    if helper_up; then
      echo "helper already answering on port $PORT (left as it is)"
    else
      [[ -z "$ANTHROPIC_API_KEY" ]] && echo "note: ANTHROPIC_API_KEY is not set, so no new species, hybrids or daily jokes until it is"
      (cd "$DIR" && nohup "$BUILD/reefy-helper" "$PORT" >"$BUILD/helper.log" 2>&1 &)
      for i in {1..20}; do helper_up && break; sleep 0.25; done
      helper_up || { echo "helper did not start; see $BUILD/helper.log"; exit 1; }
    fi
    pkill -f "$BUILD/reefy-wallpaper" 2>/dev/null || true
    (nohup "$BUILD/reefy-wallpaper" "http://127.0.0.1:$PORT/" >"$BUILD/wallpaper.log" 2>&1 &)
    echo "Reefy is your wallpaper. Play with it at http://127.0.0.1:$PORT/  (add ?demo for the control panel)"
    ;;
  stop)
    pkill -f "$BUILD/reefy-wallpaper" 2>/dev/null || true
    pkill -f "$BUILD/reefy-helper" 2>/dev/null || true
    echo "Reefy stopped."
    ;;
  status)
    helper_up && echo "helper: running on port $PORT" || echo "helper: not running"
    pgrep -f "$BUILD/reefy-wallpaper" >/dev/null && echo "wallpaper: showing" || echo "wallpaper: not showing"
    [[ -f "$AGENT" ]] && echo "start at login: on" || echo "start at login: off"
    ;;
  login-on)
    mkdir -p "${AGENT:h}"
    cat > "$AGENT" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.reefy.wallpaper</string>
  <key>ProgramArguments</key><array><string>/bin/zsh</string><string>-lc</string><string>"$DIR/reefy.sh" start</string></array>
  <key>RunAtLoad</key><true/>
</dict></plist>
PLIST
    echo "Reefy will start at login. It reads ANTHROPIC_API_KEY from your login shell (~/.zprofile), if you keep it there."
    ;;
  login-off)
    rm -f "$AGENT"
    echo "Reefy will no longer start at login."
    ;;
  *) echo "usage: $0 start | stop | status | login-on | login-off"; exit 2 ;;
esac
