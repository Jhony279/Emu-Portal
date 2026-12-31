#!/bin/sh
# Managed by Emu-Portal: rewritten on every launch, so edits here are lost.
#
# Runs RetroArch on the chosen game. TOGETHER says how friends join (see consoles.py):
#   netplay  whoever starts a game hosts it, and NETPLAY_HOST names the host for a player who
#            joins. The host's save counts: a player who joins neither loads nor writes one,
#            so theirs stays as it was.
#   link     the same, but everyone keeps playing their own game with their own save.
#   shared   friends watch this stream and hold its other controllers. Nothing to connect.
#
# Stopping goes through files, as in autostart.sh: the portal creates $CTL/stop, RetroArch
# writes its save and exits, and $CTL/stopped confirms it.
CTL="${EMU_PORTAL_CTL:-/config/.emu-portal}"
RETROARCH="${RETROARCH_BIN:-/usr/bin/retroarch}"
PORT=55435
export EMU_PORTAL_CTL="$CTL"  # where the core reads which controllers are plugged in

set -- -f -c /emu-portal/retroarch.cfg -L "/emu-portal-cores/$CORE"
if [ "$TOGETHER" != shared ]; then
  set -- "$@" --port "$PORT" --nick "${NETPLAY_NICK:-player}"
  if [ -z "$NETPLAY_HOST" ]; then
    set -- "$@" --host
  elif [ "$TOGETHER" = link ]; then
    set -- "$@" --connect "$NETPLAY_HOST"
  else
    set -- "$@" --connect "$NETPLAY_HOST" --sram-mode=noload-nosave
  fi
fi

# RetroArch tries to connect only once, and the host may still be starting.
host_ready() {
  bash -c 'exec 3<>"/dev/tcp/$0/$1"' "$NETPLAY_HOST" "$PORT" 2>/dev/null
}

stopping=0
trap 'stopping=1' TERM INT HUP
: > "$CTL/running"

quick=0
while [ "$stopping" = 0 ] && [ ! -e "$CTL/stop" ]; do
  if [ -n "$NETPLAY_HOST" ] && ! host_ready; then
    sleep 0.5
    continue
  fi
  began=$(date +%s)
  (trap '' TERM HUP; exec "$RETROARCH" "$@" "$TARGET_ROM") &
  pid=$!

  ticks=0
  while kill -0 "$pid" 2>/dev/null; do
    [ -e "$CTL/stop" ] && stopping=1
    if [ "$stopping" = 1 ]; then
      [ $((ticks % 5)) = 0 ] && kill -INT "$pid" 2>/dev/null
      [ "$ticks" -ge 50 ] && kill -KILL "$pid" 2>/dev/null
      ticks=$((ticks + 1))
    fi
    sleep 0.2
  done
  wait "$pid" 2>/dev/null

  [ "$stopping" = 1 ] && break
  if [ $(($(date +%s) - began)) -lt 5 ]; then quick=$((quick + 1)); else quick=0; fi
  if [ "$quick" -ge 5 ]; then
    echo "[emu-portal] RetroArch keeps exiting right after it starts; giving up" >&2
    break
  fi
  sleep 1
done

: > "$CTL/stopped"
