import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

export type Channel = "global" | "game" | "party";
export const CHANNELS: { id: Channel; label: string }[] = [
  { id: "global", label: "Global" },
  { id: "game", label: "In game" },
  { id: "party", label: "Party" },
];

export interface ChatMessage {
  id: number;
  channel: Channel;
  slug: string;
  username: string;
  game: string;
  text: string;
  at: string;
}

type PerChannel<T> = Record<Channel, T>;
const each = <T,>(value: T): PerChannel<T> => ({ global: value, game: value, party: value });

export interface Chat {
  messages: PerChannel<ChatMessage[]>;
  unread: PerChannel<number>;
  totalUnread: number;
  connected: boolean;
  problem: string | null;
  open: boolean;
  setOpen: (open: boolean) => void;
  channel: Channel;
  setChannel: (channel: Channel) => void;
  /** False if there is no connection to send over. */
  send: (text: string) => boolean;
}

/** One connection for the whole portal, so messages survive moving between pages. */
export function useChat(me: string | undefined): Chat {
  const [messages, setMessages] = useState(each<ChatMessage[]>([]));
  const [unread, setUnread] = useState(each(0));
  const [connected, setConnected] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [channel, setChannel] = useState<Channel>("global");
  const socket = useRef<WebSocket | null>(null);
  const reading = useRef<Channel | null>(null);

  // Before painting, so the channel being opened never flashes its old count.
  useLayoutEffect(() => {
    reading.current = open ? channel : null;
    if (open) setUnread((old) => ({ ...old, [channel]: 0 }));
    setProblem(null);
  }, [open, channel]);

  useEffect(() => {
    if (!me) return;
    let retry: number | undefined;
    let closed = false;
    const connect = () => {
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/chat`);
      socket.current = ws;
      ws.onopen = () => setConnected(true);
      ws.onmessage = (e) => {
        if (closed) return;
        const data = JSON.parse(e.data) as { channel?: Channel; history?: ChatMessage[]; message?: ChatMessage; error?: string };
        if (data.error) setProblem(data.error);
        if (data.channel && data.history) {
          const { channel: which, history } = data;
          setMessages((old) => ({ ...old, [which]: history }));
          if (history.length === 0) setUnread((old) => ({ ...old, [which]: 0 }));
        }
        if (data.message) {
          const message = data.message;
          setMessages((old) => ({ ...old, [message.channel]: [...old[message.channel].slice(-199), message] }));
          if (message.slug === me) setProblem(null);
          else if (reading.current !== message.channel) {
            setUnread((old) => ({ ...old, [message.channel]: old[message.channel] + 1 }));
          }
        }
      };
      ws.onclose = () => {
        if (closed) return;
        setConnected(false);
        retry = window.setTimeout(connect, 3000);
      };
    };
    connect();
    return () => {
      closed = true;
      window.clearTimeout(retry);
      socket.current?.close();
      setMessages(each<ChatMessage[]>([]));
      setUnread(each(0));
      setConnected(false);
      setOpen(false);
      setChannel("global");
    };
  }, [me]);

  const send = useCallback(
    (text: string) => {
      if (socket.current?.readyState !== WebSocket.OPEN) return false;
      socket.current.send(JSON.stringify({ channel, text }));
      return true;
    },
    [channel],
  );
  const totalUnread = unread.global + unread.game + unread.party;
  return { messages, unread, totalUnread, connected, problem, open, setOpen, channel, setChannel, send };
}
