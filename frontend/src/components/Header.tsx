import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation } from "react-router-dom";
import { api } from "../api";
import type { Portal } from "../App";
import ChatPanel from "./ChatPanel";
import Avatar from "./Avatar";
import Icon, { type IconName } from "./Icon";
import Pill from "./Pill";
import ProfileModal from "./ProfileModal";
import SavesModal from "./SavesModal";
import { Modal, Unread, useAction } from "./ui";

function PasswordModal({ onClose }: { onClose: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const { busy, error, run } = useAction();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (await run("save", () => api("/auth/password", "POST", { current, new: next }))) onClose();
  };
  return (
    <Modal title="Change password" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4 text-sm">
        <label className="block">
          <span className="mb-1 block text-dim">Current password</span>
          <input className="field" type="password" required autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
        </label>
        <label className="block">
          <span className="mb-1 block text-dim">New password, at least 8 characters</span>
          <input className="field" type="password" required minLength={8} autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
        </label>
        {error && <p role="alert" className="text-bad">{error}</p>}
        <button className="btn btn-primary" disabled={busy !== null}>
          Change password
        </button>
      </form>
    </Modal>
  );
}

function UserMenu({ portal, onProfile, onPassword }: { portal: Portal; onProfile: () => void; onPassword: () => void }) {
  const { me, profile } = portal;
  const item = "flex min-h-10 w-full items-center rounded-lg px-3 text-left hover:bg-raised";
  return (
    <>
      <button
        popoverTarget="user-menu"
        aria-label={`Account: ${me.username}`}
        className="flex min-h-10 items-center gap-2 rounded-full py-1 pr-2 pl-1 text-sm font-medium hover:bg-raised"
      >
        <Avatar slug={me.slug} name={me.username} color={profile.color} picture={profile.picture} />
        <span className="max-w-32 truncate max-sm:hidden">{me.username}</span>
        <Icon name="down" className="size-4 text-dim" />
      </button>
      {/* A native popover: closes on Escape and on a click elsewhere. */}
      <div id="user-menu" popover="auto" className="fixed inset-auto top-15 right-3.5 m-0 w-60 rounded-xl border border-line bg-panel p-1.5 text-sm text-ink shadow-2xl lg:right-9">
        <div className="mb-1 border-b border-line px-3 pt-1.5 pb-2.5">
          <p className="truncate font-semibold">{me.username}</p>
          <p className="text-xs text-dim">{me.auth_source === "romm" ? "Signed in with RomM. Change your password there." : "Local account"}</p>
        </div>
        <button className={item} popoverTarget="user-menu" popoverTargetAction="hide" onClick={onProfile}>
          Profile and settings
        </button>
        {me.auth_source !== "romm" && (
          <button className={item} popoverTarget="user-menu" popoverTargetAction="hide" onClick={onPassword}>
            Change password
          </button>
        )}
        <button className={item} onClick={() => void portal.signOut().catch(() => location.reload())}>
          Sign out
        </button>
      </div>
    </>
  );
}

export default function Header({ portal }: { portal: Portal }) {
  const [open, setOpen] = useState<"profile" | "password" | "saves" | null>(null);
  const [scrolled, setScrolled] = useState(false);
  const { me, chat, library } = portal;
  const { pathname } = useLocation();
  useEffect(() => {
    const check = () => setScrolled(window.scrollY > 8);
    check();
    window.addEventListener("scroll", check, { passive: true });
    return () => window.removeEventListener("scroll", check);
  }, []);

  const tab = (active: boolean) =>
    `flex min-h-9 items-center justify-center gap-1.5 rounded-full px-5 text-[13.5px] font-medium transition duration-200 max-md:min-h-11 max-md:flex-1 max-md:px-2 ${active ? "text-[#111117]" : "text-white/80 hover:bg-raised hover:text-ink active:scale-94"}`;
  const page = (to: string, icon: IconName, label: string) => (
    <Link to={to} aria-label={label} aria-current={pathname === to ? "page" : undefined} className={tab(pathname === to)}>
      <Icon name={icon} className="size-5 md:size-4" />
      <span className="max-md:hidden">{label}</span>
    </Link>
  );
  // In the top bar on computers, and within thumb reach at the bottom on phones.
  const tabs = (
    <>
      <Pill active={pathname} />
      {page("/", "home", "Home")}
      <button className={tab(false)} aria-label="Saves" disabled={!library?.games.length} onClick={() => setOpen("saves")}>
        <Icon name="saves" className="size-5 md:size-4" />
        <span className="max-md:hidden">Saves</span>
      </button>
      <button className={`${tab(false)} ${chat.open ? "bg-raised" : ""}`} aria-expanded={chat.open} onClick={() => chat.setOpen(!chat.open)}>
        <Icon name="chat" className="size-5 md:size-4" />
        <span className="max-md:sr-only">Chat</span>
        <Unread count={chat.totalUnread} />
      </button>
      {me.is_admin && page("/admin", "admin", "Admin")}
    </>
  );
  return (
    <>
      <header className="sticky top-0 z-20">
        <div aria-hidden className={`absolute inset-0 border-b border-line bg-shell/75 backdrop-blur-xl transition-opacity ${scrolled ? "" : "opacity-0"}`} />
        <div className="gutter relative grid h-15 grid-cols-[1fr_auto_1fr] items-center">
          <Link to="/" className="flex w-fit items-center gap-2.5 text-lg font-bold tracking-tight" aria-label="Emu-Portal home">
            <img src="/favicon.svg" alt="" className="size-8" />
            <span className="max-lg:hidden">Emu-Portal</span>
          </Link>
          <nav aria-label="Main" className="glass relative isolate col-start-2 flex gap-0.5 rounded-full p-1 max-md:hidden">
            {tabs}
          </nav>
          <div className="col-start-3 justify-self-end">
            <UserMenu portal={portal} onProfile={() => setOpen("profile")} onPassword={() => setOpen("password")} />
          </div>
        </div>
      </header>
      <nav aria-label="Main" className="glass fixed inset-x-3.5 bottom-[max(0.5rem,env(safe-area-inset-bottom))] isolate z-20 mx-auto flex max-w-md gap-0.5 rounded-full p-1 md:hidden">
        {tabs}
      </nav>
      {chat.open && (
        <ChatPanel
          portal={portal}
          onClose={() => chat.setOpen(false)}
          className="fixed inset-x-0 bottom-0 z-30 h-96 max-h-[70dvh] rounded-t-2xl border border-line shadow-2xl sm:right-5 sm:bottom-5 sm:left-auto sm:w-88 sm:rounded-2xl"
        />
      )}
      {open === "profile" && <ProfileModal portal={portal} onClose={() => setOpen(null)} />}
      {open === "password" && <PasswordModal onClose={() => setOpen(null)} />}
      {open === "saves" && <SavesModal games={library?.games ?? []} onClose={() => setOpen(null)} />}
    </>
  );
}
