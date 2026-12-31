import type { Game } from "./api";

/** A game as the library shows it: the ROM to offer first, and all that can be chosen. */
export interface Title extends Game {
  versions: Game[];
  /** Every ROM of the game, also the copies that are not offered. */
  ids: number[];
  /** The game whose cover to show. */
  art: number;
}

const stem = (g: Game) => g.file.replace(/\.[^.]+$/, "");
const latest = (a: string | null, b: string | null) => ((a ?? "") > (b ?? "") ? a : b);

/** Leaves out files that cannot be played if another can, and copies of the same ROM. */
function offered(all: Game[]): Game[] {
  const ready = all.filter((g) => g.status === "ready");
  if (ready.length === 0) return all.slice(0, 1);
  // Someone's own save goes with the file they played, so that one wins over its copies.
  const order = [...ready].sort((a, b) => (b.my_last_played ?? "").localeCompare(a.my_last_played ?? "") || a.rank - b.rank);
  const kept: Game[] = [];
  for (const g of order) {
    const copy = kept.some((k) => g.content !== null && k.content === g.content && (!g.my_last_played || stem(k) === stem(g)));
    if (!copy) kept.push(g);
  }
  return kept.sort((a, b) => a.rank - b.rank);
}

/** One entry per game, in the order of the list. */
export function titlesOf(games: Game[]): Title[] {
  const groups = new Map<number, Game[]>();
  for (const g of games) {
    const group = groups.get(g.group);
    if (group) group.push(g);
    else groups.set(g.group, [g]);
  }
  return [...groups.values()].map((all) => {
    all.sort((a, b) => a.rank - b.rank);
    const versions = offered(all);
    const main = versions.reduce((best, g) => ((g.my_last_played ?? "") > (best.my_last_played ?? "") ? g : best));
    return {
      ...main,
      versions,
      ids: all.map((g) => g.id),
      art: main.has_cover ? main.id : (all.find((g) => g.has_cover)?.id ?? main.id),
      has_cover: all.some((g) => g.has_cover),
      added: versions.reduce<string | null>((date, g) => latest(date, g.added), null),
      my_plays: all.reduce((sum, g) => sum + g.my_plays, 0),
      players_here: Math.max(...all.map((g) => g.players_here)),
      plays_here: all.reduce((sum, g) => sum + g.plays_here, 0),
    };
  });
}

/** Tells the ROMs of one game apart, by id. */
export function labels(versions: Game[]): Map<number, string> {
  const texts = versions.map((g) => g.version);
  return new Map(versions.map((g, i) => [g.id, texts[i] && texts.indexOf(texts[i]) === texts.lastIndexOf(texts[i]) ? texts[i] : g.file]));
}

/** Whether the chosen version decides which save is used. The 3DS and Wii go by title instead of file. */
export function savesNote(versions: Game[]): string | null {
  if (["3ds", "wii"].includes(versions[0].platform)) return null;
  const names = new Set(versions.map(stem)).size;
  if (names === versions.length) return "Each version has its own save.";
  return names === 1 ? "They all use the same save." : "Versions with different file names have their own saves.";
}
