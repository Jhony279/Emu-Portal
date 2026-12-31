#!/bin/sh
# Managed by Emu-Portal: rewritten on every launch, so edits here are lost.
#
# Runs Azahar on the chosen game, and next to it a room in which 3DS consoles find each
# other. When friends join, the portal has everyone's Azahar enter the host's room.
#
# Azahar has no signal that ends it cleanly. The helper loaded into it (azahar-link/link.cpp)
# watches for $CTL/stop and closes it; $CTL/stopped confirms that its save data is on disk.
CTL="${EMU_PORTAL_CTL:-/config/.emu-portal}"
AZAHAR="${AZAHAR_BIN:-/opt/azahar/usr/bin/azahar}"
LINK="${AZAHAR_LINK:-/emu-portal-cores/azahar-link.so}"

if [ -r "$LINK" ]; then PRELOAD="$LINK${LD_PRELOAD:+:$LD_PRELOAD}"; else PRELOAD="$LD_PRELOAD"; fi

stopping=0
trap 'stopping=1' TERM INT HUP
: > "$CTL/running"

(
  trap '' HUP
  while [ ! -e "$CTL/stop" ]; do
    "$AZAHAR" --room --room-name Emu-Portal --preferred-app any --port 24872 --log-file /tmp/room.log >/dev/null 2>&1
    sleep 2
  done
) &
room=$!

quick=0
while [ "$stopping" = 0 ] && [ ! -e "$CTL/stop" ]; do
  began=$(date +%s)
  rm -f "$CTL/lan-status"
  (
    trap '' TERM HUP INT
    # The helper needs the Qt that comes with Azahar.
    export LD_LIBRARY_PATH="${AZAHAR%/bin/*}/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    export LD_PRELOAD="$PRELOAD" EMU_PORTAL_CTL="$CTL"
    exec "$AZAHAR" -f "$TARGET_ROM"
  ) &
  pid=$!

  ticks=0
  while kill -0 "$pid" 2>/dev/null; do
    [ -e "$CTL/stop" ] && stopping=1
    if [ "$stopping" = 1 ]; then
      : > "$CTL/stop" # the helper only knows this file, not the signals above
      [ "$ticks" -ge 50 ] && kill -KILL "$pid" 2>/dev/null
      ticks=$((ticks + 1))
    fi
    sleep 0.2
  done
  wait "$pid" 2>/dev/null

  [ "$stopping" = 1 ] && break
  if [ $(($(date +%s) - began)) -lt 5 ]; then quick=$((quick + 1)); else quick=0; fi
  if [ "$quick" = 2 ] && [ "$PRELOAD" != "$LD_PRELOAD" ]; then
    echo "[emu-portal] trying without the helper; players connect from the Azahar menu" >&2
    PRELOAD="$LD_PRELOAD"
  fi
  if [ "$quick" -ge 5 ]; then
    echo "[emu-portal] Azahar keeps exiting right after it starts; giving up" >&2
    break
  fi
  sleep 1
done

: > "$CTL/stopped"
kill "$room" 2>/dev/null
