import type { Portal } from "../App";
import { Choices } from "./ui";

/** Which way this player's own stream takes. Nothing if the portal has no TURN server. */
export default function RouteChoice({ portal, relay, onChange, off = false }: { portal: Portal; relay: boolean; onChange: (relay: boolean) => void; off?: boolean }) {
  if (!portal.live?.relay) return null;
  return (
    <div className="space-y-2">
      {!off && (
        <Choices
          label="Connection"
          value={relay ? "relayed" : "direct"}
          options={[
            { id: "direct", label: "Direct" },
            { id: "relayed", label: "Relayed" },
          ]}
          onChange={(way) => onChange(way === "relayed")}
        />
      )}
      <p className="text-sm text-dim">
        {off
          ? "This console's stream goes through the server, because WebRTC did not reach someone on it."
          : relay
            ? "Your stream always takes the relay server. Try this if a direct connection stutters."
            : "The shortest way. If your network blocks it, the relay server takes over by itself."}
      </p>
    </div>
  );
}
