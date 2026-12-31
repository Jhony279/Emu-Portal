import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, CONSOLES, isOtherVersion, versionOf } from "../api";
import type { Portal } from "../App";
import BarButton from "../components/BarButton";
import ChatPanel from "../components/ChatPanel";
import ConnectionStatus from "../components/ConnectionStatus";
import GameGrid from "../components/GameGrid";
import MultiplayerHelp from "../components/MultiplayerHelp";
import { partyOf } from "../components/Party";
import RoomPanel, { SwapRequests } from "../components/RoomPanel";
import ControlsModal from "../components/ControlsModal";
import TouchLayer from "../components/TouchLayer";
import InactiveWarning from "../components/InactiveWarning";
import { useActivity } from "../activity";
import { useConnection } from "../connection";
import { attachPads } from "../pad";
import { setTransport } from "../peer";
import { spectatorsOf } from "../room";
import { TouchPad } from "../touch";
import { takePicture, takePictureNow } from "../picture";
import { canFullscreen, enterFullscreen, leaveFullscreen, useFullscreen } from "../fullscreen";
import { Modal, Notice, Unread, useAction } from "../components/ui";

/** For games that end without this page, such as idle ones. */
const PICTURE_EVERY = 60_000;

export default function SessionPage({ portal }: { portal: Portal }) {
  const { me, live, library, chat } = portal;
  const [bar, setBar] = useState(true);
  const fullscreen = useFullscreen();
  const [open, setOpen] = useState<"switch" | "help" | "disc" | "controls" | null>(null);
  const { busy, error, run, clearError } = useAction();
  const frame = useRef<HTMLIFrameElement>(null);
  const navigate = useNavigate();
  const [touch] = useState(() => new TouchPad());
  const [editing, setEditing] = useState(false);
  const pads = useRef(portal.profile.preferences.pads);
  pads.current = portal.profile.preferences.pads;

  const mine = live?.sessions.find((s) => s.slug === me.slug);
  const running = mine?.status === "running";
  const party = partyOf(portal, mine);
  // Unknown games keep the help: they may well have multiplayer.
  const gameOf = (id: number | null | undefined) => library?.games.find((g) => g.id === id);
  const game = gameOf(mine?.game_id);
  const solo = game?.players === 1;
  // Same game, different ROM: consoles find each other but fall out of sync.
  const mismatched = live?.sessions.filter((s) => !mine?.spectator && !s.spectator && s.slug !== me.slug && s.status === "running" && isOtherVersion(gameOf(s.game_id), game)) ?? [];
  const friends = party.map((s) => s.username);
  const names = friends.join(", ");
  const withFriends = { connecting: `Connecting to ${names}`, connected: `Connected to ${names}`, manual: `With ${names}, not connected yet. See Players and help.` };
  const spectator = mine?.spectator === true;
  const host = spectator ? party.find((s) => s.slug === mine?.host) : mine?.guest ? party.find((s) => s.is_host) : undefined;
  const watching = spectatorsOf(live, mine?.party).length;
  const together = mine && CONSOLES[mine.platform].together;
  const shares = together === "shared" && mine?.guest === true;
  const [opened, setOpened] = useState(0);
  const webrtc = mine?.transport === "webrtc";
  // Without the address, Selkies would take a friend for the host. Which controller they hold is told by
  // proxy.py and can change while the page stays. Over WebRTC it cannot, so the page is opened again.
  const seat = !shares ? (spectator ? "#shared" : "") : !webrtc ? "#player2" : spectator ? "#shared" : `#player${mine.slot}`;
  // A new container means a new stream.
  const page = `${mine?.started_at}/${opened}/${mine?.transport}/${webrtc && mine?.relay}/${seat}`;
  const { state, delay } = useConnection({
    running,
    streaming: mine?.connected === true,
    live: portal.connected,
    webrtc,
    frame,
    page,
    reload: () => setOpened((n) => n + 1),
    fallBack: () => void api("/sessions/fallback", "POST").catch(() => {}), // tried again if it stays away
  });
  const watchInput = useActivity(running && !spectator, mine?.closes_in != null, frame);
  // Before the frame's page runs.
  useLayoutEffect(() => {
    if (running && mine) setTransport(me.slug, mine.transport);
  }, [running, page]);

  useEffect(() => {
    document.title = mine ? `${mine.game_name} - Emu-Portal` : "Emu-Portal";
    return () => {
      document.title = "Emu-Portal";
    };
  }, [mine?.game_name]);

  // The picture of the save, to recognise it by the next time.
  const pictured = running && mine?.save && mine.game_id !== null ? `${mine.game_id}/${mine.save}` : null;
  const target = useRef(pictured);
  target.current = pictured;
  const picture = useCallback(async () => {
    const [id, save] = target.current?.split("/") ?? [];
    if (save) await takePicture(frame.current, Number(id), save);
  }, []);
  useEffect(() => {
    if (!pictured) return;
    const timer = window.setInterval(() => !document.hidden && void picture(), PICTURE_EVERY);
    return () => window.clearInterval(timer);
  }, [pictured, picture]);
  // Leaving for another page while the game goes on.
  useLayoutEffect(
    () => () => {
      const [id, save] = target.current?.split("/") ?? [];
      if (save) takePictureNow(frame.current, Number(id), save);
    },
    [],
  );

  const focusGame = () => frame.current?.focus();
  const close = () => {
    setOpen(null);
    window.setTimeout(focusGame);
  };
  const closeChat = () => {
    chat.setOpen(false);
    focusGame();
  };
  const stop = async () => {
    const stopped = await run("stop", async () => {
      await picture();
      await api("/sessions/stop", "POST");
    });
    if (stopped) navigate("/");
  };

  if (!live) return <main className="grid min-h-dvh place-content-center text-dim">Loading</main>;
  if (!mine) {
    return (
      <main className="grid min-h-dvh place-content-center gap-4 p-6 text-center">
        {live.error ? <Notice tone="bad">{live.error}</Notice> : <p>You have no game running. Your saves are kept.</p>}
        <Link to="/" className="btn btn-primary">
          Choose a game
        </Link>
      </main>
    );
  }

  return (
    <main className="fixed inset-0 flex flex-col bg-black">
      {bar && (
        <div className="relative z-10 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-b border-line bg-panel px-3 py-1.5">
          <div className="min-w-24 flex-1">
            <h1 className="truncate text-sm font-semibold">{mine.game_name}</h1>
            <p className="flex items-center gap-2 text-xs text-dim">
              <span className="truncate">
              {spectator
                ? `Watching ${host?.username ?? "a friend"}`
                : host && together !== "link"
                ? `On ${host.username}'s console${shares ? `, player ${mine.slot}` : ""}`
                : !friends.length
                  ? "Playing alone"
                  : mine.link
                    ? withFriends[mine.link]
                    : `With ${names}`}
              {watching > (spectator ? 1 : 0) && `, ${watching} watching`}
              </span>
              {running && <ConnectionStatus state={state} delay={delay} />}
            </p>
          </div>
          <div className="flex flex-wrap gap-1 sm:gap-1.5">
            {(!solo || spectator || watching > 0) && <BarButton icon="people" label="Players and help" onClick={() => setOpen("help")} />}
            <BarButton
              icon="chat"
              label="Chat"
              count={chat.totalUnread}
              aria-expanded={chat.open}
              onClick={() => (chat.open ? closeChat() : chat.setOpen(true))}
            />
            {mine.discs > 1 && !mine.guest && <BarButton icon="disc" label={`Change disc (${mine.disc} of ${mine.discs} is in)`} onClick={() => setOpen("disc")} />}
            {!spectator && <BarButton icon="pad" label="Controls" onClick={() => setOpen("controls")} />}
            <BarButton icon="swap" label="Switch game" onClick={() => setOpen("switch")} />
            <BarButton icon="home" label="Home" onClick={() => navigate("/")} />
            <BarButton
              icon="stop"
              label={mine.status === "stopping" ? "Stopping" : spectator ? "Stop watching" : mine.guest && together !== "link" ? "Leave game" : "Stop & save"}
              primary
              disabled={busy !== null || mine.status === "stopping"}
              onClick={() => void stop()}
            />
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
                chat.setOpen(false);
                focusGame();
              }}
            />
          </div>
        </div>
      )}
      {mine.closes_in !== null && <InactiveWarning mine={mine} />}
      <SwapRequests portal={portal} mine={mine} />
      {mine.host_left && (
        <div role="alert" className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-panel px-3 py-2 text-sm">
          <p className="min-w-48 flex-1">The host has left. You can play on alone{together === "link" ? ", and your save is kept." : ", but nothing here is saved."}</p>
          <button
            className="btn btn-plain"
            title={together === "link" ? "Starts it again, so that friends can join you. Save first." : "Starts this game with your own save"}
            disabled={busy !== null || mine.status === "stopping" || Boolean(live.blocked)}
            onClick={() => void run("own", () => api("/sessions/party", "POST", { join: null }))}
          >
            Start my own game
          </button>
        </div>
      )}
      {mismatched.map((s) => (
        <div key={s.slug} role="status" className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-panel px-3 py-2 text-sm">
          <p className="min-w-48 flex-1">
            {s.username} is playing another version of this game ({versionOf(gameOf(s.game_id)) || s.game_name}). Yours is{" "}
            {versionOf(game) || mine.game_name}. Playing together may fail.
          </p>
          <button
            className="btn btn-plain"
            title="Save inside your game first"
            disabled={busy !== null || mine.status === "stopping" || Boolean(live.blocked)}
            onClick={() => s.game_id !== null && void run(`play-${s.game_id}`, () => portal.play(s.game_id!, s.slug, undefined, mine.relay))}
          >
            Save first, then switch to {s.username}'s
          </button>
        </div>
      ))}
      {error && (
        <button className="bg-panel px-4 py-2 text-left text-sm text-bad" onClick={clearError}>
          <span role="alert">{error}</span> (click to dismiss)
        </button>
      )}
      <div className="flex min-h-0 flex-1 flex-col sm:flex-row">
        <div className="relative min-h-0 min-w-0 flex-1">
          <TouchLayer platform={mine.platform} pad={touch} active={running && !spectator} editing={editing} onEdited={() => { setEditing(false); focusGame(); }}>
          {running ? (
            <iframe
              ref={frame}
              key={page}
              title={mine.game_name}
              src={`/play/${encodeURIComponent(me.slug)}/${seat}`}
              allow="autoplay; fullscreen; gamepad; microphone; clipboard-read; clipboard-write; keyboard-map"
              className="size-full border-0"
              onLoad={(e) => {
                watchInput(e.currentTarget.contentWindow); // before attachPads, which keeps some keys to itself
                attachPads(e.currentTarget, {
                  platform: mine.platform,
                  keyboard: shares || mine.platform === "3ds" || mine.platform === "wii",
                  own: portal.profile.preferences.keys,
                  profiles: () => pads.current,
                  touch,
                });
                focusGame();
              }}
            />
          ) : (
            <div role="status" className="grid size-full place-content-center justify-items-center gap-4 p-6 text-center">
              <img src="/favicon.svg" alt="" className="size-14 animate-pulse" />
              <p>{mine.detail || "Starting"}</p>
            </div>
          )}
          </TouchLayer>
          {!window.isSecureContext && running && (
            <p className="absolute inset-x-0 bottom-0 bg-panel px-4 py-2 text-center text-sm text-bad">
              The stream needs HTTPS. Open Emu-Portal through its https:// address.
            </p>
          )}
          {!bar && (
            <button
              className="absolute top-0 left-1/2 -translate-x-1/2 rounded-b-xl bg-panel/85 px-4 py-1.5 text-xs text-ink hover:bg-panel"
              onClick={() => setBar(true)}
            >
              Show bar
              <Unread count={chat.totalUnread} />
            </button>
          )}
        </div>
        {chat.open && (
          <ChatPanel
            portal={portal}
            onClose={closeChat}
            className="h-64 shrink-0 border-line max-sm:border-t sm:h-auto sm:w-80 sm:border-l"
          />
        )}
      </div>

      {open === "help" && (
        <Modal title="Players and help" onClose={close}>
          <div className="space-y-6">
            <RoomPanel portal={portal} mine={mine} onLeave={close} />
            {!spectator && <MultiplayerHelp portal={portal} mine={mine} party={party} />}
          </div>
        </Modal>
      )}
      {open === "controls" && (
        <ControlsModal portal={portal} platform={mine.platform} onClose={close} onEdit={() => { setOpen(null); setEditing(true); }} />
      )}
      {open === "disc" && (
        <Modal title="Change disc" onClose={close}>
          <p className="text-sm text-dim">Choose the disc that the game asks for. It takes about two seconds until it is in.</p>
          <div className="mt-4 flex flex-wrap gap-2">
            {Array.from({ length: mine.discs }, (_, i) => i + 1).map((disc) => (
              <button
                key={disc}
                type="button"
                className={`btn ${disc === mine.disc ? "btn-primary" : "btn-plain"}`}
                aria-pressed={disc === mine.disc}
                disabled={busy !== null || !running}
                onClick={() =>
                  void run("disc", async () => {
                    await api("/sessions/disc", "POST", { disc });
                    close();
                  })
                }
              >
                Disc {disc}
              </button>
            ))}
          </div>
          {error && <p role="alert" className="mt-4 text-sm text-bad">{error}</p>}
        </Modal>
      )}
      {open === "switch" && (
        <Modal title="Switch game" onClose={close} wide>
          <p className="mb-4 text-sm text-dim">Save inside your current game first. It closes when you pick another.</p>
          {library && (
            <GameGrid
              library={library}
              busy={busy}
              blocked={live.blocked}
              running={spectator ? undefined : mine.game_name}
              currentId={mine.game_id}
              prefs={portal.profile.preferences}
              portal={portal}
              onPlay={(g, save, relay) =>
                void run(`play-${g.id}`, async () => {
                  await picture();
                  await portal.play(g.id, undefined, save, relay);
                  close();
                })
              }
              onOffline={(g, save) => portal.playOffline(g.id, save)}
            />
          )}
          {error && <p role="alert" className="mt-4 text-sm text-bad">{error}</p>}
        </Modal>
      )}
    </main>
  );
}
