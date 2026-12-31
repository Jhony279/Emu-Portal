#!/bin/sh
# Managed by Emu-Portal: rewritten on every launch, so edits here are lost.
#
# Runs melonDS on the chosen game and restarts it if the player closes it.
# melonDS only exits cleanly on SIGINT and the container is stopped with SIGTERM,
# so stopping goes through this script: the portal creates $CTL/stop, melonDS gets
# SIGINT, and $CTL/stopped is created once its save data is on disk.
CTL=/config/.emu-portal
MELONDS="${MELONDS_BIN:-/usr/bin/melonDS}"
[ -n "$EMU_PORTAL_CTL" ] && CTL="$EMU_PORTAL_CTL"
ROM="${TARGET_ROM:-$(cat "$CTL/rom" 2>/dev/null)}"

# melonDS 1.1 drops a wireless packet that waits over 16 ms. Mario Kart DS sends its
# request to join once, and the host's radio is often off for the next 200 ms, so
# joining failed about half the time. This runs a copy of melonDS that waits 300 ms.
# The limit is changed only if the exact code around it is found once; any other
# build of melonDS runs as it is.
find_once() { # file, pattern: byte offset of the only match, or nothing
  found=$(LC_ALL=C grep -obUaP "$2" "$1" 2>/dev/null | cut -d: -f1)
  case "$found" in '' | *[!0-9]*) ;; *) echo "$found" ;; esac
}
patch_lan() {
  after='\x4c\x8b\x30\x49\x8b\x4e\x10\x8b\x11\x39\xd5\x72\x09\x41\x39\xd5'
  at=$(find_once "$MELONDS" '\x44\x8d\x6d\xf0\x0f\x1f\x84\x00\x00\x00\x00\x00'"$after")
  [ -n "$at" ] || return 1
  copy="${EMU_PORTAL_TMP:-/tmp}/emu-portal/melonDS"
  mkdir -p "${copy%/*}" && cp "$MELONDS" "$copy" && chmod 755 "$copy" || return 1
  # lea r13d,[rbp-300] and a no-op of the same total length
  printf '\104\215\255\324\376\377\377\017\037\104\000\000' |
    dd of="$copy" bs=1 seek="$at" conv=notrunc 2>/dev/null || return 1
  [ "$(find_once "$copy" '\x44\x8d\xad\xd4\xfe\xff\xff\x0f\x1f\x44\x00\x00'"$after")" = "$at" ] || return 1
  MELONDS="$copy"
}
if [ "${MELONDS_LAN_FIX:-true}" = true ]; then
  if patch_lan; then
    echo "[emu-portal] LAN joining fix applied"
  else
    echo "[emu-portal] LAN joining fix does not fit this melonDS; running it unchanged" >&2
  fi
fi

# Lets the portal connect players over LAN (see melonds-link/link.cpp). For melonDS only.
LINK="${MELONDS_LINK:-/emu-portal-cores/melonds-link.so}"
if [ "${MELONDS_AUTO_LAN:-true}" = true ] && [ -r "$LINK" ]; then PRELOAD="$LINK${LD_PRELOAD:+:$LD_PRELOAD}"; else PRELOAD="$LD_PRELOAD"; fi

stopping=0
trap 'stopping=1' TERM INT HUP
: > "$CTL/running"

quick=0
while [ "$stopping" = 0 ] && [ ! -e "$CTL/stop" ]; do
  began=$(date +%s)
  rm -f "$CTL/lan-status"
  # Ignored signals stay ignored across exec: only our SIGINT ends melonDS.
  if [ -n "$ROM" ]; then
    (trap '' TERM HUP; export LD_PRELOAD="$PRELOAD" EMU_PORTAL_CTL="$CTL"; exec "$MELONDS" "$ROM") &
  else
    (trap '' TERM HUP; export LD_PRELOAD="$PRELOAD" EMU_PORTAL_CTL="$CTL"; exec "$MELONDS") &
  fi
  pid=$!

  ticks=0
  while kill -0 "$pid" 2>/dev/null; do
    [ -e "$CTL/stop" ] && stopping=1
    if [ "$stopping" = 1 ]; then
      # Repeated, because melonDS ignores SIGINT until its window exists.
      [ $((ticks % 5)) = 0 ] && kill -INT "$pid" 2>/dev/null
      [ "$ticks" -ge 50 ] && kill -KILL "$pid" 2>/dev/null
      ticks=$((ticks + 1))
    fi
    sleep 0.2
  done
  wait "$pid" 2>/dev/null

  [ "$stopping" = 1 ] && break
  if [ $(($(date +%s) - began)) -lt 5 ]; then quick=$((quick + 1)); else quick=0; fi
  if [ "$quick" = 2 ] && [ "$PRELOAD" != "$LD_PRELOAD" ]; then
    echo "[emu-portal] trying without the LAN helper; players connect from the melonDS menu" >&2
    PRELOAD="$LD_PRELOAD"
  fi
  if [ "$quick" -ge 5 ]; then
    echo "[emu-portal] melonDS keeps exiting right after it starts; giving up" >&2
    break
  fi
  sleep 1
done

: > "$CTL/stopped"
