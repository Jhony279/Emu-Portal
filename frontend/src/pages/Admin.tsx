import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, bytes, duration, messageOf, useNow, type AuthSource } from "../api";
import type { Portal } from "../App";
import ConsolesCard from "../components/ConsolesCard";
import { Modal, Notice, useAction } from "../components/ui";

interface User {
  id: number;
  username: string;
  slug: string;
  auth_source: AuthSource;
  is_admin: boolean;
  disabled: boolean;
}
interface Container {
  slug: string;
  username: string;
  game_name: string;
  started_at: string;
  running: boolean;
  status: string;
  streams: number;
  idle_seconds: number | null;
  stats: { cpu_percent: number; memory_bytes: number; memory_limit: number } | null;
}
interface Status {
  bios: Record<string, "ok" | "missing" | "wrong-size">;
  bios_ready: boolean;
  games: Partial<Record<"ready" | "archived" | "missing", number>>;
  last_sync: string | null;
  sync_error: string | null;
  syncing: boolean;
  rescan: { running: boolean; step: string; added: string[]; note: string | null; error: string | null } | null;
  /** The consoles whose folders a rescan checks. */
  rescans: string[];
  blocked: string | null;
  pulling: boolean;
  images: string[];
  idle_timeout_minutes: number;
  max_sessions: number;
}

const BIOS_TEXT = { ok: "Found", missing: "Missing", "wrong-size": "Wrong file size" };

/** Loads on mount, on demand, and every `interval` ms. */
function usePolled<T>(path: string, interval: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(async () => {
    try {
      setData(await api<T>(path));
      setError(null);
    } catch (e) {
      setError(messageOf(e));
    }
  }, [path]);
  useEffect(() => {
    let timer: number;
    let stopped = false;
    const tick = async () => {
      if (!document.hidden) await reload();
      if (!stopped) timer = window.setTimeout(tick, interval);
    };
    void tick();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [reload, interval]);
  return { data, error, reload };
}

function Containers() {
  const { data, error, reload } = usePolled<Container[]>("/admin/containers", 5000);
  const action = useAction();
  const now = useNow();
  return (
    <section aria-labelledby="containers" className="card">
      <h2 id="containers" className="mb-3 text-[17px] font-semibold">
        Running games
      </h2>
      {(action.error ?? error) && <Notice tone="bad">{action.error ?? error}</Notice>}
      {data?.length === 0 && <p className="text-sm text-dim">No games are running.</p>}
      {data && data.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-dim">
              <tr className="border-b border-line [&>th]:py-2 [&>th]:pr-4 [&>th]:font-normal">
                <th>Player</th>
                <th>Game</th>
                <th>Uptime</th>
                <th>CPU</th>
                <th>Memory</th>
                <th>Stream</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.map((c) => (
                <tr key={c.slug} className="border-b border-line tabular-nums [&>td]:py-2 [&>td]:pr-4">
                  <td className="font-medium">{c.username}</td>
                  <td>{c.game_name}</td>
                  <td className="whitespace-nowrap">{duration(c.started_at, now)}</td>
                  <td>{c.stats ? `${c.stats.cpu_percent}%` : "-"}</td>
                  <td className="whitespace-nowrap">{c.stats ? bytes(c.stats.memory_bytes) : "-"}</td>
                  <td className="whitespace-nowrap">
                    {c.status !== "running"
                      ? c.status
                      : `${c.streams > 0 ? "Connected" : "Page closed"}${(c.idle_seconds ?? 0) >= 60 ? `, inactive ${Math.floor(c.idle_seconds! / 60)} min` : ""}`}
                  </td>
                  <td className="text-right">
                    <button
                      className="btn btn-danger"
                      disabled={action.busy !== null}
                      onClick={() =>
                        void action
                          .run(c.slug, () => api(`/admin/containers/${encodeURIComponent(c.slug)}/stop`, "POST"))
                          .then(reload)
                      }
                    >
                      {action.busy === c.slug ? "Saving" : "Stop"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function found(games: string[]): string {
  if (games.length === 0) return "No new games found.";
  const names = games.length > 12 ? [...games.slice(0, 10), `${games.length - 10} more`] : games;
  return `${games.length} new ${games.length === 1 ? "game" : "games"}: ${new Intl.ListFormat("en").format(names)}.`;
}

function IdleTimeout({ minutes, onSaved }: { minutes: number; onSaved: () => unknown }) {
  const [draft, setDraft] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const save = async (e: FormEvent) => {
    e.preventDefault();
    const done = await run("idle", async () => {
      await api("/admin/idle-timeout", "PUT", { minutes: Number(draft) });
      await onSaved();
    });
    if (done) setDraft(null);
  };
  return (
    <section aria-labelledby="idle" className="card md:col-span-2">
      <h2 id="idle" className="mb-3 text-[17px] font-semibold">
        Inactive players
      </h2>
      <form onSubmit={(e) => void save(e)} className="flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-3">
          Close a game after
          <input type="number" className="field w-24!" required min={1} max={1440} step={1} value={draft ?? minutes} onChange={(e) => setDraft(e.target.value)} />
          minutes without input
        </label>
        <button className="btn btn-primary" disabled={busy !== null || draft === null || Number(draft) === minutes}>
          Save
        </button>
      </form>
      {error && <p role="alert" className="mt-3 text-sm text-bad">{error}</p>}
      <p className="mt-3 text-xs text-dim">
        Players are warned first, for up to two minutes. Spectators and offline play are not affected. A new time counts at once, also for games that are running.
      </p>
    </section>
  );
}

function System() {
  const [fast, setFast] = useState(false);
  const { data, error, reload } = usePolled<Status>("/admin/status", fast ? 1500 : 15000);
  const action = useAction();
  const rescan = data?.rescan;
  const scanning = Boolean(rescan?.running);
  useEffect(() => setFast(scanning), [scanning]);
  if (!data) return error ? <Notice tone="bad">{error}</Notice> : <p className="text-dim">Loading status</p>;
  return (
    <div className="grid gap-6 md:grid-cols-2">
      <section aria-labelledby="romm" className="card">
        <h2 id="romm" className="mb-3 text-[17px] font-semibold">
          RomM library
        </h2>
        {(action.error ?? rescan?.error ?? data.sync_error) && (
          <Notice tone="bad">{action.error ?? rescan?.error ?? data.sync_error}</Notice>
        )}
        <p className="my-3 text-sm">
          {data.games.ready ?? 0} ready to play
          {data.games.archived ? `, ${data.games.archived} still in an archive` : ""}
          {data.games.missing ? `, ${data.games.missing} not found on disk` : ""}
          <span className="block text-dim">
            {data.last_sync ? `Last synced ${new Date(data.last_sync).toLocaleString()}` : "Never synced"}
          </span>
        </p>
        <button
          className="btn btn-plain"
          disabled={action.busy !== null || scanning}
          onClick={() => void action.run("rescan", () => api("/admin/rescan", "POST")).then(reload)}
        >
          {scanning ? "Rescanning" : "Rescan for new games"}
        </button>
        <p className="mt-3 text-xs text-dim">
          {data.rescans.length > 0 ? `Checks ${new Intl.ListFormat("en").format(data.rescans)}. Also updates names, covers, genres, regions and ratings that changed in RomM.` : "None of the ROM folders can be read."}
        </p>
        <div role="status" className="mt-3 space-y-2 text-sm empty:hidden">
          {rescan && scanning && <p className="text-dim">{rescan.step}</p>}
          {rescan && !rescan.error && (rescan.added.length > 0 || !scanning) && <p>{found(rescan.added)}</p>}
          {rescan?.note && (
            <p className="text-dim">
              RomM did not look up names and covers: {rescan.note}. New games are listed by their file name until RomM has
              scanned them.
            </p>
          )}
        </div>
      </section>
      <section aria-labelledby="bios" className="card">
        <h2 id="bios" className="mb-3 text-[17px] font-semibold">
          DS BIOS files
        </h2>
        <dl className="mb-3 grid w-fit grid-cols-[auto_auto] gap-x-6 gap-y-1 text-sm">
          {Object.entries(data.bios).map(([name, state]) => (
            <div key={name} className="contents">
              <dt className="font-mono">{name}</dt>
              <dd className={state === "ok" ? "text-good" : "text-bad"}>{BIOS_TEXT[state]}</dd>
            </div>
          ))}
        </dl>
        <p className="text-sm text-dim">
          {data.bios_ready
            ? "Players get these on their next launch."
            : "DS games still run on melonDS's built-in BIOS. DS Download Play needs all three, placed in the bios folder of the data directory."}
        </p>
      </section>
      <IdleTimeout minutes={data.idle_timeout_minutes} onSaved={reload} />
      <section className="text-sm text-dim md:col-span-2">
        {data.blocked && <Notice tone="bad">Launches are disabled: {data.blocked}</Notice>}
        <p className="mt-2">
          {new Intl.ListFormat("en").format(data.images)}
          {data.pulling ? " (downloading)" : ""}. Up to {data.max_sessions} games at once.
        </p>
      </section>
    </div>
  );
}

function Users({ portal }: { portal: Portal }) {
  const [users, setUsers] = useState<User[] | null>(null);
  const [draft, setDraft] = useState({ username: "", password: "", is_admin: false });
  const [resetting, setResetting] = useState<User | null>(null);
  const [deleting, setDeleting] = useState<User | null>(null);
  const [newPassword, setNewPassword] = useState("");
  const [deleteData, setDeleteData] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const { busy, error, run, clearError } = useAction();

  const load = useCallback(async () => setUsers(await api<User[]>("/admin/users")), []);
  useEffect(() => {
    void run("load", load);
  }, [load]);

  const act = async (key: string, action: () => Promise<unknown>, done?: string) => {
    setNote(null);
    const ok = await run(key, async () => {
      await action();
      await load();
    });
    if (ok && done) setNote(done);
    return ok;
  };
  const create = async (e: FormEvent) => {
    e.preventDefault();
    if (await act("create", () => api("/admin/users", "POST", draft), `Created ${draft.username}.`))
      setDraft({ username: "", password: "", is_admin: false });
  };
  const patch = (u: User, change: object, done: string) => act(`user-${u.id}`, () => api(`/admin/users/${u.id}`, "PATCH", change), done);

  return (
    <section aria-labelledby="users" className="card">
      <h2 id="users" className="mb-3 text-[17px] font-semibold">
        Users
      </h2>
      <div className="mb-3 space-y-3 empty:hidden">
        {error && !resetting && !deleting && <Notice tone="bad">{error}</Notice>}
        {note && <Notice>{note}</Notice>}
      </div>
      <ul className="divide-y divide-line border-y border-line">
        {users?.map((u) => (
          <li key={u.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
            <span className={`min-w-32 flex-1 font-medium ${u.disabled ? "text-dim line-through" : ""}`}>{u.username}</span>
            <span
              className="rounded border border-line px-1.5 py-0.5 text-xs text-dim"
              title={u.auth_source === "romm" ? "Signs in with RomM" : "Signs in with a Emu-Portal password"}
            >
              {u.auth_source === "romm" ? "RomM" : "Local"}
            </span>
            <span className="mr-4 text-dim">{[u.is_admin && "admin", u.disabled && "disabled"].filter(Boolean).join(", ")}</span>
            {u.auth_source === "romm" ? (
              <span className="px-2 text-dim">Password managed in RomM</span>
            ) : (
              <button
                className="btn btn-plain"
                disabled={busy !== null}
                onClick={() => {
                  clearError();
                  setNewPassword("");
                  setResetting(u);
                }}
              >
                Reset password
              </button>
            )}
            {u.username !== portal.me.username && (
              <>
                <button
                  className="btn btn-plain"
                  disabled={busy !== null}
                  onClick={() => void patch(u, { is_admin: !u.is_admin }, `${u.username} is ${u.is_admin ? "no longer" : "now"} an admin.`)}
                >
                  {u.is_admin ? "Remove admin" : "Make admin"}
                </button>
                <button
                  className="btn btn-plain"
                  disabled={busy !== null}
                  onClick={() => void patch(u, { disabled: !u.disabled }, `${u.disabled ? "Enabled" : "Disabled"} ${u.username}.`)}
                >
                  {u.disabled ? "Enable" : "Disable"}
                </button>
                <button
                  className="btn btn-danger"
                  disabled={busy !== null}
                  onClick={() => {
                    clearError();
                    setDeleteData(false);
                    setDeleting(u);
                  }}
                >
                  Delete
                </button>
              </>
            )}
          </li>
        ))}
      </ul>

      <p className="mt-5 text-sm text-dim">Add a local account for someone who does not use RomM.</p>
      <form onSubmit={create} className="mt-3 flex flex-wrap items-end gap-3 text-sm">
        <label className="min-w-40 flex-1">
          <span className="mb-1 block text-dim">New username</span>
          <input
            className="field"
            required
            minLength={2}
            maxLength={32}
            autoComplete="off"
            autoCapitalize="none"
            value={draft.username}
            onChange={(e) => setDraft({ ...draft, username: e.target.value })}
          />
        </label>
        <label className="min-w-40 flex-1">
          <span className="mb-1 block text-dim">Password, at least 8 characters</span>
          <input
            className="field"
            type="password"
            required
            minLength={8}
            autoComplete="new-password"
            value={draft.password}
            onChange={(e) => setDraft({ ...draft, password: e.target.value })}
          />
        </label>
        <label className="flex min-h-10 items-center gap-2">
          <input type="checkbox" checked={draft.is_admin} onChange={(e) => setDraft({ ...draft, is_admin: e.target.checked })} />
          Admin
        </label>
        <button className="btn btn-primary" disabled={busy !== null}>
          Add user
        </button>
      </form>

      {resetting && (
        <Modal title={`Reset password for ${resetting.username}`} onClose={() => setResetting(null)}>
          <form
            className="space-y-4 text-sm"
            onSubmit={async (e) => {
              e.preventDefault();
              if (await patch(resetting, { password: newPassword }, `Password changed for ${resetting.username}.`)) setResetting(null);
            }}
          >
            <p className="text-dim">This signs them out everywhere. Their saves are not affected.</p>
            <label className="block">
              <span className="mb-1 block text-dim">New password, at least 8 characters</span>
              <input
                className="field"
                type="password"
                required
                minLength={8}
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </label>
            {error && <p role="alert" className="text-bad">{error}</p>}
            <button className="btn btn-primary" disabled={busy !== null}>
              Reset password
            </button>
          </form>
        </Modal>
      )}
      {deleting && (
        <Modal title={`Delete ${deleting.username}`} onClose={() => setDeleting(null)}>
          <div className="space-y-4 text-sm">
            <p>Any game they are playing is saved and stopped.</p>
            {deleting.auth_source === "romm" && (
              <p>
                They can still sign in with RomM, which creates their account again. To keep them out, use <b>Disable</b> instead.
              </p>
            )}
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-1" checked={deleteData} onChange={(e) => setDeleteData(e.target.checked)} />
              <span>
                Also delete their saves and settings. This cannot be undone. If you leave this off,{" "}
                {deleting.auth_source === "romm"
                  ? "they get them back the next time they sign in."
                  : "a new local user with the same name gets them back."}
              </span>
            </label>
            {error && <p role="alert" className="text-bad">{error}</p>}
            <button
              className="btn btn-danger"
              disabled={busy !== null}
              onClick={async () => {
                let warning: string | null = null;
                const ok = await act("delete", async () => {
                  const r = await api<{ warning: string | null }>(`/admin/users/${deleting.id}?delete_data=${deleteData}`, "DELETE");
                  warning = r.warning;
                });
                if (ok) {
                  setNote(warning ?? `Deleted ${deleting.username}.`);
                  setDeleting(null);
                }
              }}
            >
              {busy === "delete" ? "Deleting" : deleteData ? "Delete user and saves" : "Delete user"}
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}

export default function Admin({ portal }: { portal: Portal }) {
  return (
    <main className="gutter mx-auto max-w-6xl space-y-6 pt-4 pb-24 md:pb-12">
      <h1 className="text-2xl font-bold tracking-tight">Admin</h1>
      <Containers />
      <System />
      <ConsolesCard />
      <Users portal={portal} />
    </main>
  );
}
