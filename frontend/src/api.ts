import { useEffect, useState } from "react";

export type AuthSource = "local" | "romm";
export type Platform = "nds" | "3ds" | "wii" | "psx" | "snes" | "n64" | "gba" | "gb" | Extra;
/** Consoles that an admin can add from RomM. They are only played in the browser. */
export type Extra =
  | "gbc" | "nes" | "virtualboy" | "genesis" | "sms" | "gamegear" | "tg16" | "ngp" | "ngpc" | "wonderswan" | "wonderswan-color"
  | "atari2600" | "atari5200" | "atari7800" | "lynx" | "jaguar";
/** How a Wii Remote is held, see wii.py. */
export type Remote = "wiimote" | "nunchuk" | "sideways" | "classic";
export interface Console {
  name: string;
  short: string;
  extension: string;
  save: string;
  /**
   * How friends play together on the server. lan: a console each, connected while they run.
   * netplay: every console follows the host's. link: a console and a save each, connected as
   * they start. shared: all on the host's console. null: only offline play.
   */
  together: "lan" | "netplay" | "link" | "shared" | null;
}
const extra = (name: string, short: string, extension: string, save = ".srm"): Console => ({ name, short, extension, save, together: null });
/** In step with consoles.py. */
export const CONSOLES: Record<Platform, Console> = {
  nds: { name: "Nintendo DS", short: "DS", extension: ".nds", save: ".sav", together: "lan" },
  "3ds": { name: "Nintendo 3DS", short: "3DS", extension: ".cci", save: ".zip", together: "lan" },
  wii: { name: "Nintendo Wii", short: "Wii", extension: ".wbfs", save: ".zip", together: "shared" },
  psx: { name: "PlayStation", short: "PS1", extension: ".cue", save: ".srm", together: "shared" },
  snes: { name: "Super Nintendo", short: "SNES", extension: ".sfc", save: ".srm", together: "netplay" },
  n64: { name: "Nintendo 64", short: "N64", extension: ".z64", save: ".srm", together: "shared" },
  gba: { name: "Game Boy Advance", short: "GBA", extension: ".gba", save: ".srm", together: "link" },
  gb: { name: "Game Boy", short: "GB", extension: ".gb", save: ".srm", together: null },
  gbc: extra("Game Boy Color", "GBC", ".gbc"),
  nes: extra("Nintendo (NES)", "NES", ".nes"),
  virtualboy: extra("Virtual Boy", "VB", ".vb"),
  genesis: extra("Genesis / Mega Drive", "GEN", ".md"),
  sms: extra("Master System", "SMS", ".sms"),
  gamegear: extra("Game Gear", "GG", ".gg"),
  tg16: extra("TurboGrafx-16", "TG16", ".pce"),
  ngp: extra("Neo Geo Pocket", "NGP", ".ngp", ".flash"),
  ngpc: extra("Neo Geo Pocket Color", "NGPC", ".ngc", ".flash"),
  wonderswan: extra("WonderSwan", "WS", ".ws"),
  "wonderswan-color": extra("WonderSwan Color", "WSC", ".wsc"),
  atari2600: extra("Atari 2600", "2600", ".a26"),
  atari5200: extra("Atari 5200", "5200", ".a52"),
  atari7800: extra("Atari 7800", "7800", ".a78"),
  lynx: extra("Atari Lynx", "LYNX", ".lnx"),
  jaguar: extra("Atari Jaguar", "JAG", ".j64"),
};
export interface Me {
  username: string;
  /** Permanent name of the user's stream, container and folder. */
  slug: string;
  is_admin: boolean;
  auth_source: AuthSource;
}
export interface Game {
  /** RomM's, or negative if RomM has not found the file yet. */
  id: number;
  name: string;
  file: string;
  platform: Platform;
  size: number;
  status: "ready" | "archived" | "missing";
  regions: string;
  /** Shared by the ROMs of one game. The lowest rank is the one to offer first. */
  group: number;
  rank: number;
  /** Shared by those in the group that hold the same ROM. Null until it is known. */
  content: string | null;
  /** What the file name says in brackets, for example "USA, Rev 1". */
  version: string;
  has_cover: boolean;
  /** Changes when its picture does. */
  cover: string | null;
  /** Most players, on the DS over local wireless. Null if the game is unknown. */
  players: number | null;
  /** Can run on the server, and in the browser. */
  server: boolean;
  browser: boolean;
  /** The main one first. */
  genres: string[];
  /** Most players with a cartridge each, and from one cartridge. */
  multi_card: number | null;
  download_play: number | null;
  /** RomM's average rating; only useful for comparing games. */
  rating: number | null;
  added: string | null;
  my_last_played: string | null;
  my_plays: number;
  /** How many saves this player has for it. */
  my_saves: number;
  /** How many people here have played it, and how often in all. */
  players_here: number;
  plays_here: number;
  /** Supported Nintendo Wi-Fi Connection. */
  online: boolean;
  /** On the PlayStation. */
  discs: number;
  /** On the Wii, the ways to hold the remote. The usual one comes first. */
  controls: Remote[];
  /** Cartridge code, for example AMCE. The last letter is the region. */
  code: string;
  revision: number | null;
  /** Null until the portal has read the whole file. */
  crc32: string | null;
}
/** Certainly without any multiplayer. Unknown games do not count. */
const isSolo = (game: Game) => game.players === 1 && !game.online;
/**
 * Whether to offer the server. Playing alone does not need it if a browser can run the game. Many
 * 3DS games are too much for one.
 */
export const onServer = (game: Game) => game.server && (!isSolo(game) || game.platform === "3ds" || !game.browser);
export const isMultiplayer = (game: Game | undefined) => (game?.players ?? 0) > 1;

/** Tells ROM versions apart: the cartridge revision and a checksum of the file. */
export const versionOf = (game: Game | undefined) =>
  [game?.code && game.revision !== null && `Rev ${game.revision}`, game?.crc32].filter(Boolean).join(" · ");

/** The same game from a different ROM: another revision, region, or a hack. */
export const isOtherVersion = (a: Game | undefined, b: Game | undefined) =>
  Boolean(a?.code && b?.code && a.id !== b.id && a.code.slice(0, 3) === b.code.slice(0, 3) && (a.crc32 === null || a.crc32 !== b.crc32));

export interface Session {
  slug: string;
  username: string;
  game_id: number | null;
  game_name: string;
  started_at: string;
  status: "starting" | "running" | "stopping";
  detail: string;
  platform: Platform;
  /** On the DS and 3DS, who opens the LAN game: the longest in the party. Elsewhere, whose game the others joined. */
  is_host: boolean;
  /** Joined someone else's game as it started. Not on the DS and 3DS. */
  guest: boolean;
  /** That game has ended, and this copy of it goes on alone. */
  host_left: boolean;
  /** The same for every version of a game. */
  title: string;
  party: string;
  /** DS and 3DS: whether the consoles of the party are connected. manual: the player has to do it in the emulator's menu. */
  link: "connecting" | "connected" | "manual" | null;
  /** The controller this player holds on a shared console. */
  slot: number;
  /** Only watches the game of `host`, without a controller. */
  spectator: boolean;
  /** The player this one joined as it started, or watches. */
  host: string | null;
  /** The player whose controller this spectator asks for. */
  wants: string | null;
  /** How many can play on this console, if friends share it. Null for everyone but its host. */
  seats: number | null;
  /** Their stream is open. */
  connected: boolean;
  /** How the console that this player sees sends its stream. webrtc: past the portal, see peer.ts. */
  transport: "webrtc" | "websockets";
  /** This player chose the relay server. Always false for others. */
  relay: boolean;
  /** PlayStation: the disc that is in, from 1, and how many the game has. */
  disc: number;
  discs: number;
  /** Wii: how the remotes are held. */
  remote: Remote | null;
  /** Which of the player's own saves it uses. Null for other players, and on a friend's console. */
  save: string | null;
  /** Seconds until the game closes because this player is inactive. Null until shortly before, and for others. */
  closes_in: number | null;
}
/** How to show a player. */
export interface Person {
  username: string;
  color: number | null;
  picture: string | null;
}
export interface Live {
  sessions: Session[];
  /** Everyone who is here, plays or wrote in the global chat, by slug. */
  people: Record<string, Person>;
  online: string[];
  error: string | null;
  blocked: string | null;
  max_sessions: number;
  /** There is a TURN server, so players can choose between direct and relayed. */
  relay: boolean;
  /** Changes when the game list should be loaded again. */
  library: number;
}

export const personOf = (live: Live | null, slug: string, name: string) => ({ slug, name, color: null, picture: null, ...live?.people[slug] });

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly headers?: Headers,
  ) {
    super(message);
  }
}

let onSignedOut = () => {};
export function setSignedOutHandler(handler: () => void) {
  onSignedOut = handler;
}

/** `raw` returns the Response itself. `keepalive` lets a small request outlive the page. */
export async function api<T = void>(path: string, method = "GET", body?: unknown, raw = false, keepalive = false): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers:
        body === undefined ? undefined : { "Content-Type": body instanceof Blob ? "application/octet-stream" : "application/json" },
      body: body === undefined ? undefined : body instanceof Blob ? body : JSON.stringify(body),
      keepalive,
    });
  } catch {
    throw new ApiError("Cannot reach Emu-Portal. Check your connection.", 0);
  }
  if (response.ok) {
    if (raw) return response as T;
    return (response.status === 204 ? undefined : await response.json()) as T;
  }
  if (response.status === 401 && !path.startsWith("/auth/")) onSignedOut();
  const detail = await response
    .json()
    .then((b) => b.detail)
    .catch(() => null);
  const message =
    typeof detail === "string"
      ? detail
      : Array.isArray(detail) && detail[0]?.msg
        ? `${detail[0].loc?.at(-1) ?? "Input"}: ${detail[0].msg}`
        : `Request failed (${response.status})`;
  throw new ApiError(message, response.status, response.headers);
}

export const messageOf = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");

/** Session state pushed by the server. EventSource reconnects by itself. */
export function useLive(enabled: boolean): { live: Live | null; connected: boolean } {
  const [live, setLive] = useState<Live | null>(null);
  const [connected, setConnected] = useState(true);
  useEffect(() => {
    if (!enabled) {
      setLive(null);
      return;
    }
    let source: EventSource;
    let retry: number | undefined;
    const open = () => {
      source = new EventSource("/api/events");
      source.onopen = () => setConnected(true);
      source.onmessage = (e) => setLive(JSON.parse(e.data));
      source.addEventListener("signed-out", () => {
        source.close();
        onSignedOut();
      });
      source.onerror = () => {
        setConnected(false);
        // Browsers give up after an HTTP error, for example while the portal restarts.
        if (source.readyState === EventSource.CLOSED) {
          window.clearTimeout(retry);
          retry = window.setTimeout(() => {
            api("/sessions").catch(() => {});
            open();
          }, 5000);
        }
      };
    };
    open();
    return () => {
      window.clearTimeout(retry);
      source.close();
    };
  }, [enabled]);
  return { live, connected };
}

export function useNow(interval = 15000): number {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), interval);
    return () => window.clearInterval(id);
  }, [interval]);
  return now;
}

export function duration(from: string, now: number): string {
  const minutes = Math.max(0, Math.floor((now - Date.parse(from)) / 60000));
  if (minutes < 1) return "just started";
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export function bytes(n: number): string {
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i++;
  }
  return `${n >= 10 || i === 0 ? Math.round(n) : n.toFixed(1)} ${units[i]}`;
}

/** One of a player's saves for a game. */
export interface SaveSlot {
  id: string;
  name: string;
  /** The one used last. */
  active: boolean;
  created: string;
  /** Null while nothing is saved in it. */
  modified: string | null;
  size: number;
  /** Changes with every new picture. */
  picture: string | null;
}
/** Asks for an empty save next to the others. */
export const NEW_SAVE = "new";
export const saveUrl = (gameId: number, save: string, what: string) => `/api/games/${gameId}/saves/${save}/${what}`;

/** With `name`, next to the other saves of the game instead of over the one used last. */
export async function uploadSave(gameId: number, file: File, name: string | null): Promise<{ backup: string | null }> {
  if (file.size > 17 * 1024 * 1024) throw new ApiError("That file is too large to be a save.", 413);
  return api(`/games/${gameId}/save${name === null ? "" : `?${new URLSearchParams({ add: name })}`}`, "PUT", file);
}

export interface SavedGame {
  id: string;
  platform: Platform;
  game_id: number | null;
  name: string;
  /** Null if only backups are left. */
  size: number | null;
  /** Seconds since 1970. */
  modified: number;
  backups: number;
}

export async function downloadSaves(ids: string[], backups: boolean): Promise<void> {
  const response = await fetch("/api/saves/download", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ games: ids, backups }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(body?.detail ?? "The download failed", response.status);
  }
  const header = response.headers.get("content-disposition") ?? "";
  const encoded = /filename\*=utf-8''([^;]+)/i.exec(header)?.[1];
  const name = encoded ? decodeURIComponent(encoded) : (/filename="([^"]+)"/.exec(header)?.[1] ?? "saves.zip");
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 10000);
}

const covers = new Map<number, string>();

/** Has to know the library before anything shows covers from it. */
export function rememberCovers(games: Game[]) {
  covers.clear();
  for (const g of games) if (g.cover) covers.set(g.id, g.cover);
}

/** With the version of the picture, so browsers do not show one that RomM has replaced. */
export function coverUrl(id: number): string {
  const version = covers.get(id);
  return `/api/games/${id}/cover${version ? `?v=${version}` : ""}`;
}
