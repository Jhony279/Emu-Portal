import { useEffect, useId, useMemo, useRef, useState } from "react";
import { CONSOLES, isMultiplayer, onServer, type Game, type Platform } from "../api";
import type { Library, Portal } from "../App";
import { titlesOf, type Title } from "../versions";
import { capital, rowsFor, type Players, type Row } from "../rows";
import type { Preferences } from "../profile";
import { setBackdrop } from "./Backdrop";
import FilterMenu, { type FilterOption } from "./FilterMenu";
import GameRow from "./GameRow";
import Icon from "./Icon";
import PlayDialog from "./PlayDialog";
import { useTip } from "./Tip";
import { Choices, Cover } from "./ui";

const PROBLEM = {
  archived: "In an archive. Extract it first.",
  missing: "File not found in the ROM folder.",
} as const;

const PLAYERS: { id: Players; label: string; match: (g: Game) => boolean }[] = [
  { id: "all", label: "All", match: () => true },
  { id: "multi", label: "Multiplayer", match: isMultiplayer },
  { id: "single", label: "Single-player", match: (g) => g.players === 1 },
];

const TOGETHER = {
  lan: "Everyone plays on a console of their own, connected to the others",
  netplay: "Friends who join play on the host's console",
  link: "Everyone plays on a console of their own, connected to the others",
  shared: "Friends who join play on the host's console",
};

/** So that a shelf with several consoles can be read at a glance. */
const TINTS: Record<Platform, string> = {
  nds: "bg-cyan-400/20 text-cyan-200",
  "3ds": "bg-rose-400/20 text-rose-200",
  wii: "bg-cyan-400/20 text-cyan-200",
  psx: "bg-blue-400/25 text-blue-200",
  snes: "bg-violet-400/25 text-violet-200",
  n64: "bg-amber-400/20 text-amber-200",
  gba: "bg-blue-500/30 text-blue-200",
  gb: "bg-lime-400/20 text-lime-200",
  gbc: "bg-fuchsia-400/20 text-fuchsia-200",
  nes: "bg-red-400/20 text-red-200",
  virtualboy: "bg-red-500/30 text-red-200",
  genesis: "bg-sky-400/20 text-sky-200",
  sms: "bg-red-400/20 text-red-200",
  gamegear: "bg-emerald-400/20 text-emerald-200",
  tg16: "bg-orange-400/20 text-orange-200",
  ngp: "bg-teal-400/20 text-teal-200",
  ngpc: "bg-teal-400/20 text-teal-200",
  wonderswan: "bg-pink-400/20 text-pink-200",
  "wonderswan-color": "bg-pink-400/20 text-pink-200",
  atari2600: "bg-orange-400/20 text-orange-200",
  atari5200: "bg-orange-400/20 text-orange-200",
  atari7800: "bg-orange-400/20 text-orange-200",
  lynx: "bg-yellow-400/20 text-yellow-200",
  jaguar: "bg-red-500/30 text-red-200",
};

const badge = "rounded-md bg-raised px-1.5 py-1";

/** An icon on the cover that opens and closes the game's multiplayer badges. */
function Badges({ game, biosReady }: { game: Game; biosReady: boolean }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const label = useTip("Multiplayer supported");
  const multi = game.multi_card ?? 0;
  const download = game.download_play ?? 0;
  if (multi < 2 && download < 2 && !game.online) return null;
  const list = (
    <ul
      id={id}
      aria-label={`Multiplayer in ${game.name}`}
      className="absolute inset-0 flex flex-wrap content-start gap-1 overflow-y-auto bg-shell/92 p-2 pt-12 text-xs"
    >
      {multi > 1 && game.platform !== "nds" && (
        <li className={badge} title={TOGETHER[CONSOLES[game.platform].together ?? "link"]}>
          {multi === 2 ? "2 players" : `2-${multi} players`}
        </li>
      )}
      {multi > 1 && game.platform === "nds" && (
        <li className={badge} title="Everyone starts this game and joins inside it. No BIOS files needed.">
          Multi-Card, 2-{multi} players
        </li>
      )}
      {download > 1 && (
        <li
          className={biosReady ? badge : `${badge} text-dim`}
          title={
            biosReady
              ? "One player hosts, and the others join from the DS menu. The DS BIOS files it needs are installed."
              : "One player hosts, and the others join from the DS menu. That needs DS BIOS files, which an admin has not installed yet."
          }
        >
          Download Play, 2-{download} players ({biosReady ? "BIOS ready" : "needs BIOS"})
        </li>
      )}
      {game.online && (
        <li className={badge} title="Had internet play over Nintendo Wi-Fi Connection">
          Online
        </li>
      )}
    </ul>
  );
  return (
    <>
      {open && list}
      <button
        type="button"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-label={`Multiplayer details for ${game.name}`}
        {...label.on}
        className={`absolute top-1.5 right-1.5 z-10 grid h-8 w-10 place-content-center rounded-full border border-white/25 bg-black/80 shadow-[0_2px_10px_rgb(0_0_0/0.55)] backdrop-blur-md transition-colors hover:border-white/50 hover:bg-black ${open ? "text-touch" : "text-white"}`}
        onClick={() => {
          label.hide();
          setOpen(!open);
        }}
      >
        <Icon name="people" className="size-5" />
        {label.tip}
      </button>
    </>
  );
}

interface CardProps {
  library: Library;
  busy: string | null;
  currentId?: number | null;
}

interface GridProps extends CardProps {
  portal: Portal;
  onPlay: (game: Game, save?: string | null, relay?: boolean) => void;
  /** Why games cannot start on the server, if they cannot. */
  blocked: string | null;
  /** The game this player has running on the server. */
  running?: string;
  onOffline: (game: Game, save?: string | null) => void;
  prefs: Preferences;
  rows?: boolean;
}

function GameCard({ game, library, busy, currentId, onPlay, className = "" }: CardProps & { game: Title; onPlay: (game: Title) => void; className?: string }) {
  const ready = game.status === "ready";
  const playing = currentId != null && game.ids.includes(currentId);
  const starting = game.ids.some((id) => busy === `play-${id}`);
  const show = () => setBackdrop(game.has_cover ? game.art : null);
  // With a mouse the controls appear on hover. Touch screens always show them, in the corners.
  const reveal = starting ? "" : "pointer-fine:opacity-0 group-hover:opacity-100 group-focus-within:opacity-100";
  return (
    <li className={`group min-w-0 [&_a]:scroll-mt-48 [&_button]:scroll-mt-48 ${className}`} onPointerEnter={(e) => e.pointerType === "mouse" && show()} onFocus={show}>
      <div className="relative aspect-2/3 overflow-hidden rounded-lg shadow-md transition duration-200 pointer-fine:group-hover:scale-105 pointer-fine:group-hover:shadow-cover">
        <Cover id={game.art} name={game.name} has={game.has_cover} className={`size-full ${ready ? "" : "opacity-40 grayscale"}`} />
        <div className={`absolute inset-0 bg-linear-to-b from-black/45 via-black/10 via-40% to-black/65 transition-opacity pointer-coarse:from-transparent pointer-coarse:via-transparent ${reveal}`}>
          {ready && !playing && (
            <button
              className={`absolute grid place-content-center rounded-full bg-white text-[#111117] shadow-lg transition not-disabled:hover:scale-110 pointer-fine:top-1/2 pointer-fine:left-1/2 pointer-fine:size-13 pointer-fine:-translate-1/2 pointer-coarse:right-1.5 pointer-coarse:bottom-1.5 pointer-coarse:size-11 ${starting ? "" : "disabled:opacity-50"}`}
              aria-label={`Play ${game.name}`}
              title="Play"
              disabled={busy !== null}
              onClick={() => onPlay(game)}
            >
              {starting ? (
                <span className="size-5 animate-spin rounded-full border-2 border-current border-t-transparent" />
              ) : (
                <Icon name="play" solid className="size-6" />
              )}
            </button>
          )}
          {library.romm_play && game.id > 0 && game.status !== "missing" && (
            <a
              className="absolute bottom-1.5 left-1.5 flex min-h-9 items-center gap-1 rounded-full border border-white/15 bg-black/75 px-2.5 text-xs font-medium hover:border-white/30 hover:bg-black/90"
              href={library.romm_play[game.platform].replace("{id}", String(game.id))}
              target="_blank"
              rel="noreferrer"
              aria-label={`Play ${game.name} in RomM, opens a new tab`}
              title="Play alone in RomM. Saves made there stay in RomM."
            >
              RomM
              <Icon name="open" className="size-3" />
            </a>
          )}
        </div>
        {playing && (
          <span className="absolute top-2.5 left-2 flex items-center gap-1.5 rounded-md bg-black/80 px-1.5 py-1 text-[11px] font-semibold">
            <span aria-hidden className="size-1.5 animate-pulse rounded-full bg-good" />
            Playing
          </span>
        )}
        <Badges game={game} biosReady={library.bios_ready} />
      </div>
      {/* Cards line up at the top, so a second line moves nothing. */}
      <div className="mt-2 line-clamp-2 px-px text-center text-xs leading-4.5 wrap-break-word" title={[game.name, ...game.versions.map((v) => v.file)].join("\n")}>
        <span
          className={`mr-1.5 inline-block rounded-full px-1.5 text-[10px] leading-4 font-semibold tracking-wide ${TINTS[game.platform]}`}
          title={CONSOLES[game.platform].name}
        >
          {CONSOLES[game.platform].short}
        </span>
        <h4 className="inline text-white/85 group-hover:text-ink">{game.name}</h4>
      </div>
      {!ready && <p className="mt-0.5 text-center text-xs text-dim">{PROBLEM[game.status as "archived" | "missing"]}</p>}
    </li>
  );
}

/** The library: rows by category, or the matching games while searching or filtering. Without rows, every game is listed. */
export default function GameGrid({ portal, rows: withRows = false, blocked, running, onPlay, onOffline, prefs, ...rest }: GridProps) {
  const { library } = rest;
  const [picked, setPicked] = useState<Title | null>(null);
  // Without anything to choose, or with the choice made in the profile, the game starts straight away.
  const play = (game: Title) => {
    const server = onServer(game);
    // Someone who has saved can choose which save to open, or start another one.
    const choice = game.my_saves > (prefs.start === "ask" ? 0 : 1);
    if (running || choice || game.versions.length > 1) setPicked(game);
    else if (game.browser && (!server || prefs.start === "offline")) onOffline(game);
    else if (server && !blocked && prefs.start === "internet") onPlay(game);
    else setPicked(game);
  };
  const card = { ...rest, onPlay: play };
  const games = useMemo(() => titlesOf(library.games), [library.games]);
  const [query, setQuery] = useState("");
  const [players, setPlayers] = useState<Players>("all");
  const [genre, setGenre] = useState("");
  const [platform, setPlatform] = useState<Platform | "all">("all");
  const counts = useMemo(() => {
    const found = new Map<Platform, number>();
    for (const g of games) found.set(g.platform, (found.get(g.platform) ?? 0) + 1);
    return found;
  }, [games]);
  const platforms = useMemo(() => (Object.keys(CONSOLES) as Platform[]).filter((id) => counts.has(id)), [counts]);
  const mixed = platforms.length > 1;
  const only = mixed && platforms.includes(platform as Platform) ? platform : "all";
  const genres = useMemo(() => [...new Set(games.flatMap((g) => g.genres))].sort(), [games]);
  // A sync can remove the chosen genre from the library.
  const chosen = genres.includes(genre) ? genre : "";
  const consoleOptions: FilterOption[] = [
    { id: "all", name: "All consoles", count: games.length },
    ...platforms.map((id) => ({ id, name: CONSOLES[id].name, short: CONSOLES[id].short, count: counts.get(id)! })),
  ];
  // Only the genres of the chosen console, and the chosen one so it can be seen and undone.
  const genreOptions = useMemo<FilterOption[]>(() => {
    const here = games.filter((g) => only === "all" || g.platform === only);
    return [
      { id: "", name: "All genres", count: here.length },
      ...genres
        .map((id) => ({ id, name: capital(id), count: here.filter((g) => g.genres.includes(id)).length }))
        .filter((o) => o.count > 0 || o.id === chosen),
    ];
  }, [games, genres, only, chosen]);
  const shown = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    const { match } = PLAYERS.find((p) => p.id === players)!;
    const named = (g: Title, v: Game) => words.every((w) => `${g.name} ${v.name} ${v.file}`.toLowerCase().includes(w));
    // Also by genre, for example "mario racing".
    const found = (g: Title, v: Game) =>
      words.every((w) => `${g.name} ${v.name} ${v.file} ${v.genres.join(" ")}`.toLowerCase().includes(w));
    const matching = games.filter(
      (g) =>
        (only === "all" || g.platform === only) &&
        g.versions.some(
          (v) =>
            match(v) &&
            (!chosen || v.genres.includes(chosen)) &&
            found(g, v),
        ),
    );
    // First the games with these words in their name, and those that are mainly of the chosen genre.
    const distance = (g: Title) => (g.versions.some((v) => named(g, v)) ? 0 : 2) + (!chosen || g.genres[0] === chosen ? 0 : 1);
    return matching.sort((a, b) => distance(a) - distance(b));
  }, [games, query, players, chosen, only]);

  const filtered = query.trim() !== "" || players !== "all" || chosen !== "";
  // Choosing a console keeps the rows, with only its games.
  const rows = useMemo(
    () => (withRows ? rowsFor(games.filter((g) => only === "all" || g.platform === only)) : []),
    [withRows, games, only],
  );
  // Where RomM knows few genres, the rows would leave out most games of the chosen console.
  const sorted = useMemo(() => {
    const here = games.filter((g) => g.platform === only);
    return only === "all" || here.filter((g) => g.genres.length > 0).length * 2 > here.length;
  }, [games, only]);
  const browsing = !filtered && rows.length > 0 && sorted;
  const side = withRows ? "gutter" : ""; // a dialog has its own padding
  const top = useRef<HTMLDivElement>(null); // where the bar sits before it is pinned
  const bar = useRef<HTMLDivElement>(null);
  const [pinned, setPinned] = useState(false);
  useEffect(() => {
    const check = () => setPinned(bar.current!.getBoundingClientRect().top - top.current!.getBoundingClientRect().top > 1);
    check();
    // Capturing also hears a dialog scroll.
    document.addEventListener("scroll", check, { capture: true, passive: true });
    window.addEventListener("resize", check);
    return () => {
      document.removeEventListener("scroll", check, { capture: true });
      window.removeEventListener("resize", check);
    };
  }, []);
  // A new search or filter from the pinned bar shows its games from the first one.
  const wanted = [query, players, chosen, only].join("\n");
  const before = useRef(wanted);
  useEffect(() => {
    if (before.current === wanted) return;
    before.current = wanted;
    if (bar.current!.getBoundingClientRect().top - top.current!.getBoundingClientRect().top > 1) top.current!.scrollIntoView({ block: "start" });
  }, [wanted]);
  const seeAll = ({ players: who = "all", genre: which = "" }: NonNullable<Row["all"]>) => {
    setPlayers(who);
    setGenre(which);
    top.current?.scrollIntoView({ block: "start" });
  };

  return (
    <>
      <div ref={top} className={withRows ? "scroll-mt-15" : ""} />
      {/* Stays in view while the games scroll, below the page's header or at the top of a dialog. Not on very low screens, where it would cover the games. */}
      <div
        ref={bar}
        className={`${withRows ? "gutter top-15" : "-top-5 -mx-5 px-5"} z-15 -mt-2.5 mb-3.5 flex flex-wrap items-center gap-x-2 gap-y-2.5 py-2.5 sm:gap-x-5 [@media(min-height:30rem)]:sticky`}
      >
        <div
          aria-hidden
          className={`pointer-events-none absolute inset-0 -z-10 border-b border-line backdrop-blur-xl transition-opacity ${withRows ? "bg-shell/75" : "bg-panel/90"} ${pinned ? "" : "opacity-0"}`}
        />
        <div className="relative min-w-40 max-w-sm flex-1 sm:min-w-64">
          <Icon name="search" className="pointer-events-none absolute top-1/2 left-3.5 size-4.5 -translate-y-1/2 text-dim" />
          <input
            type="search"
            aria-label="Search games"
            placeholder="Search games"
            className="field rounded-full! pl-10!"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        {mixed && (
          <FilterMenu
            title="Consoles"
            label="Filter by console"
            options={consoleOptions}
            value={only}
            onChange={(id) => setPlatform(id as Platform | "all")}
          />
        )}
        <div className="max-sm:[&_button]:px-2">
          <Choices label="Filter by players" value={players} options={PLAYERS} onChange={setPlayers} />
        </div>
        {genres.length > 0 && <FilterMenu title="Genres" label="Filter by genre" options={genreOptions} value={chosen} onChange={setGenre} />}
        {(filtered || only !== "all") && (
          <button
            type="button"
            className="btn btn-plain rounded-full!"
            onClick={() => {
              setQuery("");
              setPlayers("all");
              setGenre("");
              setPlatform("all");
            }}
          >
            Clear filters
          </button>
        )}
      </div>
      {shown.length === 0 && <p className={`${side} py-8 text-dim`}>No games match your search and filters.</p>}
      {browsing ? (
        <div className="space-y-2">
          {rows.map((row) => (
            <GameRow key={row.id} title={row.title} icon={row.icon} note={row.note} onAll={row.all && (() => seeAll(row.all!))}>
              {row.games.map((game) => (
                <GameCard key={game.id} game={game} {...card} className="w-32.5 shrink-0 sm:w-39.5" />
              ))}
            </GameRow>
          ))}
        </div>
      ) : (
        <ul className={`${side} grid grid-cols-[repeat(auto-fill,minmax(6.5rem,1fr))] gap-x-3 gap-y-5 sm:grid-cols-[repeat(auto-fill,minmax(9.25rem,1fr))] sm:gap-x-4`}>
          {shown.map((game) => (
            <GameCard key={game.id} game={game} {...card} />
          ))}
        </ul>
      )}
      {picked && (
        <PlayDialog
          title={picked}
          wifi={library.online_ready}
          blocked={blocked}
          running={running}
          prefs={prefs}
          onClose={() => setPicked(null)}
          portal={portal}
          onInternet={(game, save, relay) => {
            setPicked(null);
            onPlay(game, save, relay);
          }}
          onOffline={(game, save) => {
            setPicked(null);
            onOffline(game, save);
          }}
        />
      )}
    </>
  );
}
