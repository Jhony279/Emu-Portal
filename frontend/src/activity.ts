import { useCallback, useEffect, useRef, type RefObject } from "react";
import { api } from "./api";

const REPORT_EVERY = 15_000;
const LOOK_EVERY = 100; // at controllers, which do not send events
const DRIFT = 0.2; // of a stick that nobody touches

/**
 * Tells the server that this player is still there, while they press or move anything. Input over
 * WebRTC does not pass through the portal, so only the page can know. Returns what to call with
 * the window of the stream once it has loaded.
 */
export function useActivity(on: boolean, warned: boolean, frame: RefObject<HTMLIFrameElement | null>) {
  const state = useRef({ pending: true, on, warned });
  state.current.on = on;
  state.current.warned = warned;

  const report = useCallback(() => {
    const s = state.current;
    if (!s.on || !s.pending) return;
    s.pending = false;
    void api("/sessions/active", "POST").catch(() => {
      s.pending = true;
    });
  }, []);

  const input = useCallback(() => {
    const s = state.current;
    if (s.pending) return;
    s.pending = true;
    if (s.warned) report();
  }, [report]);

  const watch = useCallback(
    (win: Window | null) => {
      if (!win) return () => {};
      let place = "";
      // Browsers also report the mouse when only the page under it has changed.
      const move = (e: Event) => {
        const { screenX, screenY } = e as PointerEvent;
        const now = `${screenX},${screenY}`;
        if (place && now !== place) input();
        place = now;
      };
      const types = ["pointerdown", "keydown", "wheel", "touchstart", "touchmove"];
      const how = { capture: true, passive: true };
      for (const type of types) win.addEventListener(type, input, how);
      win.addEventListener("pointermove", move, how);
      return () => {
        for (const type of types) win.removeEventListener(type, input, how);
        win.removeEventListener("pointermove", move, how);
      };
    },
    [input],
  );

  useEffect(() => {
    if (!on) return;
    state.current.pending = true; // opening the page counts
    report();
    const unwatch = watch(window);
    const reports = window.setInterval(report, REPORT_EVERY);
    let before = new Map<number, number[]>();
    const looks = window.setInterval(() => {
      let pads: (Gamepad | null)[] = [];
      try {
        // The frame's, which has the focus and to which pad.ts adds the buttons on the screen.
        pads = [...(frame.current?.contentWindow ?? window).navigator.getGamepads()];
      } catch {
        return; // it is just loading
      }
      const now = new Map<number, number[]>();
      for (const pad of pads) {
        if (!pad) continue;
        const old = before.get(pad.index);
        const values = [...pad.buttons.map((b) => (b.pressed ? 1 : b.value)), ...pad.axes];
        const moved = old?.length === values.length && values.some((v, i) => Math.abs(v - old[i]) > DRIFT);
        if (moved) input();
        // A slow movement adds up, so it is compared with where the last one ended.
        now.set(pad.index, moved || old?.length !== values.length ? values : old);
      }
      before = now;
    }, LOOK_EVERY);
    return () => {
      unwatch();
      window.clearInterval(reports);
      window.clearInterval(looks);
    };
  }, [on, watch, report, input, frame]);

  // Input from just before the warning.
  useEffect(() => {
    if (warned) report();
  }, [warned, report]);

  return watch;
}
