import { useNavigate } from "react-router-dom";
import { useEffect, useState } from "react";
import { api, duration, isMultiplayer, personOf, useNow } from "../api";
import type { Game, Session } from "../api";
import type { Portal } from "../App";
import Avatar from "../components/Avatar";
import { setBackdrop } from "../components/Backdrop";
import GameGrid from "../components/GameGrid";
import Icon from "../components/Icon";
import JoinDialog from "../components/JoinDialog";
import { enterFullscreen } from "../fullscreen";
import { Cover, hasCover, Notice, useAction } from "../components/ui";

export default function Dashboard({ portal }: { portal: Portal }) {
  const { me, live, library } = portal;
  const { busy, error, run } = useAction();
  const navigate = useNavigate();
  const now = useNow();
  const games = library?.games;
  const mine = live?.sessions.find((s) => s.slug === me.slug);
  const playing = live?.sessions.filter((s) => s.status !== "stopping") ?? [];
  // One card for each game that friends can really join, with everyone in it. The host comes first.
  const parties = new Map<string, Session[]>();
  for (const s of playing) {
    if (s.host_left || !isMultiplayer(games?.find((g) => g.id === s.game_id))) continue;
    parties.set(s.party, s.is_host ? [s, ...(parties.get(s.party) ?? [])] : [...(parties.get(s.party) ?? []), s]);
  }
  const lobbies = [...parties.values()].filter((people) => people.some((s) => s.slug !== me.slug && !s.spectator));
  const [joining, setJoining] = useState<Session | null>(null);
  const shown = new Set(lobbies.flat().map((s) => s.slug));
  const others = Object.entries(live?.people ?? {})
    .map(([slug, p]) => ({ ...personOf(live, slug, p.username), game: playing.find((s) => s.slug === slug)?.game_name }))
    .filter((p) => p.slug !== me.slug && !shown.has(p.slug) && (p.game || live!.online.includes(p.name)));
  const play = (id: number, save?: string | null, relay?: boolean) => void run(`play-${id}`, () => portal.play(id, undefined, save, relay));

  // Behind the page: the game in progress, or the last one played, until a cover is pointed at.
  const latest = games?.reduce<Game | undefined>(
    (best, g) => (g.has_cover && g.my_last_played && (!best || g.my_last_played > best.my_last_played!) ? g : best),
    undefined,
  );
  const art = mine && hasCover(games, mine.game_id) ? mine.game_id : (latest?.id ?? null);
  useEffect(() => {
    setBackdrop(art, 0);
    return () => setBackdrop(null, 0);
  }, [art]);

  return (
    <main className="mx-auto max-w-[1920px] space-y-7 pt-4 pb-24 md:pb-12">
      <div className="gutter space-y-3 empty:hidden">
        {!portal.connected && <Notice>Reconnecting to live updates.</Notice>}
        {live?.blocked && <Notice tone="bad">Games cannot start right now: {live.blocked}</Notice>}
        {(error ?? live?.error) && <Notice tone="bad">{error ?? live?.error}</Notice>}
      </div>

      {mine && (
        <section aria-label="Your game" className="gutter flex flex-wrap items-end gap-x-6 gap-y-4">
          <Cover id={mine.game_id} name={mine.game_name} has={hasCover(games, mine.game_id)} className="aspect-2/3 w-28 rounded-lg shadow-cover sm:w-36" />
          <div className="min-w-48 flex-1 space-y-4">
            <div>
              <p className="flex items-center gap-2 text-sm text-dim">
                <span aria-hidden className="size-2 animate-pulse rounded-full bg-good" />
                {mine.status === "running" ? `${mine.spectator ? "You are watching" : "Your game"}, ${duration(mine.started_at, now)}` : mine.detail || "Starting"}
              </p>
              <h2 className="mt-1 text-2xl font-bold tracking-tight text-balance sm:text-[32px] sm:leading-tight">{mine.game_name}</h2>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                className="btn bg-white text-[#111117] not-disabled:hover:bg-[#e6e6e6]"
                disabled={mine.status === "stopping"}
                onClick={() => {
                  if (portal.profile.preferences.fullscreen) void enterFullscreen();
                  navigate("/session");
                }}
              >
                <Icon name="play" solid />
                {mine.spectator ? "Keep watching" : "Resume game"}
              </button>
              <button
                className="btn btn-danger"
                disabled={busy !== null || mine.status === "stopping"}
                onClick={() => void run("stop", () => api("/sessions/stop", "POST"))}
              >
                {mine.status === "stopping" ? "Saving" : mine.spectator ? "Stop watching" : "Stop session"}
              </button>
            </div>
          </div>
        </section>
      )}

      <section aria-labelledby="lobbies">
        <div className="gutter flex flex-wrap items-center gap-x-2.5 gap-y-1">
          <Icon name="people" className="size-5 text-dim" />
          <h2 id="lobbies" className="text-[15px] font-semibold tracking-wide">
            Playing now
          </h2>
          {others.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 text-xs text-dim">
              Also online
              {others.map(({ game, ...person }) => (
                <Avatar key={person.slug} {...person} className="size-6 text-[11px]" tip={game ? `${person.name}, playing ${game}` : person.name} />
              ))}
            </div>
          )}
        </div>
        {lobbies.length === 0 ? (
          games && (
            <p className="gutter mt-2 text-sm text-dim">No friends are in a multiplayer game. Start one and they can join you here.</p>
          )
        ) : (
          <ul className="gutter no-scrollbar flex gap-4 overflow-x-auto pt-4 pb-3">
            {lobbies.map((people) => {
              // Joining anyone but yourself leads to the same game.
              const s = people.find((p) => p.slug !== me.slug && !p.spectator)!;
              const watching = people.filter((p) => p.spectator);
              return (
                <li key={s.party} className="w-37.5 shrink-0">
                  <button
                    className="group block w-full rounded-lg disabled:opacity-60"
                    aria-label={`Join game: ${s.username}, ${s.game_name}`}
                    title="Join game"
                    disabled={s.game_id === null || busy !== null || Boolean(live?.blocked)}
                    onClick={() => setJoining(s)}
                  >
                    <span className="relative block aspect-2/3 overflow-hidden rounded-lg ring-2 ring-live transition group-enabled:group-hover:scale-105 group-enabled:group-hover:shadow-cover">
                      <Cover id={s.game_id} name={s.game_name} has={hasCover(games, s.game_id)} className="size-full" />
                      <span className="absolute bottom-2.5 left-1/2 grid size-11 -translate-x-1/2 place-content-center rounded-full bg-white text-[#111117] shadow-[0_4px_16px_rgb(0_0_0/0.6)] transition group-enabled:group-hover:scale-110">
                        <Icon name="join" />
                      </span>
                    </span>
                  </button>
                  <p className="mt-2.5 line-clamp-2 text-center text-[13px] font-semibold" title={s.game_name}>
                    {s.game_name}
                  </p>
                  <div className="mt-1.5 flex flex-wrap justify-center gap-1">
                    {people.filter((p) => !p.spectator).map((p) => (
                      <Avatar key={p.slug} {...personOf(live, p.slug, p.username)} className="size-7 text-xs" tip={p.slug === me.slug ? `${p.username} (you)` : p.username} />
                    ))}
                  </div>
                  {watching.length > 0 && (
                    <p className="mt-1.5 flex items-center justify-center gap-1 text-xs text-dim" title={`Watching: ${watching.map((p) => p.username).join(", ")}`}>
                      <Icon name="eye" className="size-4" />
                      {watching.length} watching
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {joining && (
        <JoinDialog portal={portal} target={joining} game={games?.find((g) => g.id === joining.game_id)} onClose={() => setJoining(null)} />
      )}

      <section aria-labelledby="library">
        <h2 id="library" className="sr-only">
          Library
        </h2>
        <div className="gutter empty:hidden">
          {portal.libraryError && <Notice tone="bad">{portal.libraryError}</Notice>}
          {!library && !portal.libraryError && <p className="text-dim">Loading games</p>}
          {library && library.games.length === 0 && (
            <p className="text-dim">
              {me.is_admin
                ? "No games yet. Check the RomM settings and rescan on the Admin page."
                : "No games yet. Ask your admin to rescan the library."}
            </p>
          )}
        </div>
        {library && library.games.length > 0 && (
          <GameGrid
            rows
            prefs={portal.profile.preferences}
            library={library}
            busy={busy}
            blocked={live?.blocked ?? null}
            running={mine?.spectator ? undefined : mine?.game_name}
            currentId={mine && mine.status !== "stopping" ? mine.game_id : undefined}
            portal={portal}
            onPlay={(g, save, relay) => play(g.id, save, relay)}
            onOffline={(g, save) => portal.playOffline(g.id, save)}
          />
        )}
      </section>
    </main>
  );
}
