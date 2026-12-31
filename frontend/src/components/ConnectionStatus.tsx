import type { Connection } from "../connection";

const LOOK: Record<Connection, [label: string, dot: string, hint: string]> = {
  connecting: ["Connecting", "bg-dim animate-pulse", "Opening the stream"],
  good: ["Via server", "bg-good", "The stream reaches you through the portal"],
  direct: ["Direct", "bg-good", "The stream comes straight from the server"],
  relayed: ["Relayed", "bg-good", "A network blocks the direct way, so the stream takes the relay server"],
  slow: ["Slow connection", "bg-top", "Your buttons take a while to arrive"],
  reconnecting: ["Reconnecting", "bg-bad animate-pulse", "The game goes on. The picture comes back by itself"],
};

export default function ConnectionStatus({ state, delay }: { state: Connection; delay: number | null }) {
  const [label, dot, hint] = LOOK[state];
  const measured = delay !== null && ["good", "direct", "relayed", "slow"].includes(state);
  return (
    <span role="status" className="inline-flex items-center gap-1.5 whitespace-nowrap" title={measured ? `${hint}. ${delay} ms there and back.` : `${hint}.`}>
      <span aria-hidden className={`size-1.5 rounded-full ${dot}`} />
      {label}
    </span>
  );
}
