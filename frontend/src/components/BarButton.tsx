import type { ButtonHTMLAttributes } from "react";
import Icon, { type IconName } from "./Icon";

interface BarButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  icon: IconName;
  label: string;
  count?: number;
  primary?: boolean;
}

/** An icon whose label appears below it on hover or keyboard focus. */
export default function BarButton({ icon, label, count = 0, primary = false, ...button }: BarButtonProps) {
  return (
    <div className="group relative">
      <button {...button} aria-label={count ? `${label}, ${count} unread` : label} className={`btn px-2! sm:px-2.5! ${primary ? "btn-primary" : "btn-plain"}`}>
        <Icon name={icon} solid={icon === "stop"} />
        {/* Touch screens have no hover, and ending the game by mistake is costly. */}
        {primary && <span className="pointer-fine:hidden">{label.replace(" & save", "").replace("Save & exit", "Exit").replace(/^(Leave game|Stop watching)$/, "Leave")}</span>}
      </button>
      {count > 0 && (
        <span aria-hidden className="pointer-events-none absolute -top-1 -right-1 rounded-full bg-live px-1.5 text-[11px] font-semibold">
          {count > 99 ? "99+" : count}
        </span>
      )}
      <span
        aria-hidden
        className="pointer-events-none absolute top-full left-1/2 mt-2 -translate-x-1/2 rounded-lg border border-line bg-panel px-2.5 py-1.5 text-xs font-medium whitespace-nowrap opacity-0 shadow-lg transition-opacity group-last:right-0 group-last:left-auto group-last:translate-x-0 group-has-focus-visible:opacity-100 pointer-fine:group-hover:opacity-100"
      >
        {label}
      </span>
    </div>
  );
}
