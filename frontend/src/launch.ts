import { useEffect, useReducer } from "react";
import type { Remote } from "./api";

export type Layout = "side" | "stacked" | "main";
export interface LaunchOptions {
  layout: Layout;
  online: boolean;
  /** Wii: how to hold the remote, for games where it is not the usual way. By the game's id. */
  remotes: Record<string, Remote>;
}

export const LAYOUTS: { id: Layout; label: string; hint: string }[] = [
  { id: "side", label: "Side by side", hint: "Both screens the same size, next to each other" },
  { id: "stacked", label: "Stacked", hint: "Top screen above the touch screen, best for phones held upright" },
  { id: "main", label: "Big main screen", hint: "Large top screen with a small touch screen beside it" },
];

const KEY = "ds-portal-launch"; // the old name, so that choices are kept
const upright = () => window.matchMedia("(max-width: 640px), (orientation: portrait) and (pointer: coarse)").matches;

/** The choices made on this device. Until one is made, the layout follows the screen. */
export function launchOptions(): LaunchOptions {
  let saved: Partial<LaunchOptions> = {};
  try {
    saved = JSON.parse(localStorage.getItem(KEY) ?? "{}") ?? {};
  } catch {
    // Storage is blocked or damaged: use the defaults.
  }
  saved = { ...saved, ...memory };
  const known = LAYOUTS.some((l) => l.id === saved.layout);
  return { layout: known ? saved.layout! : upright() ? "stacked" : "side", online: saved.online === true, remotes: saved.remotes ?? {} };
}

let memory: Partial<LaunchOptions> = {}; // also holds the choice when storage is blocked
const watchers = new Set<() => void>();

/** Every place that shows these options follows a change in any of them. */
export function useLaunchOptions(): [LaunchOptions, (change: Partial<LaunchOptions>) => void] {
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  useEffect(() => {
    watchers.add(redraw);
    return () => void watchers.delete(redraw);
  }, []);
  const update = (change: Partial<LaunchOptions>) => {
    memory = { ...memory, ...change };
    try {
      const saved = JSON.parse(localStorage.getItem(KEY) ?? "{}") ?? {};
      localStorage.setItem(KEY, JSON.stringify({ ...saved, ...change }));
    } catch {
      // Kept until the page is closed.
    }
    watchers.forEach((watcher) => watcher());
  };
  return [launchOptions(), update];
}
