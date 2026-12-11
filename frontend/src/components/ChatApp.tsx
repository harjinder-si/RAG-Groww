"use client";

import { useCallback, useEffect, useState } from "react";
import {
  ApiError,
  OPERATOR_MESSAGE,
  askQuestion,
  fetchReady,
} from "@/lib/api";
import {
  EXAMPLE_QUESTIONS,
  KB_BODY,
  KB_EYEBROW,
  KB_HEADLINE,
  LOOKING_UP,
  SCHEME_COUNT,
  answerLabel,
} from "@/lib/copy";
import { AnswerCard, type ChatTurn } from "./AnswerCard";
import { AskForm } from "./AskForm";
import { BrandRail } from "./BrandRail";
import { ExampleQuestions } from "./ExampleQuestions";
import { OperatorError } from "./OperatorError";

type ReadyState =
  | { status: "loading" }
  | { status: "ready"; schemes: number }
  | { status: "not_ready"; detail: string }
  | { status: "error"; detail: string };

export function ChatApp() {
  const [readyState, setReadyState] = useState<ReadyState>({
    status: "loading",
  });
  const [messages, setMessages] = useState<ChatTurn[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const checkReady = useCallback(async () => {
    setReadyState({ status: "loading" });
    try {
      const result = await fetchReady();
      if (result.ready) {
        setReadyState({
          status: "ready",
          schemes: result.schemes || SCHEME_COUNT,
        });
      } else {
        setReadyState({
          status: "not_ready",
          detail: result.detail || OPERATOR_MESSAGE,
        });
      }
    } catch (err) {
      const detail =
        err instanceof ApiError
          ? err.message
          : "Could not reach the knowledge base API. Check NEXT_PUBLIC_API_BASE_URL and CORS.";
      setReadyState({ status: "error", detail });
    }
  }, []);

  useEffect(() => {
    void checkReady();
  }, [checkReady]);

  const submit = useCallback(async (question: string) => {
    const text = question.trim();
    if (!text) return;

    setError(null);
    setBusy(true);
    setMessages((prev) => [...prev, { role: "user", text }]);

    try {
      const result = await askQuestion(text);
      const label = answerLabel(result.intent);
      const assistant: ChatTurn = {
        role: "assistant",
        text: result.body,
        sourceUrl: result.source_url || null,
        lastUpdated: result.last_updated || null,
        label,
      };
      setMessages((prev) => [...prev, assistant]);
    } catch (err) {
      if (err instanceof ApiError && err.status === 503) {
        setReadyState({
          status: "not_ready",
          detail: err.message || OPERATOR_MESSAGE,
        });
        setMessages((prev) => prev.slice(0, -1));
      } else {
        const message =
          err instanceof Error ? err.message : "Request failed. Try again.";
        setError(message);
        setMessages((prev) => [
          ...prev,
          {
            role: "assistant",
            text: "I could not complete that lookup. Please try again in a moment.",
            sourceUrl: null,
            lastUpdated: null,
            label: "Refusal",
          },
        ]);
      }
    } finally {
      setBusy(false);
    }
  }, []);

  const isReady = readyState.status === "ready";
  const schemeCount =
    readyState.status === "ready" ? readyState.schemes : SCHEME_COUNT;
  const asked = new Set(
    messages.filter((turn) => turn.role === "user").map((turn) => turn.text),
  );
  const remainingExamples = EXAMPLE_QUESTIONS.filter((q) => !asked.has(q));

  return (
    <div className="ed-shell">
      <BrandRail schemeCount={schemeCount} ready={isReady} />
      <main className="ed-main">
        {readyState.status === "loading" ? (
          <p className="ed-status">Checking knowledge base…</p>
        ) : !isReady ? (
          <>
            <OperatorError
              message={readyState.detail}
              onRefresh={() => {
                void checkReady();
              }}
            />
            <AskForm disabled />
          </>
        ) : (
          <div className="ed-chat">
            <div className="ed-thread">
              {messages.length === 0 ? (
                <>
                  <div className="ed-eyebrow">{KB_EYEBROW}</div>
                  <h2 className="ed-panel-title">{KB_HEADLINE}</h2>
                  <p className="ed-panel-copy">{KB_BODY}</p>
                  <ExampleQuestions
                    questions={EXAMPLE_QUESTIONS}
                    disabled={busy}
                    onSelect={(q) => void submit(q)}
                  />
                </>
              ) : (
                <>
                  {messages.map((turn, index) => (
                    <AnswerCard key={`${turn.role}-${index}`} turn={turn} />
                  ))}
                  {remainingExamples.length > 0 ? (
                    <ExampleQuestions
                      questions={remainingExamples}
                      short
                      disabled={busy}
                      onSelect={(q) => void submit(q)}
                    />
                  ) : null}
                </>
              )}
              {busy ? <p className="ed-status">{LOOKING_UP}</p> : null}
              {error ? <p className="ed-error">{error}</p> : null}
            </div>
            <AskForm busy={busy} onAsk={(q) => void submit(q)} />
          </div>
        )}
      </main>
    </div>
  );
}
