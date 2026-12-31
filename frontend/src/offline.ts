import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, ApiError, messageOf, type Platform } from "./api";
import type { Layout } from "./launch";
import type { Keys } from "./profile";

/** What public/player/player.js offers. */
export interface Player {
  start: (options: { platform: Platform; rom: string; save: Uint8Array | null; layout: Layout; volume: number | null; keys: Keys | null; onStart: () => void; onError: (message: string) => void }) => void;
  save: () => Uint8Array<ArrayBuffer> | null;
  focus: () => void;
}

export interface Start {
  save: Uint8Array | null;
  /** The server's name for this save. Empty if there is none yet. */
  version: string;
  /** Which of the player's saves it is. Empty if the game cannot tell. */
  slot: string;
}

const VERSION = "x-save-version";

/** Prepares the server: ends the game running there, if allowed, and hands over the save. */
export async function startOffline(gameId: number, stop: boolean, save: string | null): Promise<Start> {
  const response = await api<Response>(`/games/${gameId}/offline`, "POST", { stop, save }, true);
  const data = response.status === 204 ? null : new Uint8Array(await response.arrayBuffer());
  return { save: data, version: response.headers.get(VERSION) ?? "", slot: response.headers.get("x-save-slot") ?? "" };
}

// Set by the click that starts a game, so that reopening the page's address never ends a
// game that runs on the server.
// The chosen save goes the same way: reopening the page goes on with the one used last.
let asked: { stop: boolean; save: string | null } = { stop: false, save: null };
export const askFor = (save: string | null) => {
  asked = { stop: true, save };
};
export const takeAsked = () => {
  const taken = asked;
  asked = { stop: false, save: null };
  return taken;
};

const POLL = 2000;
/** Some SNES games compute in their save memory, so it never stays the same. */
const LONGEST_WAIT = 30000;
/** Browsers only finish larger uploads while the page is open. */
const KEEPALIVE_LIMIT = 60 * 1024;

const same = (a: Uint8Array | null, b: Uint8Array | null) =>
  a === b || (a !== null && b !== null && a.length === b.length && a.every((v, i) => v === b[i]));
const blank = (a: Uint8Array) => (a[0] === 0 || a[0] === 0xff) && a.every((v) => v === a[0]);

export interface SaveSync {
  /** Why the newest save is not on the server, if it is not. */
  problem: string | null;
  /** The save on the server was changed by something else. */
  conflict: boolean;
  /** Sends the newest save. Resolves to whether the server has it. */
  flush: () => Promise<boolean>;
  /** Puts this game's save over the other one, which is backed up. */
  overwrite: () => Promise<boolean>;
  /** The newest save that the server does not have, or null. */
  unsaved: () => Uint8Array<ArrayBuffer> | null;
}

/** Sends the game's save to the server whenever the game has written it. */
export function useSaveSync(gameId: number, start: Start | null, player: () => Player | null, onSaved: () => void): SaveSync {
  const [problem, setProblem] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const saved = useRef(onSaved);
  saved.current = onSaved;
  const slot = start?.slot ?? "";
  const state = useRef({
    synced: null as Uint8Array | null,
    version: "",
    first: true,
    /** Sent without an answer. It may have arrived, so it is sent again before anything newer. */
    pending: null as Uint8Array<ArrayBuffer> | null,
    seen: null as Uint8Array | null,
    /** Read as the player was closed. */
    last: null as Uint8Array<ArrayBuffer> | null,
    retryAt: 0,
    syncedAt: 0,
    conflict: null as string | null,
    failures: 0,
    running: null as Promise<boolean> | null,
  });

  useEffect(() => {
    if (start) Object.assign(state.current, { synced: start.save, version: start.version, syncedAt: Date.now() });
  }, [start]);

  const read = useCallback(() => {
    try {
      const save = state.current.last ?? player()?.save() ?? null;
      return save && save.length > 0 && !blank(save) ? save : null;
    } catch {
      return null; // the emulator has crashed or is gone
    }
  }, [player]);

  const unsaved = useCallback(() => {
    const save = read() ?? state.current.pending;
    return save && !same(save, state.current.synced) ? save : null;
  }, [read]);

  const send = useCallback(
    async (save: Uint8Array<ArrayBuffer>, keepalive = false): Promise<boolean> => {
      const s = state.current;
      s.pending = save;
      try {
        const query = new URLSearchParams({ base: s.version, backup: String(s.first), ...(slot && { slot }) });
        const answer = await api<{ version: string }>(`/games/${gameId}/save?${query}`, "PUT", new Blob([save]), false, keepalive);
        Object.assign(s, { synced: save, version: answer.version, first: false, pending: null, failures: 0, retryAt: 0, syncedAt: Date.now() });
        setProblem(null);
        saved.current();
        return true;
      } catch (e) {
        if (e instanceof ApiError && e.status === 412) {
          s.conflict = e.headers?.get(VERSION) ?? "";
          s.pending = null;
          setConflict(true);
          setProblem(null);
        } else {
          // An answer, so it did not arrive. The next try can send something newer.
          if (e instanceof ApiError && e.status !== 0 && e.status < 500) s.pending = null;
          // A single failure is often a passing one.
          if (++s.failures > 1) setProblem(messageOf(e));
          s.retryAt = Date.now() + Math.min(30000, POLL * 2 ** s.failures);
        }
        return false;
      }
    },
    [gameId, slot],
  );

  /** One upload at a time, each made from the one before it. */
  const flush = useCallback(async (): Promise<boolean> => {
    const s = state.current;
    while (s.running) await s.running;
    if (s.conflict !== null) return false;
    const work = async () => {
      if (s.pending && !(await send(s.pending))) return false;
      const save = unsaved();
      return save === null || (await send(save));
    };
    s.running = work().finally(() => {
      s.running = null;
    });
    return s.running;
  }, [send, unsaved]);

  const overwrite = useCallback(async () => {
    const s = state.current;
    if (s.conflict === null) return flush();
    Object.assign(s, { version: s.conflict, conflict: null, first: true, synced: null });
    setConflict(false);
    return flush();
  }, [flush]);

  // Games write their save in several steps, so it is sent once it stays the same, or after a while.
  useEffect(() => {
    if (!start) return;
    const id = window.setInterval(() => {
      const s = state.current;
      if (s.running || s.conflict !== null) return;
      const save = read();
      const settled = same(save, s.seen) || Date.now() - s.syncedAt > LONGEST_WAIT;
      s.seen = save;
      if (Date.now() < s.retryAt) return;
      if (s.pending || (settled && save && !same(save, s.synced))) void flush();
    }, POLL);
    return () => window.clearInterval(id);
  }, [start, read, flush]);

  useEffect(() => {
    if (!start) return;
    const ask = (e: BeforeUnloadEvent) => {
      if (!unsaved()) return;
      void flush();
      e.preventDefault();
    };
    // Phones do not ask. They often never show the page again once it is hidden.
    const hide = () => {
      const s = state.current;
      const save = document.visibilityState === "hidden" && !s.running && s.conflict === null && !s.pending ? unsaved() : null;
      if (!save) return;
      s.running = send(save, save.length <= KEEPALIVE_LIMIT).finally(() => {
        s.running = null;
      });
    };
    window.addEventListener("beforeunload", ask);
    document.addEventListener("visibilitychange", hide);
    return () => {
      window.removeEventListener("beforeunload", ask);
      document.removeEventListener("visibilitychange", hide);
    };
  }, [start, unsaved, flush, send]);

  // Leaving with the browser's Back button: a last upload while the player still exists.
  useLayoutEffect(
    () => () => {
      state.current.last = read();
      void flush();
    },
    [read, flush],
  );

  return { problem, conflict, flush, overwrite, unsaved };
}
