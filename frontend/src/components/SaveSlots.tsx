import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, bytes, messageOf, NEW_SAVE, saveUrl, type SaveSlot } from "../api";
import Icon from "./Icon";
import { useAction } from "./ui";

const when = (date: string) => new Date(date).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

/** A player's saves for a game, and which of them to open. Shows nothing until there is one. */
export default function SaveSlots({ gameId, value, onChange }: { gameId: number; value: string | null; onChange: (save: string | null) => void }) {
  const [saves, setSaves] = useState<SaveSlot[] | null>(null);
  const [limit, setLimit] = useState(0);
  const [romm, setRomm] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [editing, setEditing] = useState<"name" | "delete" | null>(null);
  const [name, setName] = useState("");
  const { busy, error, run, clearError } = useAction();

  const load = useCallback(async () => {
    try {
      const answer = await api<{ saves: SaveSlot[]; limit: number; romm: string | null }>(`/games/${gameId}/saves`);
      setSaves(answer.saves);
      setLimit(answer.limit);
      setRomm(answer.romm);
      setProblem(null);
      return answer.saves;
    } catch (e) {
      setProblem(messageOf(e));
      return [];
    }
  }, [gameId]);

  useEffect(() => {
    let current = true;
    setSaves(null);
    setEditing(null);
    onChange(null);
    void load().then((found) => current && onChange(found[0]?.id ?? null));
    return () => {
      current = false;
    };
    // onChange is new on every render of the dialog.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load]);

  if (problem) return <p role="alert" className="text-sm text-bad">{problem} The save you used last will be opened.</p>;
  if (!saves || saves.length === 0) return null;
  const chosen = saves.find((s) => s.id === value);
  const pick = (id: string) => {
    onChange(id);
    setEditing(null);
    clearError();
  };
  const rename = async (e: FormEvent) => {
    e.preventDefault();
    if (chosen && (await run("name", () => api(`/games/${gameId}/saves/${chosen.id}`, "PATCH", { name })))) {
      setEditing(null);
      void load();
    }
  };
  const remove = async () => {
    if (chosen && (await run("delete", () => api(`/games/${gameId}/saves/${chosen.id}`, "DELETE")))) {
      setEditing(null);
      onChange((await load())[0]?.id ?? null);
    }
  };
  const card = (on: boolean) =>
    `relative block w-full overflow-hidden rounded-xl border-2 bg-raised text-left transition-colors has-focus-visible:border-touch ${on ? "border-white" : "border-transparent hover:border-white/30"}`;

  return (
    <fieldset>
      <legend className="mb-1.5 text-sm font-semibold">Save</legend>
      {romm && <p role="status" className="mb-2 text-xs text-dim">Not in step with RomM: {romm}</p>}
      <ul className="grid max-h-76 grid-cols-2 gap-2 overflow-y-auto">
        {saves.map((s) => (
          <li key={s.id}>
            <label className={`${card(s.id === value)} cursor-pointer`}>
              <input type="radio" name="save" className="sr-only" checked={s.id === value} onChange={() => pick(s.id)} />
              {s.picture ? (
                <img src={saveUrl(gameId, s.id, `picture?v=${s.picture}`)} alt="" loading="lazy" className="aspect-3/2 w-full bg-black object-contain" />
              ) : (
                <span className="grid aspect-3/2 w-full place-content-center bg-cover text-xs text-dim">No picture yet</span>
              )}
              <span className="block px-2.5 py-2">
                <span className="block truncate text-sm font-medium" title={s.name}>{s.name}</span>
                <span className="block text-xs text-dim">{s.modified ? when(s.modified) : "Nothing saved yet"}</span>
              </span>
              {s.active && saves.length > 1 && <span className="absolute top-1.5 left-1.5 rounded-full bg-black/75 px-2 py-0.5 text-[11px] text-white">Last used</span>}
            </label>
          </li>
        ))}
        <li>
          <label className={`${card(value === NEW_SAVE)} grid h-full min-h-28 place-content-center justify-items-center gap-1 p-3 text-center ${saves.length < limit ? "cursor-pointer" : "opacity-50"}`}>
            <input type="radio" name="save" className="sr-only" disabled={saves.length >= limit} checked={value === NEW_SAVE} onChange={() => pick(NEW_SAVE)} />
            <Icon name="added" className="size-7" />
            <span className="text-sm font-medium">New save</span>
            <span className="text-xs text-dim">{saves.length < limit ? "Start from the beginning" : `Up to ${limit} per game`}</span>
          </label>
        </li>
      </ul>
      {chosen && editing === null && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5 text-sm">
          <button type="button" className="btn btn-plain min-h-9 px-3" onClick={() => { setName(chosen.name); setEditing("name"); }}>
            Rename
          </button>
          {chosen.modified && (
            <a className="btn btn-plain min-h-9 px-3" href={saveUrl(gameId, chosen.id, "file")} download title={bytes(chosen.size)}>
              Download
            </a>
          )}
          <button type="button" className="btn btn-plain min-h-9 px-3 text-bad" onClick={() => setEditing("delete")}>
            Delete
          </button>
        </div>
      )}
      {chosen && editing === "name" && (
        <form className="mt-2 flex gap-1.5" onSubmit={(e) => void rename(e)}>
          <input className="field" aria-label="Name of the save" autoFocus required maxLength={40} value={name} onChange={(e) => setName(e.target.value)} />
          <button className="btn btn-primary" disabled={busy !== null || !name.trim()}>Save</button>
          <button type="button" className="btn btn-plain" onClick={() => setEditing(null)}>Cancel</button>
        </form>
      )}
      {chosen && editing === "delete" && (
        <div className="mt-2 space-y-2 text-sm">
          <p>Delete {chosen.name}? {chosen.modified && "A backup stays under Saves in the menu."}</p>
          <div className="flex gap-1.5">
            <button type="button" className="btn btn-danger" disabled={busy !== null} onClick={() => void remove()}>
              {busy === "delete" ? "Deleting" : "Delete save"}
            </button>
            <button type="button" className="btn btn-plain" onClick={() => setEditing(null)}>Cancel</button>
          </div>
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-sm text-bad">{error}</p>}
    </fieldset>
  );
}
