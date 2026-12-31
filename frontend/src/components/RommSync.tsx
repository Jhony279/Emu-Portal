import { useEffect, useRef, useState } from "react";
import { api, messageOf } from "../api";
import { useAction } from "./ui";

interface Sync {
  available: boolean;
  connected: boolean;
  username: string | null;
  error: string | null;
  synced: string | null;
}

const PATH = "/profile/romm-sync";

/** Turns syncing saves with the player's RomM account on and off. Works at once, without the dialog's Save. */
export default function RommSync() {
  const [sync, setSync] = useState<Sync | null>(null);
  const [open, setOpen] = useState(false);
  const [key, setKey] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const { busy, error, run, clearError } = useAction();
  const group = useRef<HTMLDivElement>(null);
  const touched = useRef(false);

  // What just appeared can be behind the dialog's bottom bar.
  useEffect(() => {
    if (touched.current && open) group.current?.scrollIntoView({ block: "center" });
  }, [open, error, sync]);

  useEffect(() => {
    let current = true;
    api<Sync>(PATH).then(
      (found) => {
        if (!current) return;
        setSync(found);
        setOpen(found.connected);
      },
      (e) => current && setProblem(messageOf(e)),
    );
    return () => {
      current = false;
    };
  }, []);

  if (problem) return <p role="alert" className="text-sm text-bad">{problem}</p>;
  if (!sync?.available) return null;

  const toggle = async (on: boolean) => {
    touched.current = true;
    clearError();
    setKey("");
    if (on || !sync.connected) return setOpen(on);
    await run("off", async () => {
      setSync(await api<Sync>(PATH, "DELETE"));
      setOpen(false);
    });
  };
  const connect = () => {
    touched.current = true;
    return run("on", async () => {
      setSync(await api<Sync>(PATH, "PUT", { key }));
      setKey("");
    });
  };

  return (
    <div ref={group} role="group" aria-label="Sync romm saves" className="space-y-2">
      <label className="flex min-h-8 items-center gap-2.5 font-medium">
        <input type="checkbox" className="size-4 accent-touch" checked={open} disabled={busy !== null} onChange={(e) => void toggle(e.target.checked)} />
        Sync romm saves
      </label>
      {open && (
        <>
          {sync.connected && (
            <p role="status" className="text-sm text-dim">
              {sync.username ? `Connected as ${sync.username}.` : "Connected."}
              {sync.synced && !sync.error && ` Last synced ${new Date(sync.synced).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}.`}
              {sync.error && <span className="block text-bad">{sync.error}</span>}
            </p>
          )}
          <div className="flex gap-2">
            <input
              type="password"
              className="field min-w-0 flex-1"
              aria-label="RomM API key"
              placeholder={sync.connected ? "Enter another RomM API key" : "RomM API key"}
              autoComplete="off"
              spellCheck={false}
              maxLength={512}
              value={key}
              onChange={(e) => setKey(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && key.trim() && void connect()}
            />
            <button type="button" className="btn btn-primary" disabled={busy !== null || !key.trim()} onClick={() => void connect()}>
              {busy === "on" ? "Checking…" : sync.connected ? "Replace" : "Connect"}
            </button>
          </div>
          {error && <p role="alert" className="text-sm text-bad">{error}</p>}
          <p className="text-xs text-dim">
            In RomM, open Client API Tokens in the menu of your account and create one with the scopes me.read, assets.read and assets.write.
          </p>
        </>
      )}
      <p className="text-xs text-dim">
        Your saves are sent to RomM after you play, and newer ones are fetched before you start. If a save changed in both places, you keep both.
      </p>
    </div>
  );
}
