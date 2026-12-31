import { useCallback, useEffect, useState } from "react";
import { api, messageOf } from "../api";
import { Modal, Notice, useAction } from "./ui";

interface Added {
  id: string;
  name: string;
  games: number;
  /** On the server, or within the library folder for one that was added here. */
  folder: string;
  /** There are files in it. */
  reachable: boolean;
  imported: boolean;
}
interface Available {
  /** RomM's name for its folder. */
  platform: string;
  name: string;
  roms: number;
  extensions: string[];
  /** The one that looks right. */
  folder: string | null;
  /** Why it cannot be added. */
  problem: string | null;
}
interface Answer {
  consoles: Added[];
  available: Available[];
  folders: string[];
  error: string | null;
}

const games = (n: number) => `${n} ${n === 1 ? "game" : "games"}`;

/** Consoles from RomM: which are here, and which can be added with their ROM folder. */
export default function ConsolesCard() {
  const [data, setData] = useState<Answer | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [folders, setFolders] = useState<Record<string, string>>({});
  const [removing, setRemoving] = useState<Added | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const { busy, error, run, clearError } = useAction();

  const load = useCallback(async () => {
    try {
      setData(await api<Answer>("/admin/consoles"));
      setProblem(null);
    } catch (e) {
      setProblem(messageOf(e));
    }
  }, []);
  useEffect(() => void load(), [load]);

  const add = async (p: Available, folder: string) => {
    setDone(null);
    if (await run(p.platform, () => api("/admin/consoles", "POST", { platform: p.platform, folder }))) {
      setDone(`${p.name} was added.`);
      await load();
    }
  };
  const remove = async (c: Added) => {
    setDone(null);
    if (await run("remove", () => api(`/admin/consoles/${encodeURIComponent(c.id)}`, "DELETE"))) {
      setRemoving(null);
      setDone(`${c.name} was removed.`);
      await load();
    }
  };
  const offered = data?.available.filter((p) => !p.problem) ?? [];
  const others = data?.available.filter((p) => p.problem) ?? [];

  return (
    <section aria-labelledby="consoles" className="card">
      <h2 id="consoles" className="mb-3 text-[17px] font-semibold">
        Consoles
      </h2>
      <div className="space-y-4 text-sm">
        {(problem ?? data?.error) && <Notice tone="bad">{problem ?? data?.error}</Notice>}
        {error && !removing && <Notice tone="bad">{error}</Notice>}
        {done && <p role="status" className="text-good">{done}</p>}
        {!data && !problem && <p className="text-dim">Loading consoles</p>}
        {data && (
          <ul className="divide-y divide-line rounded-xl border border-line">
            {data.consoles.map((c) => (
              <li key={c.id} className="flex min-h-12 flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2">
                <span className="min-w-40 flex-1">
                  <span className="block font-medium">{c.name}</span>
                  <span className={`block text-xs break-all ${c.reachable ? "text-dim" : "text-bad"}`}>
                    {c.folder || "No folder set"}
                    {!c.reachable && " (empty or not readable, so it is not checked for games)"}
                  </span>
                </span>
                <span className="text-dim tabular-nums">{games(c.games)}</span>
                {c.imported && (
                  <button type="button" className="btn btn-plain" disabled={busy !== null} onClick={() => { clearError(); setRemoving(c); }}>
                    Remove
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {data && !data.error && (
          <div>
            <h3 className="mb-1 font-semibold">Add from RomM</h3>
            <p className="mb-3 text-dim">
              These consoles are in RomM but not here yet. Choose the folder their games are in. They are played offline, in the
              player's browser.
            </p>
            {data.folders.length === 0 && (
              <Notice tone="bad">
                The ROM library is not readable. Set HOST_LIBRARY_PATH in .env to the folder that has a folder per console, then start
                the portal again.
              </Notice>
            )}
            {offered.length === 0 && <p className="text-dim">RomM has no other consoles that can be played here.</p>}
            {offered.length > 0 && (
              <ul className="divide-y divide-line rounded-xl border border-line">
                {offered.map((p) => {
                  const folder = folders[p.platform] ?? p.folder ?? "";
                  return (
                    <li key={p.platform} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5">
                      <span className="min-w-40 flex-1">
                        <span className="block font-medium">{p.name}</span>
                        <span className="block text-xs text-dim">
                          {games(p.roms)} in RomM. File types: {p.extensions.join(", ")}
                        </span>
                      </span>
                      <select
                        aria-label={`ROM folder for ${p.name}`}
                        className="field w-auto max-w-full min-w-40"
                        value={folder}
                        onChange={(e) => setFolders({ ...folders, [p.platform]: e.target.value })}
                      >
                        <option value="">Choose a folder</option>
                        {data.folders.map((f) => (
                          <option key={f}>{f}</option>
                        ))}
                      </select>
                      <button type="button" className="btn btn-primary" disabled={busy !== null || !folder} onClick={() => void add(p, folder)}>
                        {busy === p.platform ? "Adding" : "Add"}
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
            {others.length > 0 && (
              <details className="mt-3 text-dim">
                <summary>{others.length === 1 ? "1 console cannot be added" : `${others.length} consoles cannot be added`}</summary>
                <ul className="mt-2 list-disc space-y-1 pl-5">
                  {others.map((p) => (
                    <li key={p.platform}>
                      {p.name}: {p.problem}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        )}
      </div>
      {removing && (
        <Modal title={`Remove ${removing.name}`} onClose={() => setRemoving(null)}>
          <p className="text-sm">
            Its games disappear from the portal. The ROM files and everyone's saves are kept, and you can add it again. Anyone who is
            playing one of these games right now can no longer save, so check first.
          </p>
          {error && <p role="alert" className="mt-3 text-sm text-bad">{error}</p>}
          <div className="mt-5 flex gap-2">
            <button className="btn btn-danger" disabled={busy !== null} onClick={() => void remove(removing)}>
              {busy === "remove" ? "Removing" : "Remove console"}
            </button>
            <button className="btn btn-plain" onClick={() => setRemoving(null)}>
              Cancel
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
