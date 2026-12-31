/**
 * WebRTC streams, which reach the browser without passing through the portal.
 *
 * The stream's page is Selkies', on this same site, so it can be asked how it is connected.
 */
export type Transport = "webrtc" | "websockets";
export interface Route {
  /** The TURN server carries the stream, because a network blocks the direct way. */
  relayed: boolean;
  /** Milliseconds there and back. */
  delay: number | null;
}

interface StreamPage {
  selkiesCollectTransportDiagnostics?: () => Promise<{
    webrtc?: {
      connection_state?: string;
      rtt_ms?: number | null;
      local_candidate_type?: string | null;
      remote_candidate_type?: string | null;
    } | null;
  }>;
}

/** How the stream gets here, or null while it does not. */
export async function routeOf(frame: HTMLIFrameElement | null): Promise<Route | null> {
  try {
    const page = frame?.contentWindow as (Window & StreamPage) | null | undefined;
    const rtc = (await page?.selkiesCollectTransportDiagnostics?.())?.webrtc;
    if (rtc?.connection_state !== "connected") return null;
    return {
      relayed: rtc.local_candidate_type === "relay" || rtc.remote_candidate_type === "relay",
      delay: typeof rtc.rtt_ms === "number" ? Math.round(rtc.rtt_ms) : null,
    };
  } catch {
    return null; // the page is being replaced
  }
}

/** Selkies' page starts with the transport it used last. This tells it the one its server uses now. */
export function setTransport(slug: string, transport: Transport): void {
  const page = `${window.location.origin}/play/${slug}/`.replace(/[^a-zA-Z0-9._-]/g, "_");
  try {
    localStorage.setItem(`${page}_stream_mode`, transport);
  } catch {
    // The page then finds out by itself, a little later.
  }
}
