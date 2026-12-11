/** Product copy mirrored from src/ui/app.py (architecture §10). */

export const PAGE_TITLE = "Mutual Fund FAQ Assistant";
export const DISCLAIMER = "Facts-only. No investment advice.";
export const SCHEME_COUNT = 10;

export const EXAMPLE_QUESTIONS = [
  "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?",
  "What is the exit load for ICICI Prudential Flexi Cap Fund Direct Growth?",
  "What is the riskometer classification of HDFC Large Cap Fund Direct Growth?",
] as const;

export const SHORT_EXAMPLES: Record<string, string> = {
  [EXAMPLE_QUESTIONS[1]]:
    "Exit load for ICICI Prudential Flexi Cap Fund Direct Growth",
  [EXAMPLE_QUESTIONS[2]]:
    "Riskometer classification of HDFC Large Cap Fund Direct Growth",
};

export const WELCOME_SUBHEAD =
  "Facts-only answers from 10 Groww-backed HDFC & ICICI Prudential schemes.";

export const KB_EYEBROW = "SCHEME KNOWLEDGE BASE";
export const KB_HEADLINE = "Ask a factual question about any indexed scheme";
export const KB_BODY =
  "Get direct, verifiable details on expense ratios, exit loads, riskometer levels, and scheme mandates—sourced strictly from official scheme documents.";

export const OPERATOR_HEADLINE = "Knowledge base not ready";
export const INPUT_PLACEHOLDER =
  "Ask about expense ratio, exit load, riskometer, or benchmark...";
export const INPUT_UNAVAILABLE =
  "Chat unavailable while knowledge base is not ready...";
export const ASK_LABEL = "Ask";
export const LOOKING_UP = "Looking up scheme facts…";

export type AnswerLabel = "Factual Answer" | "Performance Redirect" | "Refusal";

export function answerLabel(intent: string): AnswerLabel {
  if (intent === "factual_scheme") return "Factual Answer";
  if (intent === "performance") return "Performance Redirect";
  return "Refusal";
}

export function displayBadge(label: AnswerLabel): {
  modifier: string;
  text: string;
} {
  if (label === "Factual Answer") {
    return { modifier: "", text: "● Factual Answer" };
  }
  if (label === "Performance Redirect") {
    return { modifier: "mf-badge-redirect", text: "PERFORMANCE · REDIRECT" };
  }
  return { modifier: "mf-badge-refuse", text: "OUT OF SCOPE · FACTS-ONLY ASSISTANT" };
}

export function displayHostPath(url: string): string {
  return url.replace(/^https?:\/\//, "");
}
