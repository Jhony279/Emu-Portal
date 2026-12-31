import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, CONSOLES, messageOf, type Game } from "../api";
import type { Portal } from "../App";
import BarButton from "../components/BarButton";
import { Modal, Notice } from "../components/ui";
import { canFullscreen, enterFullscreen, leaveFullscreen, useFullscreen } from "../fullscreen";
import { launchOptions } from "../launch";
import { takePicture } from "../picture";
import ControlsModal from "../components/ControlsModal";
import TouchLayer from "../components/TouchLayer";
import { attachPads } from "../pad";
import { TouchPad } from "../touch";
import { startOffline, takeAsked, useSaveSync, type Player, type Start } from "../offline";

function download(save: Uint8Array<ArrayBuffer>, name: string) {
  const url = URL.createObjectURL(new Blob([save]));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 10000);
}

// By the emulator's own messages.
const ERRORS: Record<string, string> = {
  "Network Error": "The game could not be downloaded. Check your connection.",
  "Outdated graphics driver": "This browser cannot run the game, because it has no WebGL 2. Try another browser.",
};

/** A game that runs in this browser. The server only keeps its save. */
export default function OfflinePage({ portal }: { portal: Portal }) {
  const id = Number(useParams().id);
  // Kept while playing, even if a library sync removes or renumbers the game.
  const known = useRef<Game | undefined>(undefined);
  const game = portal.library?.games.find((g) => g.id === id) ?? known.current;
  known.current = game;
  const [start, setStart] = useState<Start | null>(null);
  const [failed, setFailed] = useState<{ message: string; running: boolean } | null>(null);
  const [bar, setBar] = useState(true);
  const [leaving, setLeaving] = useState<"saving" | "failed" | null>(null);
  const fullscreen = useFullscreen();
  const frame = useRef<HTMLIFrameElement>(null);
  const navigate = useNavigate();
  const [touch] = useState(() => new TouchPad());
  const [controls, setControls] = useState<"open" | "editing" | null>(null);
  const [playing, setPlaying] = useState(false);
  const pads = useRef(portal.profile.preferences.pads);
  pads.current = portal.profile.preferences.pads;

  const player = useCallback(() => (frame.current?.contentWindow as { dsPlayer?: Player } | null)?.dsPlayer ?? null, []);
  const slot = start?.slot;
  const picture = useCallback(async () => {
    if (slot) await takePicture(frame.current, id, slot);
  }, [id, slot]);
  const sync = useSaveSync(id, start, player, () => void picture());

  const wanted = useRef<string | null>(null);
  const prepare = useCallback(
    (stop: boolean, save: string | null = wanted.current) => {
      wanted.current = save;
      setFailed(null);
      setStart(null);
      startOffline(id, stop, save).then(setStart, (e) => setFailed({ message: messageOf(e), running: e instanceof ApiError && e.status === 409 }));
    },
    [id],
  );
  const asked = useRef(false);
  useEffect(() => {
    if (asked.current) return;
    asked.current = true;
    const { stop, save } = takeAsked();
    prepare(stop, save);
  }, [prepare]);

  useEffect(() => {
    document.title = game ? `${game.name} - Emu-Portal` : "Emu-Portal";
    return () => {
      document.title = "Emu-Portal";
    };
  }, [game?.name]);

  const focusGame = () => player()?.focus();
  const exit = async () => {
    setLeaving("saving");
    await picture();
    if (await sync.flush()) navigate("/");
    else setLeaving("failed");
  };
  const keepCopy = () => {
    const save = sync.unsaved();
    if (save) download(save, `${game?.file.replace(/\.[^.]+$/, "") ?? "game"}${CONSOLES[game?.platform ?? "nds"].save}`);
  };

  if (failed || (portal.library && !game)) {
    return (
      <main className="grid min-h-dvh place-content-center justify-items-center gap-4 p-6 text-center">
        <Notice tone="bad">{failed?.message ?? "That game is not in the library"}</Notice>
        {failed?.running && <p className="max-w-sm text-sm text-dim">Save inside that game first. It closes when you continue.</p>}
        <div className="flex flex-wrap justify-center gap-2">
          {failed?.running && (
            <button className="btn btn-plain" onClick={() => prepare(true)}>
              Close it and play offline
            </button>
          )}
          {failed && !failed.running && (
            <button className="btn btn-plain" onClick={() => prepare(false)}>
              Try again
            </button>
          )}
          <Link to="/" className="btn btn-primary">
            Home
          </Link>
        </div>
      </main>
    );
  }

  return (
    <main className="fixed inset-0 flex flex-col bg-black">
      {bar && (
        <div className="relative z-10 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-b border-line bg-panel px-3 py-1.5">
          <div className="min-w-24 flex-1">
            <h1 className="truncate text-sm font-semibold">{game?.name ?? "Loading"}</h1>
            <p className="truncate text-xs text-dim">Offline play</p>
          </div>
          <div className="flex flex-wrap gap-1 sm:gap-1.5">
            <BarButton icon="stop" label={leaving === "saving" ? "Saving" : "Save & exit"} primary disabled={leaving === "saving"} onClick={() => void exit()} />
            <BarButton icon="pad" label="Controls" onClick={() => setControls("open")} />
            {canFullscreen && (
              <BarButton
                icon={fullscreen ? "shrink" : "expand"}
                label={fullscreen ? "Exit full screen" : "Full screen"}
                onClick={() => {
                  void (fullscreen ? leaveFullscreen() : enterFullscreen());
                  focusGame();
                }}
              />
            )}
            <BarButton
              icon="up"
              label="Hide bar"
              onClick={() => {
                setBar(false);
                focusGame();
              }}
            />
          </div>
        </div>
      )}
      {sync.conflict && (
        <div role="alert" className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-panel px-3 py-2 text-sm">
          <p className="min-w-48 flex-1">
            This game's save was changed somewhere else while you played here. Your progress here is not on the server yet.
          </p>
          <button className="btn btn-plain" onClick={keepCopy}>
            Download this save
          </button>
          <button className="btn btn-plain" title="The other save is kept as a backup" onClick={() => void sync.overwrite()}>
            Use this save instead
          </button>
        </div>
      )}
      {sync.problem && (
        <div role="alert" className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-panel px-3 py-2 text-sm text-bad">
          <p className="min-w-48 flex-1">Your latest save is not on the server yet: {sync.problem} Trying again.</p>
          <button className="btn btn-plain" onClick={keepCopy}>
            Download this save
          </button>
        </div>
      )}
      <div className="relative min-h-0 flex-1">
        <TouchLayer platform={game?.platform ?? "nds"} pad={touch} active={playing} editing={controls === "editing"} onEdited={() => { setControls(null); focusGame(); }}>
        {start && game ? (
          <iframe
            ref={frame}
            title={game.name}
            src={`/player/${game.platform === "3ds" ? "3ds" : "index"}.html`}
            allow="autoplay; fullscreen; gamepad; screen-wake-lock"
            className="size-full border-0"
            onLoad={(e) => {
              attachPads(e.currentTarget, { platform: game.platform, keyboard: false, own: null, profiles: () => pads.current, touch });
              player()?.start({
                platform: game.platform,
                // Another version of the ROM gets another name, so an old copy in the browser is not used.
                rom: `/api/games/${id}/rom/${game.crc32 ?? "game"}-${id}${CONSOLES[game.platform].extension}`,
                save: start.save,
                layout: launchOptions().layout,
                volume: portal.profile.preferences.volume,
                keys: portal.profile.preferences.keys,
                onStart: () => {
                  setPlaying(true);
                  focusGame();
                },
                onError: (message) =>
                  setFailed({ message: ERRORS[message] ?? `The game could not start: ${message}`, running: false }),
              });
            }}
          />
        ) : (
          <div role="status" className="grid size-full place-content-center justify-items-center gap-4 p-6 text-center">
            <img src="/favicon.svg" alt="" className="size-14 animate-pulse" />
            <p>Getting your save</p>
          </div>
        )}
        </TouchLayer>
        {!bar && (
          <button
            className="absolute top-0 left-1/2 -translate-x-1/2 rounded-b-xl bg-panel/85 px-4 py-1.5 text-xs text-ink hover:bg-panel"
            onClick={() => setBar(true)}
          >
            Show bar
          </button>
        )}
      </div>
      {controls === "open" && game && (
        <ControlsModal portal={portal} platform={game.platform} onClose={() => { setControls(null); window.setTimeout(focusGame); }} onEdit={() => setControls("editing")} />
      )}
      {leaving === "failed" && (
        <Modal title="Your latest save is not on the server" onClose={() => setLeaving(null)}>
          <p className="text-sm">
            {sync.conflict
              ? "It was changed somewhere else while you played here. If you leave now, the progress you made here is lost."
              : "The server could not store it. If you leave now, the progress since the last stored save is lost."}
          </p>
          <div className="mt-5 flex flex-wrap gap-2">
            {sync.conflict ? (
              <button
                className="btn btn-primary"
                title="The other save is kept as a backup"
                onClick={() => {
                  setLeaving("saving");
                  void sync.overwrite().then((ok) => (ok ? navigate("/") : setLeaving("failed")));
                }}
              >
                Use this save instead
              </button>
            ) : (
              <button className="btn btn-primary" onClick={() => void exit()}>
                Try again
              </button>
            )}
            <button className="btn btn-plain" onClick={keepCopy}>
              Download this save
            </button>
            <button className="btn btn-danger" onClick={() => navigate("/")}>
              Leave without saving
            </button>
          </div>
        </Modal>
      )}
    </main>
  );
}
