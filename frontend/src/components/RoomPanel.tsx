import type { ReactNode } from "react";
import { api, personOf, type Session } from "../api";
import type { Portal } from "../App";
import { freeSlots, isShared, numberOf, playersOf, spectatorsOf } from "../room";
import Avatar from "./Avatar";
import { useAction } from "./ui";

function Row({ badge, children, action }: { badge?: string; children: ReactNode; action?: ReactNode }) {
  return (
    <li className="flex min-h-11 items-center gap-3 px-3 py-1.5">
      {badge && <span className="w-7 shrink-0 text-xs font-semibold text-dim">{badge}</span>}
      <span className="flex min-w-0 flex-1 items-center gap-2.5">{children}</span>
      {action}
    </li>
  );
}

/** The players and spectators of a game. Without `mine`, only the list. */
export function RoomLists({ portal, party, mine }: { portal: Portal; party: string; mine?: Session }) {
  const { live, me } = portal;
  const { busy, error, run } = useAction();
  const players = playersOf(live, party);
  const spectators = spectatorsOf(live, party);
  const shared = players.some(isShared);
  const free = shared ? freeSlots(players) : [];
  const watching = mine?.spectator && mine.status === "running";
  const person = (s: Session, note?: string) => (
    <>
      <Avatar {...personOf(live, s.slug, s.username)} className="size-7 text-xs" />
      <span className="min-w-0 truncate">
        {s.username}
        {s.slug === me.slug && <span className="text-dim"> (you)</span>}
        {note && <span className="block truncate text-xs text-dim">{note}</span>}
      </span>
    </>
  );
  const tight = "min-h-8! px-3! text-[13px]!";
  const small = `btn btn-plain ${tight}`;
  const swap = (player: string | null) => void run("swap", () => api("/sessions/swap", "POST", { player }));
  const seat = (play: boolean) => void run("seat", () => api("/sessions/seat", "POST", { play }));
  return (
    <div className="space-y-4 text-sm">
      <section aria-label="Players">
        <h3 className="mb-1.5 font-semibold">Players</h3>
        <ul className="divide-y divide-line rounded-xl border border-line">
          {players.map((s) => {
            const number = numberOf(s, players);
            return (
              <Row
                key={s.slug}
                badge={number ? `P${number}` : undefined}
                action={
                  watching && shared && !s.is_host && free.length === 0 ? (
                    mine.wants === s.slug ? (
                      <button type="button" className={small} disabled={busy !== null} onClick={() => swap(null)}>
                        Cancel request
                      </button>
                    ) : (
                      <button type="button" className={small} disabled={busy !== null} onClick={() => swap(s.slug)}>
                        Ask to swap
                      </button>
                    )
                  ) : shared && mine?.slug === s.slug && !s.is_host ? (
                    <button type="button" className={small} disabled={busy !== null || s.status !== "running"} onClick={() => seat(false)}>
                      Watch instead
                    </button>
                  ) : undefined
                }
              >
                {person(s, s.is_host && players.length > 1 ? "Host" : undefined)}
              </Row>
            );
          })}
          {free.map((n, i) => (
            <Row
              key={n}
              badge={`P${n}`}
              action={
                watching && i === 0 ? (
                  <button type="button" className={`btn btn-primary ${tight}`} disabled={busy !== null} onClick={() => seat(true)}>
                    Take controller
                  </button>
                ) : undefined
              }
            >
              <span className="text-dim">Free</span>
            </Row>
          ))}
        </ul>
      </section>
      <section aria-label="Spectators">
        <h3 className="mb-1.5 font-semibold">Spectators</h3>
        {spectators.length === 0 ? (
          <p className="text-dim">Nobody is watching.</p>
        ) : (
          <ul className="divide-y divide-line rounded-xl border border-line">
            {spectators.map((s) => {
              const wanted = players.find((p) => p.slug === s.wants);
              const watched = players.find((p) => p.slug === s.host);
              return <Row key={s.slug}>{person(s, wanted ? `Asks to swap with ${wanted.username}` : !shared && players.length > 1 && watched ? `Watches ${watched.username}` : undefined)}</Row>;
            })}
          </ul>
        )}
      </section>
      {error && <p role="alert" className="text-bad">{error}</p>}
    </div>
  );
}

/** The same during a game, with what this person can do. */
export default function RoomPanel({ portal, mine, onLeave }: { portal: Portal; mine: Session; onLeave: () => void }) {
  const { busy, error, run } = useAction();
  const players = playersOf(portal.live, mine.party);
  const shared = isShared(mine);
  const friend = players.find((s) => s.slug !== mine.slug);
  const watched = players.find((s) => s.slug === mine.host);
  return (
    <div className="space-y-4 text-sm">
      <RoomLists portal={portal} party={mine.party} mine={mine} />
      {mine.spectator && shared && freeSlots(players).length === 0 && <p className="text-dim">All controllers are taken. If you ask a player to swap, they can hand theirs over when the match ends.</p>}
      {mine.spectator && !shared && watched && mine.game_id !== null && (
        <div className="space-y-2">
          <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={() => void run("join", async () => { await portal.play(mine.game_id!, watched.slug, undefined, mine.relay); onLeave(); })}>
            Join and play
          </button>
          <p className="text-dim">Everyone has their own console in this game, so yours starts first. The others play on.</p>
        </div>
      )}
      {!mine.spectator && !shared && friend && (
        <div className="space-y-2">
          <button type="button" className="btn btn-plain" disabled={busy !== null} onClick={() => void run("watch", async () => { await portal.watch(friend.slug); onLeave(); })}>
            Watch {friend.username} instead
          </button>
          <p className="text-dim">This stops your own console, so save in the game first.</p>
        </div>
      )}
      {error && <p role="alert" className="text-bad">{error}</p>}
    </div>
  );
}

/** Spectators who ask this player for their controller. */
export function SwapRequests({ portal, mine }: { portal: Portal; mine: Session }) {
  const { busy, error, run } = useAction();
  const asking = spectatorsOf(portal.live, mine.party).filter((s) => s.wants === mine.slug);
  const answer = (player: string, accept: boolean) => void run(player, () => api("/sessions/swap/answer", "POST", { player, accept }));
  return (
    <>
      {asking.map((s) => (
        <div key={s.slug} role="status" className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line bg-panel px-3 py-2 text-sm">
          <p className="min-w-48 flex-1">
            {s.username} would like to play. Hand over your controller when the match ends, and you will watch.
            {error && <span role="alert" className="block text-bad">{error}</span>}
          </p>
          <button className="btn btn-primary" disabled={busy !== null} onClick={() => answer(s.slug, true)}>
            Swap now
          </button>
          <button className="btn btn-plain" disabled={busy !== null} onClick={() => answer(s.slug, false)}>
            Decline
          </button>
        </div>
      ))}
    </>
  );
}
