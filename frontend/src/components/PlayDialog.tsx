import { useState } from "react";
import { onServer, type Game, type Remote } from "../api";
import type { Portal } from "../App";
import { useLaunchOptions } from "../launch";
import { keysText, REMOTES, type Preferences } from "../profile";
import { labels, savesNote, type Title } from "../versions";
import { ModeStep, OptionsStep, type Mode } from "./PlaySteps";
import RouteChoice from "./RouteChoice";
import SaveSlots from "./SaveSlots";
import { Modal, Notice } from "./ui";

interface Props {
  portal: Portal;
  title: Title;
  /** There is a community server for Nintendo Wi-Fi Connection. */
  wifi: boolean;
  blocked: string | null;
  running?: string;
  prefs: Preferences;
  onClose: () => void;
  /** `save` is the chosen one, or null for the one used last. */
  onInternet: (game: Game, save: string | null, relay: boolean) => void;
  onOffline: (game: Game, save: string | null) => void;
}

/** Which ROM to play, for a game that the library has more than once. */
function Versions({ versions, value, onChange }: { versions: Game[]; value: Game; onChange: (game: Game) => void }) {
  const names = labels(versions);
  const last = versions.reduce((best, g) => ((g.my_last_played ?? "") > (best.my_last_played ?? "") ? g : best));
  return (
    <fieldset>
      <legend className="mb-1.5 text-sm font-semibold">Version</legend>
      <div className="max-h-44 divide-y divide-line overflow-y-auto rounded-xl border border-line">
        {versions.map((g) => (
          <label key={g.id} className="flex min-h-11 cursor-pointer items-center gap-3 px-4 py-2 text-sm hover:bg-raised" title={g.file}>
            <input type="radio" name="version" className="size-4 shrink-0 accent-touch" checked={g.id === value.id} onChange={() => onChange(g)} />
            <span className="min-w-0 flex-1 break-words">{names.get(g.id)}</span>
            {g === last && g.my_last_played && <span className="shrink-0 text-xs text-dim">Last played</span>}
          </label>
        ))}
      </div>
      <p className="mt-1.5 text-xs text-dim">{savesNote(versions)}</p>
    </fieldset>
  );
}

/** Starts a game: first online or offline, then the options for that. Many games only offer one of them. */
export default function PlayDialog({ portal, title, wifi, blocked, running, prefs, onClose, onInternet, onOffline }: Props) {
  const [options, update] = useLaunchOptions();
  const server = title.versions.filter(onServer);
  const browser = title.versions.filter((g) => g.browser);
  const both = server.length > 0 && browser.length > 0;
  const [mode, setMode] = useState<Mode | null>(() => {
    if (!both) return browser.length > 0 ? "offline" : "internet";
    if (prefs.start === "offline" || (prefs.start === "internet" && !blocked)) return prefs.start;
    return null;
  });
  const [picked, setPicked] = useState<Game>(() => title.versions.find((g) => g.id === title.id) ?? title);
  const [save, setSave] = useState<string | null>(null);
  const [relay, setRelay] = useState(false);

  if (mode === null) {
    return (
      <Modal title={title.name} onClose={onClose}>
        <ModeStep game={browser.find((g) => g.id === picked.id) ?? browser[0]} blocked={blocked} onPick={setMode} />
      </Modal>
    );
  }
  const internet = mode === "internet";
  // Large versions of a game can be missing offline.
  const versions = internet ? server : browser;
  const game = versions.find((g) => g.id === picked.id) ?? versions[0] ?? picked;
  const style = options.remotes[game.id] ?? game.controls[0];
  return (
    <Modal title={title.name} onClose={onClose}>
      <OptionsStep
        key={mode}
        mode={mode}
        onBack={both ? () => setMode(null) : undefined}
        action={
          <button type="button" className="btn btn-primary w-full" disabled={internet && blocked !== null} onClick={() => (internet ? onInternet(game, save, relay) : onOffline(game, save))}>
            Start game
          </button>
        }
      >
        {running && <Notice>{running} is still running and closes when you start. Save inside it first.</Notice>}
        {internet && blocked && <Notice tone="bad">Not available right now: {blocked}</Notice>}
        {versions.length > 1 && <Versions versions={versions} value={game} onChange={setPicked} />}
        <SaveSlots gameId={game.id} value={save} onChange={setSave} />
        {internet && <RouteChoice portal={portal} relay={relay} onChange={setRelay} />}
        {internet && wifi && game.online && (
          <label className="flex min-h-10 items-center gap-2.5 text-sm" title="Points the DS at a community server that replaces Nintendo Wi-Fi Connection. Playing with friends here does not need it.">
            <input type="checkbox" className="size-4 shrink-0 accent-touch" checked={options.online} onChange={(e) => update({ online: e.target.checked })} />
            <span>
              Use the community Wi-Fi server <span className="text-dim">for the game's own online modes</span>
            </span>
          </label>
        )}
        {internet && game.controls.length > 1 && (
          <label className="flex min-h-10 flex-wrap items-center gap-x-3 gap-y-1 text-sm" title="Your friends hold theirs the same way">
            Wii Remote
            <select className="field w-auto flex-1 py-1.5" value={style} onChange={(e) => update({ remotes: { ...options.remotes, [game.id]: e.target.value as Remote } })}>
              {game.controls.map((control, i) => (
                <option key={control} value={control}>
                  {REMOTES[control]}
                  {i === 0 ? " (suggested)" : ""}
                </option>
              ))}
            </select>
          </label>
        )}
        {!both && internet && (
          <p className="text-xs text-dim">{game.platform === "wii" ? "A browser cannot run Wii games, so there is no offline play." : "This game is too large to run in a browser, so there is no offline play."}</p>
        )}
        {["n64", "3ds", "psx", "wii"].includes(game.platform) && <p className="text-xs text-dim">Keys: {keysText(game.platform, prefs.keys, style)}. Gamepads work too.</p>}
      </OptionsStep>
    </Modal>
  );
}
