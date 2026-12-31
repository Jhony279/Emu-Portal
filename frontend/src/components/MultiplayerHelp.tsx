import { api, CONSOLES, type Remote, type Session } from "../api";
import type { Portal } from "../App";
import { keysText } from "../profile";
import Party from "./Party";
import { useAction } from "./ui";

/** Friends hold their Wii Remotes the way the host has chosen. */
const KeysHelp = ({ portal, mine, remote = mine.remote }: { portal: Portal; mine: Session; remote?: Remote | null }) => (
  <p className="text-dim">Keys: {keysText(mine.platform, portal.profile.preferences.keys, remote ?? undefined)}. Gamepads work too.</p>
);

/** GBA consoles connect as they start, and the rest happens in the game. */
function LinkHelp({ portal, mine, party }: { portal: Portal; mine: Session; party: Session[] }) {
  const host = party.find((s) => s.is_host);
  return (
    <div className="space-y-4 text-sm leading-relaxed">
      <Party portal={portal} mine={mine} />
      <section>
        <h3 className="mb-1 font-semibold text-touch">
          {mine.guest ? (host ? `1. You are connected to ${host.username}` : "The host has left") : "1. Friends join you"}
        </h3>
        <p>
          {mine.guest
            ? host
              ? "There is nothing to set up. The link cable or wireless adapter is plugged in."
              : "You can play on alone. Choose Start my own game above the picture to let friends join you."
            : "Friends choose Join game under Playing now on their home page. Their consoles connect by themselves."}
        </p>
      </section>
      <section>
        <h3 className="mb-1 font-semibold text-touch">2. Play together in the game</h3>
        <p>
          Open the game's link or wireless menu. In Pokémon, that is the counter upstairs in a Pokémon Center. Let one player go
          first and wait there, then the others follow: entering at the same moment can fail.
        </p>
        <p className="mt-2">Everyone plays their own game with their own save, so save before you stop.</p>
      </section>
      <KeysHelp portal={portal} mine={mine} />
    </div>
  );
}

/** For games that only count the controllers when they start. */
function ResetConsole() {
  const { busy, error, run } = useAction();
  return (
    <section>
      <h3 className="mb-1 font-semibold text-touch">The game does not see a friend's controller?</h3>
      <p>Some games only look for controllers when they start. Reset the console while your friends stay here. Save in the game first.</p>
      <button type="button" className="btn btn-plain mt-2" disabled={busy !== null} onClick={() => void run("reset", () => api("/sessions/reset", "POST"))}>
        Reset console
      </button>
      {error && <p role="alert" className="mt-2 text-bad">{error}</p>}
    </section>
  );
}

/** Friends play on the host's console, so this only explains who is who and whose save counts. */
function HostHelp({ portal, mine, party }: { portal: Portal; mine: Session; party: Session[] }) {
  const host = party.find((s) => s.is_host);
  return (
    <div className="space-y-4 text-sm leading-relaxed">
      <Party portal={portal} mine={mine} />
      {mine.guest ? (
        <section>
          <h3 className="mb-1 font-semibold text-touch">{host ? `You play on ${host.username}'s console` : "The host has left"}</h3>
          <p>
            {host
              ? "You are connected already, and your buttons control the next free player. Choose the multiplayer mode in the game."
              : "You can play on alone, but nothing here is saved."}
          </p>
          <p className="mt-2">Only the host's save is used and written. Yours stays as it was.</p>
        </section>
      ) : (
        <section>
          <h3 className="mb-1 font-semibold text-touch">You host</h3>
          <ol className="list-decimal space-y-1 pl-5">
            <li>Friends choose <b>Join game</b> under Playing now on their home page. They can join at any time.</li>
            <li>They connect by themselves, and their controller is plugged in as the next player. Until then the game only sees yours.</li>
            <li>Choose the multiplayer mode in the game.</li>
          </ol>
          <p className="mt-2">Your save is the one that counts. When you stop, the game ends for everyone, so save first.</p>
        </section>
      )}
      {!mine.guest && CONSOLES[mine.platform].together === "shared" && party.length > 0 && <ResetConsole />}
      <KeysHelp portal={portal} mine={mine} remote={(mine.guest ? host : mine)?.remote} />
    </div>
  );
}

/** The portal connects DS and 3DS consoles by itself. If that does not work, this shows the steps in the emulator's menu. */
export default function MultiplayerHelp({ portal, mine, party }: { portal: Portal; mine: Session; party: Session[] }) {
  const { together } = CONSOLES[mine.platform];
  if (together === "link") return <LinkHelp portal={portal} mine={mine} party={party} />;
  if (together !== "lan") return <HostHelp portal={portal} mine={mine} party={party} />;
  const ds = mine.platform === "nds";
  const host = party.find((s) => s.is_host);
  const manual = mine.link === "manual";
  const hosting = !host || host.slug === mine.slug;
  return (
    <div className="space-y-4 text-sm leading-relaxed">
      <Party portal={portal} mine={mine} />
      {!manual && (
        <section>
          <h3 className="mb-1 font-semibold text-touch">
            {party.length === 0 ? "1. Friends join you" : mine.link === "connected" ? "1. Your consoles are connected" : "1. Connecting your consoles"}
          </h3>
          <p role="status">
            {party.length === 0
              ? "Friends choose Join game under Playing now on their home page. Your consoles then connect by themselves."
              : mine.link === "connected"
                ? "There is nothing to set up. Carry on in the game."
                : "This takes a few seconds. The picture may stop for a moment."}
          </p>
        </section>
      )}
      {manual && !ds && (
        <section>
          <h3 className="mb-1 font-semibold text-touch">{hosting ? "1. You host: enter your room" : `1. Connect to ${host.username}`}</h3>
          <p className="mb-2">The consoles did not connect by themselves, so do it in Azahar.</p>
          <ol className="list-decimal space-y-1 pl-5">
            <li>
              Click the game and press <b>Esc</b> to see Azahar's menus.
            </li>
            <li>
              Choose <b>Multiplayer</b>, <b>Direct Connect to Room</b>.
            </li>
            <li>
              Enter <b>{hosting ? "127.0.0.1" : `emu-portal-user-${host.slug}`}</b> as the server address, keep the port 24872, and press{" "}
              <b>Connect</b>.
            </li>
            <li>
              Close the room window, then press <b>F11</b> for full screen.
            </li>
          </ol>
        </section>
      )}
      {manual && ds && <section>
        <h3 className="mb-1 font-semibold text-touch">
          {hosting ? "1. You host: open the link" : `1. Connect to ${host.username}`}
        </h3>
        <p className="mb-2">The consoles did not connect by themselves, so do it in melonDS.</p>
        {hosting ? (
          <ol className="list-decimal space-y-1 pl-5">
            <li>
              In the melonDS menu, choose <b>System</b>, <b>Multiplayer</b>, <b>Host LAN game</b>, then confirm.
            </li>
            <li>Tell your friends you are ready. They appear in the LAN window as they connect.</li>
          </ol>
        ) : (
          <ol className="list-decimal space-y-1 pl-5">
            <li>Wait until {host.username} has opened a LAN game.</li>
            <li>
              In the melonDS menu, choose <b>System</b>, <b>Multiplayer</b>, <b>Join LAN game</b>.
            </li>
            <li>
              Select <b>{host.username}'s game</b> and press <b>Connect</b>.
            </li>
          </ol>
        )}
        <p className="mt-2 rounded-md bg-raised px-3 py-2">
          Keep the LAN window open: closing it disconnects you. Drag it aside and click the game to carry on.
        </p>
      </section>}
      <section>
        <h3 className="mb-1 font-semibold text-touch">2. Play together in the game</h3>
        {!ds && (
          <p>
            Open the game's <b>local</b> multiplayer menu (Local Play, Local Wireless). One player creates a group and the others join
            it. The online modes that used Nintendo's servers do not work.
          </p>
        )}
        {ds && <p>
          <b>Multi-Card Play:</b> everyone runs the same game. Open its wireless or multiplayer menu. One player creates a
          group and the others join it.
        </p>}
        {ds && <p className="mt-2">
          <b>DS Download Play:</b> the host picks single-card or download play in the game. The others need the DS menu, so an
          admin has to install the BIOS files. In melonDS, choose <b>File</b>, <b>Boot firmware</b>, then DS Download Play.
        </p>}
      </section>
      <p className="text-dim">
        {manual
          ? "If the host leaves, the link ends for everyone. The next player listed as host here opens a new one and the others join it."
          : "If the host leaves, the others are connected to each other again. Then open the game's multiplayer menu again."}
      </p>
      {!ds && <KeysHelp portal={portal} mine={mine} />}
    </div>
  );
}
