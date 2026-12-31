import { useState } from "react";
import { CONSOLES, type Game, type Session } from "../api";
import type { Portal } from "../App";
import { freeSlots, isShared, playersOf } from "../room";
import { ModeStep, OptionsStep, type Mode } from "./PlaySteps";
import { RoomLists } from "./RoomPanel";
import RouteChoice from "./RouteChoice";
import SaveSlots from "./SaveSlots";
import { Choices, Modal, Notice, useAction } from "./ui";

/** Join a friend's game: first online or offline, then as a player or a spectator, and with what. */
export default function JoinDialog({ portal, target, game, onClose }: { portal: Portal; target: Session; game: Game | undefined; onClose: () => void }) {
  const { live, me } = portal;
  const { busy, error, run } = useAction();
  const offline = game?.browser === true;
  const [mode, setMode] = useState<Mode | null>(offline ? null : "internet");
  const [role, setRole] = useState<"player" | "spectator">("player");
  const [save, setSave] = useState<string | null>(null);
  const [relay, setRelay] = useState(false);
  const players = playersOf(live, target.party);
  const mine = live?.sessions.find((s) => s.slug === me.slug);
  const others = players.filter((s) => s.slug !== me.slug);
  const shared = isShared(target);
  const most = game?.players ?? null;
  const full = shared ? freeSlots(players).length === 0 && !players.some((s) => s.slug === me.slug) : most !== null && others.length >= Math.max(most, 2);
  const chosen = full ? "spectator" : role;
  // Of a player who has left in the meantime.
  const gone = !others.some((s) => s.slug === target.slug);
  // On the other consoles, only the host's save is used.
  const ownSave = chosen === "player" && ["lan", "link"].includes(CONSOLES[target.platform].together ?? "");

  if (mode === null) {
    return (
      <Modal title={target.game_name} onClose={onClose}>
        <ModeStep game={game!} blocked={live?.blocked ?? null} friend={target.username} onPick={setMode} />
      </Modal>
    );
  }
  const onBack = offline ? () => setMode(null) : undefined;
  const running = mine && !mine.spectator && (mode === "offline" || mine.party !== target.party) && (
    <Notice>{mine.game_name} is still running and closes when you {mode === "offline" ? "start" : "join"}. Save inside it first.</Notice>
  );
  if (mode === "offline") {
    return (
      <Modal title={target.game_name} onClose={onClose}>
        <OptionsStep
          key={mode}
          mode={mode}
          onBack={onBack}
          action={
            <button type="button" className="btn btn-primary w-full" onClick={() => portal.playOffline(game!.id, save)}>
              Start game
            </button>
          }
        >
          {running}
          <SaveSlots gameId={game!.id} value={save} onChange={setSave} />
          <p className="text-sm text-dim">You play alone on this device. {target.username} does not see it.</p>
        </OptionsStep>
      </Modal>
    );
  }
  return (
    <Modal title={target.game_name} onClose={onClose}>
      <OptionsStep
        key={mode}
        mode={mode}
        onBack={onBack}
        action={
          <div className="space-y-3">
            {gone && <Notice>{target.username} has left this game.</Notice>}
            {error && <Notice tone="bad">{error}</Notice>}
            <button
              type="button"
              className="btn btn-primary w-full"
              disabled={busy !== null || gone || (chosen === "player" && Boolean(live?.blocked))}
              onClick={() => void run("join", () => (chosen === "spectator" ? portal.watch(target.slug, relay) : portal.play(target.game_id!, target.slug, ownSave ? save : null, relay)))}
            >
              {busy ? "Joining" : chosen === "spectator" ? "Watch" : "Join game"}
            </button>
          </div>
        }
      >
        <div className="space-y-2">
          <Choices
            label="Join as"
            value={chosen}
            options={[
              { id: "player", label: "Player" },
              { id: "spectator", label: "Spectator" },
            ]}
            onChange={setRole}
          />
          <p className="text-sm text-dim">
            {full
              ? "The game is full. You can watch, and ask to play from there."
              : chosen === "spectator"
                ? "You see and hear the game and can use the party chat, without a controller."
                : shared
                  ? "You get the next free controller on the host's console."
                  : "Your own console starts and connects to theirs."}
          </p>
        </div>
        {running}
        {ownSave && target.game_id !== null && <SaveSlots gameId={target.game_id} value={save} onChange={setSave} />}
        {/* On someone else's console, the stream is of the kind that this console has. */}
        <RouteChoice portal={portal} relay={relay} onChange={setRelay} off={(shared || chosen === "spectator") && target.status === "running" && target.transport !== "webrtc"} />
        <RoomLists portal={portal} party={target.party} />
      </OptionsStep>
    </Modal>
  );
}
