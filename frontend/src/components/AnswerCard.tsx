import type { ReactNode } from "react";
import {
  AnswerLabel,
  displayBadge,
  displayHostPath,
} from "@/lib/copy";

export type ChatTurn =
  | { role: "user"; text: string }
  | {
      role: "assistant";
      text: string;
      sourceUrl: string | null;
      lastUpdated: string | null;
      label: AnswerLabel;
    };

type AnswerCardProps = {
  turn: ChatTurn;
};

export function AnswerCard({ turn }: AnswerCardProps) {
  if (turn.role === "user") {
    return <div className="ed-user">{turn.text}</div>;
  }

  const { modifier, text: badgeText } = displayBadge(turn.label);
  const refuseClass = turn.label === "Refusal" ? " ed-refuse" : "";
  const badgeClass = modifier ? ` ed-badge ${modifier}` : " ed-badge";

  let source: ReactNode = null;
  if (turn.sourceUrl) {
    if (turn.label === "Factual Answer") {
      source = (
        <div className="ed-source">
          <a
            href={turn.sourceUrl}
            target="_blank"
            rel="noopener noreferrer"
          >
            {displayHostPath(turn.sourceUrl)} ↗
          </a>
        </div>
      );
    } else {
      source = (
        <>
          <hr className="ed-divider" />
          <div className="ed-source">
            For official guidance, see:{" "}
            <a
              href={turn.sourceUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              {turn.sourceUrl} ↗
            </a>
          </div>
        </>
      );
    }
  }

  const footer =
    turn.lastUpdated && turn.label === "Factual Answer" ? (
      <>
        <hr className="ed-divider" />
        <div className="ed-footer-date">
          Last updated from sources: {turn.lastUpdated}
        </div>
      </>
    ) : null;

  return (
    <div className={`ed-assistant${refuseClass}`}>
      <div className={badgeClass}>{badgeText}</div>
      <div className="ed-answer-body">{turn.text}</div>
      {source}
      {footer}
    </div>
  );
}
