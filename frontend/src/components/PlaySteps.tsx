import { useEffect, useRef, type ReactNode } from "react";
import { bytes, CONSOLES, onServer, type Game } from "../api";
import Icon, { type IconName } from "./Icon";

/** Where a game runs: on the server, with friends, or in this browser, alone. */
export type Mode = "internet" | "offline";

function Option(props: { icon: IconName; title: string; text: string; disabled?: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      className="group flex w-full items-center gap-4 rounded-xl border border-line bg-raised p-4 text-left transition-colors not-disabled:hover:border-brand disabled:opacity-50"
      disabled={props.disabled}
      onClick={props.onClick}
    >
      <span className="grid size-11 shrink-0 place-content-center rounded-full bg-white text-[#111117]">
        <Icon name={props.icon} />
      </span>
      <span className="min-w-0">
        <span className="block font-semibold">{props.title}</span>
        <span className="mt-0.5 block text-sm text-dim">{props.text}</span>
      </span>
    </button>
  );
}

const INTERNET = {
  lan: "Host or join friends, with chat.",
  netplay: "Friends can join as the next player, with chat.",
  link: "Trade, battle or race with friends who join, with chat. Everyone keeps their own save.",
  shared: "Friends can join as the next player, with chat.",
};

/** First step: online or offline. `friend` is the player to join, if any. */
export function ModeStep({ game, blocked, friend, onPick }: { game: Game; blocked: string | null; friend?: string; onPick: (mode: Mode) => void }) {
  const alone = game.players === 1;
  const together = CONSOLES[game.platform].together;
  return (
    <div className="space-y-3">
      <Option
        icon="globe"
        title="Internet play"
        // Watching a friend works even while no games can start.
        text={blocked && !friend ? `Not available right now: ${blocked}` : friend ? `Play with ${friend} or watch, with chat. Runs on the server.` : `${alone ? "" : `${INTERNET[together ?? "lan"]} `}Runs on the server.`}
        disabled={blocked !== null && !friend}
        onClick={() => onPick("internet")}
      />
      <Option
        icon="device"
        title="Offline play"
        text={`${friend ? `Play alone, without ${friend}. ` : onServer(game) && !alone ? "Play alone, with the same save. " : ""}Runs on this device, which downloads the game first${game.size ? ` (${bytes(game.size)})` : ""}.${game.platform === "3ds" ? " Experimental: needs a fast computer, and some games do not work." : ""}`}
        onClick={() => onPick("offline")}
      />
    </div>
  );
}

/** Second step: what there is to choose for that, and the button that starts it. */
export function OptionsStep({ mode, onBack, action, children }: { mode: Mode; onBack?: () => void; action: ReactNode; children: ReactNode }) {
  const back = useRef<HTMLButtonElement>(null);
  // The button that was pressed is gone, and with it the place on the page for keyboards and screen readers.
  useEffect(() => back.current?.focus({ preventScroll: true }), []);
  const title = mode === "internet" ? "Internet play" : "Offline play";
  return (
    <div className="space-y-5">
      {onBack ? (
        <button ref={back} type="button" className="-mt-2 -ml-2 flex min-h-9 items-center gap-1 rounded-full pr-3 pl-1 text-sm font-semibold hover:bg-raised" aria-label={`${title}. Back to the choice between internet and offline play`} onClick={onBack}>
          <Icon name="left" className="size-5" />
          {title}
        </button>
      ) : (
        <p className="text-sm font-semibold">{title}</p>
      )}
      {children}
      {/* Always in view, also below a long list of saves on a phone. */}
      <div className="sticky -bottom-5 z-10 -mx-5 -mb-5 bg-panel px-5 pt-1 pb-5">{action}</div>
    </div>
  );
}
