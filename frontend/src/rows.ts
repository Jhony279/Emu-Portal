import { isMultiplayer, type Game } from "./api";
import type { IconName } from "./components/Icon";

export type Players = "all" | "multi" | "single";

export interface Row<G extends Game = Game> {
  id: string;
  title: string;
  icon: IconName;
  note?: string;
  games: G[];
  /** The filter that shows the whole category. */
  all?: { players?: Players; genre?: string };
}

const LENGTH = 15;
const GENRE_ROWS = 8;
const GENRE_MINIMUM = 4;

export const capital = (text: string) => text[0].toUpperCase() + text.slice(1);
const byName = (a: Game, b: Game) => a.name.localeCompare(b.name);
const top = <G extends Game>(games: G[], score: (g: G) => number) =>
  [...games].sort((a, b) => score(b) - score(a) || byName(a, b)).slice(0, LENGTH);
const time = (text: string | null) => (text ? Date.parse(text) : 0);

/** Games this player has not tried, by the genres they play, then rating and popularity here. */
function recommended<G extends Game>(games: G[]): Row<G> | null {
  const played = games.filter((g) => g.my_plays > 0);
  const best = Math.max(...games.map((g) => g.rating ?? 0));
  if (played.length === 0 && best === 0) return null;

  const taste = new Map<string, number>();
  for (const g of played) {
    // Splits a game between its genres, and keeps one favourite from deciding everything.
    for (const genre of g.genres) taste.set(genre, (taste.get(genre) ?? 0) + Math.sqrt(g.my_plays) / g.genres.length);
  }
  const strongest = Math.max(0, ...taste.values());
  const fit = (g: Game) =>
    strongest && g.genres.length ? g.genres.reduce((sum, x) => sum + (taste.get(x) ?? 0), 0) / g.genres.length / strongest : 0;
  const rating = (g: Game) => (best ? (g.rating ?? best / 2) / best : 0);
  const popular = Math.max(1, ...games.map((g) => g.players_here));
  return {
    id: "recommended",
    title: "Recommended", icon: "star",
    note: strongest ? "Based on what you play" : "Highest rated",
    games: top(
      games.filter((g) => g.my_plays === 0),
      (g) => 2 * fit(g) + rating(g) + (0.5 * g.players_here) / popular,
    ),
  };
}

export function rowsFor<G extends Game>(all: G[]): Row<G>[] {
  const games = all.filter((g) => g.status === "ready");
  const genres = new Map<string, number>();
  // Each game is in the row of its main genre only. The filter behind See all knows the others too.
  for (const { genres: [main] } of games) if (main) genres.set(main, (genres.get(main) ?? 0) + 1);

  const rows: (Row<G> | null)[] = [
    { id: "recent", title: "Recently played", icon: "clock", games: top(games.filter((g) => g.my_last_played), (g) => time(g.my_last_played)) },
    recommended(games),
    {
      id: "popular",
      title: "Most popular", icon: "popular",
      note: "With everyone here",
      games: top(games.filter((g) => g.plays_here > 0), (g) => g.players_here * 1e6 + g.plays_here),
    },
    {
      id: "together",
      title: "Play together", icon: "people",
      games: top(games.filter(isMultiplayer), (g) => g.players ?? 0),
      all: { players: "multi" },
    },
    { id: "added", title: "Recently added", icon: "added", games: top(games.filter((g) => g.added), (g) => time(g.added)) },
    ...[...genres]
      .filter(([, count]) => count >= GENRE_MINIMUM)
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, GENRE_ROWS)
      .map(([genre]) => ({
        id: `genre-${genre}`,
        title: capital(genre), icon: "genre" as const,
        games: top(games.filter((g) => g.genres[0] === genre), (g) => g.rating ?? 0),
        all: { genre },
      })),
  ];
  return rows.filter((row): row is Row<G> => row !== null && row.games.length > 0);
}
