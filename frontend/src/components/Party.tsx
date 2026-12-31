import { api, CONSOLES, type Session } from "../api";
import type { Portal } from "../App";
import { useAction } from "./ui";

/** The other players in this player's party, without spectators. */
export const partyOf = (portal: Portal, mine: Session | undefined): Session[] =>
  mine ? portal.live!.sessions.filter((s) => s.party === mine.party && s.slug !== mine.slug && !s.spectator && s.status !== "stopping") : [];

/** Who is in the party, and the parties of others playing the same game. */
export default function Party({ portal, mine }: { portal: Portal; mine: Session }) {
  const { busy, error, run } = useAction();
  const members = partyOf(portal, mine);
  if (mine.spectator) return <p className="text-sm text-dim">You are watching {members.map((s) => s.username).join(", ")}. This chat is for players and spectators.</p>;
  const lan = CONSOLES[mine.platform].together === "lan";
  const parties = new Map<string, Session[]>();
  for (const s of portal.live!.sessions) {
    if (s.title !== mine.title || s.party === mine.party || s.status === "stopping" || s.host_left || s.spectator) continue;
    parties.set(s.party, [...(parties.get(s.party) ?? []), s]);
  }
  const move = (slug: string | null) => void run(slug ?? "leave", () => api("/sessions/party", "POST", { join: slug }));
  return (
    <div className="space-y-2 text-sm">
      {members.length > 0 ? (
        <div className="flex items-center justify-between gap-2">
          <p className="text-dim">In your party: {members.map((s) => s.username).join(", ")}</p>
          {/* The others are connected to the host's console, so it cannot leave without ending the game. */}
          {(lan || mine.guest) && !mine.host_left && (
            <button className="btn btn-plain" disabled={busy !== null || mine.status === "stopping"} onClick={() => move(null)}>
              Leave
            </button>
          )}
        </div>
      ) : (
        <p className="text-dim">Nobody else is in your party.</p>
      )}
      {[...parties.values()].map((people) => (
        <button
          key={people[0].party}
          className="btn btn-plain w-full whitespace-normal!"
          disabled={busy !== null || mine.status === "stopping"}
          onClick={() => move(people[0].slug)}
        >
          {lan ? "Join party of" : "Save first, then join"} {people.map((s) => s.username).join(", ")}
        </button>
      ))}
      {error && <p role="alert" className="text-bad">{error}</p>}
    </div>
  );
}
