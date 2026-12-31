import { useCallback, useEffect, useRef, useState } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { api, ApiError, messageOf, rememberCovers, setSignedOutHandler, useLive, type Game, type Live, type Me, type Platform } from "./api";
import { useChat, type Chat } from "./chat";
import { enterFullscreen, leaveFullscreen } from "./fullscreen";
import { launchOptions } from "./launch";
import { askFor } from "./offline";
import { NO_PROFILE, type Profile } from "./profile";
import Backdrop from "./components/Backdrop";
import Header from "./components/Header";
import Admin from "./pages/Admin";
import Dashboard from "./pages/Dashboard";
import Login from "./pages/Login";
import OfflinePage from "./pages/Offline";
import SessionPage from "./pages/Session";

export interface Library {
  games: Game[];
  last_sync: string | null;
  /** DS BIOS files are installed, which DS Download Play needs. */
  bios_ready: boolean;
  /** A community server for internet play is configured. */
  online_ready: boolean;
  /** RomM's own player, with {id} for the game. Null if RomM's web address is not set. */
  romm_play: Record<Platform, string> | null;
}

export interface Portal {
  me: Me;
  profile: Profile;
  setProfile: (profile: Profile) => void;
  live: Live | null;
  connected: boolean;
  library: Library | null;
  libraryError: string | null;
  reloadLibrary: () => Promise<void>;
  chat: Chat;
  /**
   * Start a game and go to the player, in the party of `join` if given. `save` is one of the
   * player's own, or the one used last. `relay` sends the stream
   * through the TURN server. Throws with a readable message.
   */
  play: (gameId: number, join?: string, save?: string | null, relay?: boolean) => Promise<void>;
  /** See a player's game without playing. Ends the own game. */
  watch: (slug: string, relay?: boolean) => Promise<void>;
  /** Play in this browser instead of on the server. Ends the game running there. */
  playOffline: (gameId: number, save?: string | null) => void;
  signOut: () => Promise<void>;
}

export default function App() {
  // undefined while we find out, null when signed out
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [profile, setProfile] = useState<Profile>(NO_PROFILE);
  const [startError, setStartError] = useState<string | null>(null);
  const [library, setLibrary] = useState<Library | null>(null);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  const { live, connected } = useLive(Boolean(me));
  const chat = useChat(me?.slug);
  const navigate = useNavigate();

  // Full screen is for the game only.
  const { pathname } = useLocation();
  const inGame = pathname === "/session" || pathname.startsWith("/offline/");
  useEffect(() => {
    if (!inGame) void leaveFullscreen();
  }, [inGame]);

  const check = useCallback(() => {
    setStartError(null);
    api<Me>("/auth/me")
      .then(setMe)
      .catch((e) => (e instanceof ApiError && e.status === 401 ? setMe(null) : setStartError(messageOf(e))));
  }, []);

  useEffect(() => {
    setSignedOutHandler(() => setMe(null));
    check();
  }, [check]);

  const reloadLibrary = useCallback(async () => {
    try {
      const found = await api<Library>("/games");
      rememberCovers(found.games);
      setLibrary(found);
      setLibraryError(null);
    } catch (e) {
      setLibraryError(messageOf(e));
    }
  }, []);

  useEffect(() => {
    setProfile(NO_PROFILE);
    // Without it, everything works as for a player who has not set anything.
    if (me) api<Profile>("/profile").then(setProfile, () => {});
  }, [me]);

  useEffect(() => {
    if (me) void reloadLibrary();
    else setLibrary(null);
  }, [me, reloadLibrary]);

  // New games or checksums. The first number only says where counting starts.
  const seen = useRef<number | null>(null);
  useEffect(() => {
    if (live === null) return;
    if (seen.current !== null && seen.current !== live.library) void reloadLibrary();
    seen.current = live.library;
  }, [live, reloadLibrary]);

  if (startError) {
    return (
      <main className="grid min-h-dvh place-content-center gap-4 p-6 text-center">
        <p>{startError}</p>
        <button className="btn btn-plain" onClick={check}>
          Try again
        </button>
      </main>
    );
  }
  if (me === undefined) return <main className="grid min-h-dvh place-content-center text-dim">Loading</main>;
  if (me === null) {
    return (
      <>
        <Backdrop />
        <Login onSignedIn={setMe} />
      </>
    );
  }

  const portal: Portal = {
    me,
    profile,
    setProfile,
    live,
    connected,
    library,
    libraryError,
    reloadLibrary,
    chat,
    play: async (gameId, join, save, relay = false) => {
      const entered = profile.preferences.fullscreen ? enterFullscreen() : Promise.resolve(false); // before anything slow, while the click still counts
      const { remotes, ...options } = launchOptions();
      try {
        await api("/sessions/play", "POST", { game_id: gameId, join, save, relay, ...options, remote: remotes[gameId] ?? null });
      } catch (e) {
        if (await entered) void leaveFullscreen();
        throw e;
      }
      if (join) chat.setChannel("party");
      navigate("/session");
    },
    watch: async (slug, relay = false) => {
      const entered = profile.preferences.fullscreen ? enterFullscreen() : Promise.resolve(false);
      try {
        await api("/sessions/watch", "POST", { player: slug, relay });
      } catch (e) {
        if (await entered) void leaveFullscreen();
        throw e;
      }
      chat.setChannel("party");
      navigate("/session");
    },
    playOffline: (gameId, save = null) => {
      if (profile.preferences.fullscreen) void enterFullscreen();
      askFor(save);
      navigate(`/offline/${gameId}`);
    },
    signOut: async () => {
      await api("/auth/logout", "POST");
      setMe(null);
      navigate("/");
    },
  };

  return (
    <>
      {!inGame && (
        <>
          <Backdrop />
          {/* Outside the pages, so that it stays when the page changes. */}
          <Header portal={portal} />
        </>
      )}
      <Routes>
        <Route path="/" element={<Dashboard portal={portal} />} />
        <Route path="/session" element={<SessionPage portal={portal} />} />
        <Route path="/offline/:id" element={<OfflinePage portal={portal} />} />
        <Route path="/admin" element={me.is_admin ? <Admin portal={portal} /> : <Navigate to="/" replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  );
}
