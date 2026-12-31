import { useSyncExternalStore } from "react";

// iPhones have no full screen for web pages; there everything here does nothing.
export const canFullscreen = document.fullscreenEnabled === true;

/** Browsers only allow this straight after a click or tap. Resolves to whether this call entered it. */
export async function enterFullscreen(): Promise<boolean> {
  if (!canFullscreen || document.fullscreenElement) return false;
  try {
    await document.documentElement.requestFullscreen({ navigationUI: "hide" });
    return true;
  } catch {
    return false; // Refused: the game still plays in the window.
  }
}

export async function leaveFullscreen(): Promise<void> {
  if (document.fullscreenElement) await document.exitFullscreen().catch(() => undefined);
}

const subscribe = (changed: () => void) => {
  document.addEventListener("fullscreenchange", changed);
  return () => document.removeEventListener("fullscreenchange", changed);
};

export const useFullscreen = () => useSyncExternalStore(subscribe, () => document.fullscreenElement !== null);
