import { useEffect, useState } from "react";
import { api, bytes, CONSOLES, downloadSaves, messageOf, type SavedGame } from "../api";
import { useAction } from "./ui";

const day = (seconds: number) => new Date(seconds * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

/** Pick games and download their saves. */
export default function SavePicker() {
  const [saves, setSaves] = useState<SavedGame[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  const [backups, setBackups] = useState(false);
  const { busy, error, run } = useAction();

  useEffect(() => {
    let current = true;
    api<SavedGame[]>("/saves/games")
      .then((list) => current && setSaves(list))
      .catch((e) => current && setProblem(messageOf(e)));
    return () => {
      current = false;
    };
  }, []);

  if (problem) return <p role="alert" className="text-sm text-bad">{problem}</p>;
  if (!saves) return <p className="text-sm text-dim">Loading your saves</p>;
  if (saves.length === 0) return <p className="text-sm text-dim">You have no saves yet. Save inside a game first.</p>;

  const all = picked.size === saves.length;
  const chosen = saves.filter((s) => picked.has(s.id));
  const hasBackups = chosen.some((s) => s.backups > 0 && s.size !== null);
  const toggle = (id: string) => {
    const next = new Set(picked);
    if (!next.delete(id)) next.add(id);
    setPicked(next);
  };
  const about = (s: SavedGame) =>
    [
      CONSOLES[s.platform].short,
      saves.some((o) => o !== s && o.name === s.name && o.platform === s.platform) && s.id.replace(/^\w+\//, ""), // two versions of one game
      s.size === null ? "Only backups" : bytes(s.size),
      day(s.modified),
    ]
      .filter(Boolean)
      .join(", ");

  return (
    <div className="space-y-4 text-sm">
      <ul aria-label="Saves to download" className="max-h-72 divide-y divide-line overflow-y-auto rounded-md border border-line">
        {saves.length > 1 && (
          <li>
            <label className="flex min-h-11 items-center gap-3 px-3 text-dim">
              <input type="checkbox" className="size-4 accent-touch" checked={all} onChange={() => setPicked(new Set(all ? [] : saves.map((s) => s.id)))} />
              Select all
            </label>
          </li>
        )}
        {saves.map((s) => (
          <li key={s.id}>
            <label className="flex min-h-11 items-center gap-3 px-3 py-2" title={s.id}>
              <input type="checkbox" className="size-4 shrink-0 accent-touch" checked={picked.has(s.id)} onChange={() => toggle(s.id)} />
              <span className="min-w-0">
                <span className="block">{s.name}</span>
                <span className="block text-xs break-words text-dim">{about(s)}</span>
              </span>
            </label>
          </li>
        ))}
      </ul>
      {hasBackups && (
        <label className="flex min-h-10 items-center gap-3 px-3">
          <input type="checkbox" className="size-4 accent-touch" checked={backups} onChange={(e) => setBackups(e.target.checked)} />
          Include older saves that were replaced or deleted
        </label>
      )}
      {error && <p role="alert" className="text-bad">{error}</p>}
      <button
        type="button"
        className="btn btn-primary"
        disabled={busy !== null || picked.size === 0}
        onClick={() => void run("download", () => downloadSaves(chosen.map((s) => s.id), hasBackups && backups))}
      >
        {busy ? "Preparing" : picked.size > 1 ? `Download ${picked.size} saves` : "Download save"}
      </button>
    </div>
  );
}
