"use client";

import { useState, type FormEvent } from "react";
import {
  ASK_LABEL,
  INPUT_PLACEHOLDER,
  INPUT_UNAVAILABLE,
} from "@/lib/copy";

type AskFormProps = {
  disabled?: boolean;
  busy?: boolean;
  onAsk?: (question: string) => void;
};

export function AskForm({ disabled = false, busy = false, onAsk }: AskFormProps) {
  const [value, setValue] = useState("");

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (disabled || busy || !onAsk) return;
    const text = value.trim();
    if (!text) return;
    onAsk(text);
    setValue("");
  }

  return (
    <form className="ed-form" onSubmit={handleSubmit}>
      <input
        type="text"
        name="question"
        autoComplete="off"
        maxLength={1000}
        value={value}
        disabled={disabled || busy}
        placeholder={disabled ? INPUT_UNAVAILABLE : INPUT_PLACEHOLDER}
        onChange={(event) => setValue(event.target.value)}
        aria-label="Question"
      />
      <button
        type="submit"
        className="ed-ask"
        disabled={disabled || busy || !value.trim()}
      >
        {ASK_LABEL}
      </button>
    </form>
  );
}
