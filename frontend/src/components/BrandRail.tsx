import { DISCLAIMER, PAGE_TITLE, WELCOME_SUBHEAD } from "@/lib/copy";

type BrandRailProps = {
  schemeCount: number;
  ready: boolean;
};

export function BrandRail({ schemeCount, ready }: BrandRailProps) {
  const footer = ready
    ? `${schemeCount} schemes indexed · Ephemeral session`
    : "Index unavailable · Ephemeral session";

  return (
    <aside className="ed-rail">
      <div className="ed-mark" aria-hidden>
        🌿
      </div>
      <h1 className="ed-brand-title">{PAGE_TITLE}</h1>
      <p className="ed-brand-sub">{WELCOME_SUBHEAD}</p>
      <div className="ed-disclaimer">ⓘ {DISCLAIMER}</div>
      <div className="ed-rail-grow" />
      <div className="ed-session">{footer}</div>
    </aside>
  );
}
