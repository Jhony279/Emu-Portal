import { useState } from "react";
import { colorStyle } from "../profile";
import { useTip } from "./Tip";

export interface AvatarProps {
  slug: string;
  name: string;
  color: number | null;
  /** Its version, or null for the first letter of the name. */
  picture: string | null;
  /** Shown instead of the picture on the server. */
  src?: string;
  className?: string;
  /** Says the name on hover, tap and keyboard focus. Without it, the name has to be next to the picture. */
  tip?: string;
}

/** A player's round picture. */
export default function Avatar({ slug, name, color, picture, src, className = "size-8 text-sm", tip }: AvatarProps) {
  const label = useTip(tip);
  const [failed, setFailed] = useState<string | null>(null);
  const url = src ?? (picture ? `/api/users/${encodeURIComponent(slug)}/picture?v=${picture}` : null);
  return (
    <span
      {...(tip ? { role: "img", "aria-label": tip, tabIndex: 0, ...label.on } : { "aria-hidden": true })}
      className={`inline-grid shrink-0 place-content-center overflow-hidden rounded-full font-bold uppercase select-none ${className}`}
      style={colorStyle(color)}
    >
      {url && failed !== url ? <img src={url} alt="" draggable={false} onError={() => setFailed(url)} className="size-full object-cover" /> : name[0]}
      {label.tip}
    </span>
  );
}
