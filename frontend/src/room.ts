import { CONSOLES, type Live, type Session } from "./api";

/** Everyone in a party who plays: player 1 first, then by controller, or by who came first. */
export const playersOf = (live: Live | null, party: string | undefined): Session[] =>
  (live?.sessions ?? [])
    .filter((s) => s.party === party && !s.spectator && s.status !== "stopping")
    .sort((a, b) => Number(b.is_host) - Number(a.is_host) || a.slot - b.slot || a.started_at.localeCompare(b.started_at));

export const spectatorsOf = (live: Live | null, party: string | undefined): Session[] =>
  (live?.sessions ?? []).filter((s) => s.party === party && s.spectator && s.status !== "stopping");

/** Friends play on the host's console, so controllers can change hands during the game. */
export const isShared = (s: Session) => CONSOLES[s.platform].together === "shared";

/** The player number, where the portal decides it. In DS, 3DS and GBA games, the game does. */
export const numberOf = (s: Session, players: Session[]): number | null => {
  const { together } = CONSOLES[s.platform];
  return together === "shared" ? s.slot : together === "netplay" ? players.indexOf(s) + 1 : null;
};

/** The controllers of a shared console that nobody holds. */
export const freeSlots = (players: Session[]): number[] => {
  const seats = players.find((s) => s.is_host)?.seats ?? 0;
  return Array.from({ length: seats }, (_, i) => i + 1).filter((n) => !players.some((s) => s.slot === n));
};
