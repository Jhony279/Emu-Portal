import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Portal } from "../App";
import { personOf } from "../api";
import { CHANNELS, type Channel } from "../chat";
import Avatar from "./Avatar";
import Pill from "./Pill";
import Party from "./Party";
import { Unread } from "./ui";

const EMPTY: Record<Channel, string> = {
  global: "Everyone who is signed in can read this.",
  game: "Everyone playing the same game as you can read this.",
  party: "Only your party can read this.",
};

export default function ChatPanel({ portal, onClose, className }: { portal: Portal; onClose: () => void; className: string }) {
  const { chat, me, live } = portal;
  const { channel } = chat;
  const mine = live?.sessions.find((s) => s.slug === me.slug);
  const usable = channel === "global" || mine !== undefined;
  const messages = chat.messages[channel];
  const [text, setText] = useState("");
  const list = useRef<HTMLOListElement>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current?.focus(), []);
  useEffect(() => {
    list.current?.scrollTo(0, list.current.scrollHeight);
  }, [messages, channel]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (text.trim() && chat.send(text)) setText("");
  };
  return (
    <aside aria-label="Chat" className={`flex flex-col bg-panel ${className}`} onKeyDown={(e) => e.key === "Escape" && onClose()}>
      <header className="flex items-center justify-between border-b border-line pr-1">
        <div role="group" aria-label="Chat channel" className="relative isolate flex">
          <Pill active={channel} className="border-b-2 border-touch" />
          {CHANNELS.map((c) => (
            <button
              key={c.id}
              aria-pressed={channel === c.id}
              className={`min-h-10 px-2.5 text-sm font-medium whitespace-nowrap transition-colors duration-200 ${channel === c.id ? "text-touch" : "text-dim hover:text-ink"}`}
              onClick={() => chat.setChannel(c.id)}
            >
              {c.label}
              <Unread count={chat.unread[c.id]} />
            </button>
          ))}
        </div>
        <button className="min-h-8 rounded-md px-2 text-sm text-dim hover:text-ink" onClick={onClose}>
          Close
        </button>
      </header>
      {channel === "party" && mine && (
        <div className="max-h-36 shrink-0 overflow-y-auto border-b border-line px-3 py-2">
          <Party portal={portal} mine={mine} />
        </div>
      )}
      <ol ref={list} aria-live="polite" className="min-h-0 flex-1 space-y-2 overflow-y-auto px-3 py-2 text-sm">
        {!usable && <li className="text-dim">Start or join a game to use this chat.</li>}
        {usable && messages.length === 0 && <li className="text-dim">{EMPTY[channel]}</li>}
        {usable &&
          messages.map((m) => (
            <li key={m.id} className="flex gap-2.5 wrap-anywhere">
              <Avatar {...personOf(live, m.slug, m.username)} className="mt-0.5 size-7 text-xs" />
              <div className="min-w-0">
                <span className={m.slug === me.slug ? "font-medium text-touch" : "font-medium text-top"}>{m.username}</span>
                {m.game && m.game !== mine?.game_name && <span className="text-xs text-dim"> in {m.game}</span>}
                <p>{m.text}</p>
              </div>
            </li>
          ))}
      </ol>
      {(chat.problem || !chat.connected) && (
        <p role="status" className="px-3 pb-1 text-xs text-bad">
          {chat.connected ? chat.problem : "Reconnecting to chat"}
        </p>
      )}
      <form onSubmit={submit} className="flex gap-2 border-t border-line p-2">
        <input
          ref={input}
          aria-label={`Message to ${CHANNELS.find((c) => c.id === channel)!.label}`}
          placeholder="Message"
          className="field"
          maxLength={300}
          autoComplete="off"
          disabled={!usable}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button className="btn btn-primary" disabled={!usable || !chat.connected || !text.trim()}>
          Send
        </button>
      </form>
    </aside>
  );
}
