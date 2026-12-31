import { useEffect, useState } from "react";
import type { Session } from "../api";

/** Counts down until the server closes the game. Any input makes it go away, see activity.ts. */
export default function InactiveWarning({ mine }: { mine: Session }) {
  const [end, setEnd] = useState(() => Date.now() + (mine.closes_in ?? 0) * 1000);
  const [now, setNow] = useState(() => Date.now());
  // `mine` is new with every message from the server.
  useEffect(() => setEnd(Date.now() + (mine.closes_in ?? 0) * 1000), [mine]);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, []);
  const left = Math.max(0, Math.round((end - now) / 1000));
  return (
    <div className="absolute inset-0 z-20 grid place-items-center bg-black/70 p-4">
      <div role="alertdialog" aria-labelledby="inactive" aria-describedby="inactive-note" className="card max-w-sm space-y-3 text-center">
        <h2 id="inactive" className="text-[17px] font-semibold">
          Are you still there?
        </h2>
        <p className="text-4xl font-semibold tabular-nums" aria-hidden>
          {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}
        </p>
        <p id="inactive-note" className="text-sm text-dim">
          {mine.save || !mine.guest ? "Your game closes when the time is up. Only what you saved inside it is kept." : "You leave this game when the time is up."} Press or move anything to keep playing.
        </p>
        <button type="button" className="btn btn-primary">
          I'm here
        </button>
      </div>
    </div>
  );
}
