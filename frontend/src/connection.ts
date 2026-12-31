import { useEffect, useRef, useState, type RefObject } from "react";
import { routeOf, type Route } from "./peer";

/** good: through the portal. The others say what they are. */
export type Connection = "connecting" | "good" | "direct" | "relayed" | "slow" | "reconnecting";

const EVERY = 5000;
const EVERY_ROUTE = 1500;
const PATIENCE = 4000;
const SLOW = 180; // milliseconds there and back
const STUCK = 20_000;
/** How long WebRTC may take to get through at first, and to come back after it did. */
const FIRST = 15_000;
const AGAIN = 25_000;

interface Options {
  /** The game runs, so there should be a stream. */
  running: boolean;
  /** The server has this player's stream open. With WebRTC, that is only the signaling. */
  streaming: boolean;
  /** Live updates from the portal arrive. */
  live: boolean;
  /** The stream comes over WebRTC. */
  webrtc: boolean;
  frame: RefObject<HTMLIFrameElement | null>;
  /** Changes with every page that the frame shows. */
  page: string;
  /** Opens the stream's page again. Selkies reconnects by itself, so this is only for when it does not manage to. */
  reload: () => void;
  /** WebRTC does not get through, so the portal should carry the stream. */
  fallBack: () => void;
}

/** How the stream is doing. */
export function useConnection({ running, streaming, live, webrtc, frame, page, reload, fallBack }: Options): { state: Connection; delay: number | null } {
  const [delay, setDelay] = useState<number | null>(null);
  const [reachable, setReachable] = useState(true);
  const [seen, setSeen] = useState(false);
  const [route, setRoute] = useState<Route | null>(null);
  const act = useRef({ reload, fallBack });
  act.current = { reload, fallBack };

  useEffect(() => {
    if (!running) return;
    let last: number[] = [];
    let gone = false;
    const look = async () => {
      if (document.hidden) return;
      const from = performance.now();
      try {
        const response = await fetch("/healthz", { cache: "no-store", signal: AbortSignal.timeout(PATIENCE) });
        if (!response.ok) throw new Error();
        last = [...last, performance.now() - from].slice(-5);
        if (gone) return;
        setDelay(Math.round([...last].sort((a, b) => a - b)[last.length >> 1]));
        setReachable(true);
      } catch {
        if (!gone) setReachable(false);
      }
    };
    void look();
    const timer = window.setInterval(() => void look(), EVERY);
    const online = () => void look();
    const offline = () => setReachable(false);
    window.addEventListener("online", online);
    window.addEventListener("offline", offline);
    return () => {
      gone = true;
      window.clearInterval(timer);
      window.removeEventListener("online", online);
      window.removeEventListener("offline", offline);
    };
  }, [running]);

  useEffect(() => {
    setRoute(null);
    if (!running || !webrtc) return;
    let gone = false;
    const timer = window.setInterval(async () => {
      if (document.hidden) return;
      const now = await routeOf(frame.current);
      if (!gone) setRoute((old) => (old?.relayed === now?.relayed && old?.delay === now?.delay ? old : now));
    }, EVERY_ROUTE);
    return () => {
      gone = true;
      window.clearInterval(timer);
    };
  }, [running, webrtc, page, frame]);

  const ready = reachable && live;
  // A WebRTC stream goes on while the portal is away.
  const flows = webrtc ? route !== null : streaming && ready;
  useEffect(() => {
    if (flows) setSeen(true);
  }, [flows]);

  useEffect(() => {
    // Without HTTPS there is never a stream, and the page says so.
    if (!running || streaming || !ready || !window.isSecureContext) return;
    const timer = window.setInterval(() => !document.hidden && act.current.reload(), STUCK);
    return () => window.clearInterval(timer);
  }, [running, streaming, ready]);

  useEffect(() => {
    if (!running || !webrtc || flows || !streaming || !ready) return;
    const timer = window.setInterval(() => !document.hidden && act.current.fallBack(), seen ? AGAIN : FIRST);
    return () => window.clearInterval(timer);
  }, [running, webrtc, flows, streaming, ready, seen, page]);

  const measured = webrtc ? (route?.delay ?? null) : delay;
  const way: Connection = !webrtc ? "good" : route?.relayed ? "relayed" : "direct";
  const state = flows ? (measured !== null && measured > SLOW ? "slow" : way) : seen || !ready ? "reconnecting" : "connecting";
  return { state, delay: measured };
}
