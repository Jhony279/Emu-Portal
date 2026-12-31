import { useEffect, useState, type FormEvent } from "react";
import { api, type Me } from "../api";
import { useAction } from "../components/ui";

export default function Login({ onSignedIn }: { onSignedIn: (me: Me) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [romm, setRomm] = useState(false);
  const { busy, error, run } = useAction();

  useEffect(() => {
    api<{ romm: boolean }>("/auth/options").then((o) => setRomm(o.romm), () => {});
  }, []);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run("login", async () => onSignedIn(await api<Me>("/auth/login", "POST", { username, password })));
  };

  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <form onSubmit={submit} className="glass w-full max-w-sm space-y-4 rounded-2xl px-7 py-9 shadow-2xl">
        <img src="/favicon.svg" alt="" className="mx-auto size-18 drop-shadow-[0_0_18px_rgb(139_116_232/0.5)]" />
        <h1 className="pb-2 text-center text-2xl font-bold tracking-tight">Emu-Portal</h1>
        <label className="block text-sm">
          <span className="mb-1 block text-dim">Username</span>
          <input
            className="field"
            autoFocus
            required
            autoComplete="username"
            autoCapitalize="none"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <label className="block text-sm">
          <span className="mb-1 block text-dim">Password</span>
          <input
            className="field"
            type="password"
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && (
          <p role="alert" className="text-sm text-bad">
            {error}
          </p>
        )}
        <button className="btn btn-primary w-full" disabled={busy !== null}>
          {busy ? "Signing in" : "Sign in"}
        </button>
        {romm && (
          <p className="text-sm text-dim">Use your RomM username and password, or a local Emu-Portal account.</p>
        )}
      </form>
    </main>
  );
}
