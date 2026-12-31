import { useState, type FormEvent } from "react";
import { CONSOLES, uploadSave, type Game, type Platform } from "../api";
import { labels } from "../versions";
import SavePicker from "./SavePicker";
import { Modal, useAction } from "./ui";

const SRM = (Object.keys(CONSOLES) as Platform[]).filter((id) => CONSOLES[id].save === ".srm");
const words = (text: string) => new Set(text.toLowerCase().normalize("NFD").match(/[a-z0-9]{2,}/g) ?? []);

/** The game whose name shares the most words with a save's file name. */
function guess(file: string, games: Game[]): number | null {
  const wanted = words(file.replace(/\.[^.]+$/, ""));
  const kinds: Platform[] | null = /\.srm$/i.test(file) ? SRM : /\.flash$/i.test(file) ? ["ngp", "ngpc"] : /\.(mcr|mcd|gme|vmp)$/i.test(file) ? ["psx"] : /\.(dsv|duc)$/i.test(file) ? ["nds"] : /\.zip$/i.test(file) ? ["3ds", "wii"] : null;
  let best: number | null = null;
  let score = 1; // one shared word is not enough
  for (const game of games) {
    if (kinds && !kinds.includes(game.platform)) continue;
    const have = words(`${game.name} ${game.file.replace(/\.[^.]+$/, "")}`);
    const shared = [...wanted].filter((w) => have.has(w)).length;
    if (shared > score) [best, score] = [game.id, shared];
  }
  return best;
}

export default function SavesModal({ games, onClose }: { games: Game[]; onClose: () => void }) {
  const ready = games.filter((g) => g.status === "ready");
  const [file, setFile] = useState<File | null>(null);
  const [gameId, setGameId] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [beside, setBeside] = useState(false);
  const [uploads, setUploads] = useState(0); // reloads the list below
  const { busy, error, run, clearError } = useAction();

  const choose = (picked: File | null) => {
    setFile(picked);
    setDone(null);
    clearError();
    const match = picked && guess(picked.name, ready);
    if (match) setGameId(String(match));
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const game = ready.find((g) => String(g.id) === gameId);
    if (!file || !game) return;
    setDone(null);
    await run("upload", async () => {
      const { backup } = await uploadSave(game.id, file, beside ? file.name.replace(/\.[^.]+$/, "") : null);
      setUploads((n) => n + 1);
      setDone(beside ? `The save was added. Choose it when you press Play on ${game.name}.` : `${game.name} will use this save from its next start.${backup ? " Your previous save was backed up." : ""}`);
    });
  };

  return (
    <Modal title="Your saves" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4 text-sm">
        <h3 className="text-base font-semibold">Upload a save</h3>
        <p className="text-dim">
          Use a save from a flashcard, a modded console, or another emulator. DS games take raw saves (.sav), DeSmuME .dsv and
          Action Replay .duc files. SNES, N64, GBA and Game Boy games take .srm files. PlayStation games
          take memory cards (.srm, .mcr, .mcd, .gme or .vmp). 3DS and Wii games take a zip of the game's save folder in Azahar,
          Citra or Dolphin.
        </p>
        <label className="block">
          <span className="mb-1 block text-dim">Save file</span>
          {/* No type filter: phones grey out files they do not recognise. */}
          <input
            type="file"
            required
            className="field py-2 file:mr-3 file:rounded file:border-0 file:bg-raised file:px-3 file:py-1 file:text-ink"
            onChange={(e) => choose(e.target.files?.[0] ?? null)}
          />
        </label>
        <label className="block">
          <span className="mb-1 block text-dim">Game</span>
          <select
            required
            className="field"
            value={gameId}
            onChange={(e) => {
              setGameId(e.target.value);
              setDone(null);
              clearError();
            }}
          >
            <option value="">Choose a game</option>
            {ready.map((g) => {
              const versions = ready.filter((o) => o.group === g.group);
              return (
                <option key={g.id} value={g.id}>
                  {g.name} ({CONSOLES[g.platform].short}
                  {versions.length > 1 && `, ${labels(versions).get(g.id)}`})
                </option>
              );
            })}
          </select>
        </label>
        <label className="flex min-h-10 items-center gap-3">
          <input type="checkbox" className="size-4 shrink-0 accent-touch" checked={beside} onChange={(e) => setBeside(e.target.checked)} />
          Keep my current save, and add this one next to it
        </label>
        {!beside && <p className="text-dim">This replaces the save you used last for that game. The old one is backed up first.</p>}
        {error && <p role="alert" className="text-bad">{error}</p>}
        {done && <p role="status" className="text-touch">{done}</p>}
        <button className="btn btn-primary" disabled={busy !== null || !file || !gameId}>
          {busy === "upload" ? "Uploading" : "Upload save"}
        </button>
      </form>
      <section className="mt-6 border-t border-line pt-4">
        <h3 className="mb-3 font-semibold">Download saves</h3>
        <SavePicker key={uploads} />
      </section>
    </Modal>
  );
}
