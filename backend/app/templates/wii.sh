#!/bin/sh
# Managed by Emu-Portal: rewritten on every launch, so edits here are lost.
#
# Runs Dolphin on the chosen game. Friends watch this stream and hold the Wii Remotes 2 to 4. The
# portal writes who is there to $CTL/controllers, and the helper loaded into Dolphin
# (dolphin-link/link.cpp) connects their Wii Remotes while the game runs. When the last number in
# that file changes, the console is reset: Dolphin starts again.
#
# Stopping goes through files, as in autostart.sh: the portal creates $CTL/stop, Dolphin closes the
# game, and $CTL/stopped confirms it.
CTL="${EMU_PORTAL_CTL:-/config/.emu-portal}"
DOLPHIN="${DOLPHIN_BIN:-/opt/dolphin/usr/bin/dolphin-emu}"
LINK="${DOLPHIN_LINK:-/emu-portal-cores/dolphin-link.so}"
HOME_DIR="${DOLPHIN_HOME:-/config/dolphin}"

if [ -r "$LINK" ]; then PRELOAD="$LINK${LD_PRELOAD:+:$LD_PRELOAD}"; else PRELOAD="$LD_PRELOAD"; fi

two=0 three=0 four=0 count=0
controllers() {
  read -r two three four count < "$CTL/controllers" 2>/dev/null
  : "${two:=0}" "${three:=0}" "${four:=0}" "${count:=0}"
}

# Dolphin starts with the Wii Remotes of everyone who is there already.
connect() {
  kind=0
  [ "$2" = 0 ] || kind=1
  sed -i "/^\[Wiimote$1\]/,/^\[/s/^Source = .*/Source = $kind/" "$HOME_DIR/Config/WiimoteNew.ini"
}

stopping=0
trap 'stopping=1' TERM INT HUP
: > "$CTL/running"

quick=0
while [ "$stopping" = 0 ] && [ ! -e "$CTL/stop" ]; do
  began=$(date +%s)
  rm -f "$CTL/controllers-status"
  controllers
  started=$count
  connect 2 "$two"
  connect 3 "$three"
  connect 4 "$four"
  (
    trap '' HUP
    # The helper needs the Qt that comes with Dolphin.
    export LD_LIBRARY_PATH="${DOLPHIN%/bin/*}/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    export LD_PRELOAD="$PRELOAD" EMU_PORTAL_CTL="$CTL"
    # The language is one of the Wii's own settings, which Dolphin keeps in a file of the console.
    read -r language < "$CTL/language" 2>/dev/null
    exec "$DOLPHIN" -u "$HOME_DIR" ${language:+-C "SYSCONF.IPL.LNG=$language"} -b -e "$TARGET_ROM"
  ) &
  pid=$!

  closing=0
  ticks=0
  while kill -0 "$pid" 2>/dev/null; do
    [ -e "$CTL/stop" ] && stopping=1
    controllers
    if [ "$stopping" = 1 ] || [ "$count" != "$started" ]; then
      # Only once: Dolphin takes a second signal as an order to quit without saving.
      [ "$closing" = 0 ] && kill -TERM "$pid" 2>/dev/null
      closing=1
      [ "$ticks" -ge 50 ] && kill -KILL "$pid" 2>/dev/null
      ticks=$((ticks + 1))
    fi
    sleep 0.2
  done
  wait "$pid" 2>/dev/null

  [ "$stopping" = 1 ] && break
  [ "$closing" = 1 ] && continue
  if [ $(($(date +%s) - began)) -lt 5 ]; then quick=$((quick + 1)); else quick=0; fi
  if [ "$quick" = 2 ] && [ "$PRELOAD" != "$LD_PRELOAD" ]; then
    echo "[emu-portal] trying without the helper; friends are only seen after a reset" >&2
    PRELOAD="$LD_PRELOAD"
  fi
  if [ "$quick" -ge 5 ]; then
    echo "[emu-portal] Dolphin keeps exiting right after it starts; giving up" >&2
    break
  fi
  sleep 1
done

: > "$CTL/stopped"
