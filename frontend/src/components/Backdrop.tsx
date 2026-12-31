import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { coverUrl } from "../api";

let current: number | null = null;
let timer = 0;
const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/** Put a game's cover behind the page, or null for the plain one. Waits, so sweeping over covers does not flicker. */
export function setBackdrop(id: number | null, delay = 200) {
  window.clearTimeout(timer);
  timer = window.setTimeout(() => {
    if (current === id) return;
    current = id;
    listeners.forEach((l) => l());
  }, delay);
}

const FADE = 900; // as in index.css
const MOST = 4;

interface Layer {
  key: number;
  id: number | null;
}

/** A blurred cover behind the page, dimmed so text stays readable. */
export default function Backdrop() {
  const id = useSyncExternalStore(subscribe, () => current);
  // Every change puts a new layer on top that fades in over whatever is showing, even over
  // a fade that is still going on. The ones below go once it covers them.
  const [layers, setLayers] = useState<Layer[]>([]);
  const top = useRef<Layer>({ key: 0, id: null });
  useEffect(() => {
    let wanted = true;
    const show = (next: number | null) => {
      if (!wanted || top.current.id === next) return;
      const layer = { key: top.current.key + 1, id: next };
      top.current = layer;
      setLayers((old) => [...old, layer].slice(-MOST));
      window.setTimeout(() => setLayers((old) => old.filter((l) => l.key >= layer.key)), FADE + 100);
    };
    if (id === null) show(null);
    else {
      // The old picture stays until the new one can be drawn.
      const image = new Image();
      image.src = coverUrl(id);
      image.decode().then(
        () => show(id),
        () => show(null),
      );
    }
    return () => {
      wanted = false;
    };
  }, [id]);
  return (
    <div aria-hidden className="pointer-events-none fixed inset-x-0 top-0 -z-10 h-lvh overflow-hidden">
      <div className="backdrop-plain absolute inset-0" />
      {layers.map((l) =>
        l.id === null ? (
          <div key={l.key} className="backdrop-plain backdrop-in absolute inset-0" />
        ) : (
          <div key={l.key} className="backdrop-in absolute inset-0 overflow-hidden">
            <img src={coverUrl(l.id)} alt="" className="size-full scale-110 object-cover object-[center_20%] blur-[28px] brightness-[0.45]" />
          </div>
        ),
      )}
      <div className="absolute inset-0 bg-[linear-gradient(to_right,rgb(7_7_15/0.65),rgb(7_7_15/0.35)_55%,rgb(7_7_15/0.5)),linear-gradient(to_bottom,rgb(7_7_15/0.1),transparent_35%,rgb(7_7_15/0.7))]" />
    </div>
  );
}
