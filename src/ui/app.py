"""Phase 3 Streamlit UI — editorial split layout (architecture §10).

Calls the Phase 2 orchestrator only — no separate retrieval path.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass
from datetime import date

import streamlit as st

from src.common.config import Settings, get_settings
from src.common.constants import DISCLAIMER
from src.ingestion.embed_index import COLLECTION_NAME, open_client
from src.rag.orchestrator import AskResult, Orchestrator

PAGE_TITLE = "Mutual Fund FAQ Assistant"
SCHEME_COUNT = 10

EXAMPLE_QUESTIONS: tuple[str, ...] = (
    "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?",
    "What is the exit load for ICICI Prudential Flexi Cap Fund Direct Growth?",
    "What is the riskometer classification of HDFC Large Cap Fund Direct Growth?",
)

# Left-rail brand copy (also keeps smoke-test coverage for HDFC / ICICI / Groww).
WELCOME_SUBHEAD = (
    "Facts-only answers from 10 Groww-backed HDFC & ICICI Prudential schemes."
)
WELCOME_BODY = (
    "Ask factual questions about ten Groww-backed HDFC and "
    "ICICI Prudential schemes. Answers cover published facts such as expense "
    "ratio, exit load, riskometer, minimum SIP, and fund managers — each with "
    "one source link."
)

KB_EYEBROW = "SCHEME KNOWLEDGE BASE"
KB_HEADLINE = "Ask a factual question about any indexed scheme"
KB_BODY = (
    "Get direct, verifiable details on expense ratios, exit loads, riskometer "
    "levels, and scheme mandates—sourced strictly from official scheme documents."
)

OPERATOR_HEADLINE = "Knowledge base not ready"
OPERATOR_MESSAGE = (
    "Scheme facts or the vector index is missing or empty. "
    "Rebuild the corpus, then refresh this page."
)
INPUT_PLACEHOLDER = "Ask about expense ratio, exit load, riskometer, or benchmark..."
INPUT_UNAVAILABLE = "Chat unavailable while knowledge base is not ready..."
ASK_LABEL = "Ask"

_FACTS_NAME = "scheme_facts.json"

_SHORT_EXAMPLES: dict[str, str] = {
    EXAMPLE_QUESTIONS[1]: "Exit load for ICICI Prudential Flexi Cap Fund Direct Growth",
    EXAMPLE_QUESTIONS[2]: "Riskometer classification of HDFC Large Cap Fund Direct Growth",
}


@dataclass(frozen=True)
class ChatTurn:
    role: str  # "user" | "assistant"
    text: str
    source_url: str | None = None
    last_updated: date | None = None
    label: str | None = None


def knowledge_base_status(settings: Settings | None = None) -> str | None:
    """Return an operator message when the KB is missing/empty; else None."""
    active = settings if settings is not None else get_settings()
    facts_path = active.structured_dir / _FACTS_NAME
    if not facts_path.is_file():
        return OPERATOR_MESSAGE
    try:
        rows = json.loads(facts_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return OPERATOR_MESSAGE
    if not isinstance(rows, list) or len(rows) == 0:
        return OPERATOR_MESSAGE

    try:
        client = open_client(active.vectorstore_dir)
        names = {item.name for item in client.list_collections()}
        if COLLECTION_NAME not in names:
            return OPERATOR_MESSAGE
        collection = client.get_collection(name=COLLECTION_NAME)
        if collection.count() <= 0:
            return OPERATOR_MESSAGE
    except Exception:
        return OPERATOR_MESSAGE
    return None


def indexed_scheme_count(settings: Settings | None = None) -> int:
    """How many scheme rows are in scheme_facts.json (0 if unreadable)."""
    active = settings if settings is not None else get_settings()
    path = active.structured_dir / _FACTS_NAME
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return 0
    return len(rows) if isinstance(rows, list) else 0


def answer_label(intent: str) -> str:
    if intent == "factual_scheme":
        return "Factual Answer"
    if intent == "performance":
        return "Performance Redirect"
    return "Refusal"


def display_badge(label: str | None) -> tuple[str, str]:
    """Return (css_modifier, visible badge text) for the editorial answer card."""
    if label == "Factual Answer":
        return "", "● Factual Answer"
    if label == "Performance Redirect":
        return " mf-badge-redirect", "PERFORMANCE · REDIRECT"
    return " mf-badge-refuse", "OUT OF SCOPE · FACTS-ONLY ASSISTANT"


def turn_from_result(result: AskResult) -> ChatTurn:
    return ChatTurn(
        role="assistant",
        text=result.answer.body,
        source_url=str(result.answer.source_url),
        last_updated=result.answer.last_updated,
        label=answer_label(result.intent),
    )


def ask_question(orchestrator: Orchestrator, question: str) -> AskResult:
    """Thin wrapper so tests can patch a single entry point."""
    return orchestrator.ask(question)


@st.cache_resource(show_spinner="Loading knowledge base…")
def get_orchestrator() -> Orchestrator:
    """Load resolver + facts + MiniLM/Chroma once per process."""
    return Orchestrator()


def _inject_css() -> None:
    st.markdown(
        """
<style>
  @import url('https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&display=swap');

  :root {
    --ed-teal: #0f9d8a;
    --ed-teal-deep: #0b7d6e;
    --ed-mint-top: #dff7f1;
    --ed-mint-bottom: #c8efe6;
    --ed-ink: #14201e;
    --ed-muted: #5f736f;
    --ed-line: #d7e6e2;
    --ed-warn-bg: #f6ecdf;
    --ed-warn-border: #e4c9a4;
    --ed-warn-text: #7a5730;
    --ed-refuse-bg: #f7f8f8;
    --ed-refuse-line: #e1e6e4;
    --ed-refuse-badge-bg: #eceeed;
    --ed-refuse-badge-text: #5c6a67;
    --ed-user: #eef4f3;
  }

  html, body, [class*="css"] {
    font-family: "Manrope", "Segoe UI", sans-serif;
    color: var(--ed-ink);
  }

  .stApp { background: #ffffff; }
  #MainMenu, footer, header { visibility: hidden; }
  div[data-testid="stToolbar"] { display: none; }
  .block-container {
    padding: 0.6rem 0.8rem 1rem !important;
    max-width: 100% !important;
  }

  .ed-rail {
    background: linear-gradient(165deg, var(--ed-mint-top) 0%, var(--ed-mint-bottom) 100%);
    border: 1px solid #c5e4dc;
    border-radius: 1.1rem;
    min-height: calc(100vh - 1.6rem);
    padding: 1.8rem 1.6rem 1.2rem;
    display: flex;
    flex-direction: column;
  }
  .ed-main {
    min-height: calc(100vh - 1.6rem);
    padding: 1.4rem 1.2rem 0.4rem 0.6rem;
    display: flex;
    flex-direction: column;
  }

  .ed-mark {
    width: 2.1rem;
    height: 2.1rem;
    border-radius: 0.55rem;
    background: linear-gradient(145deg, #2bbfaa, #0c8f7e);
    display: grid;
    place-items: center;
    color: white;
    font-size: 1rem;
    margin-bottom: 1.5rem;
  }
  .ed-brand-title {
    font-size: clamp(1.7rem, 2.4vw, 2.4rem);
    line-height: 1.12;
    font-weight: 800;
    letter-spacing: -0.03em;
    margin: 0 0 0.8rem;
  }
  .ed-brand-sub {
    color: var(--ed-muted);
    font-size: 1rem;
    line-height: 1.5;
    max-width: 22rem;
    margin: 0 0 1.15rem;
  }
  .ed-disclaimer {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    background: var(--ed-warn-bg);
    color: var(--ed-warn-text);
    border: 1px solid var(--ed-warn-border);
    border-radius: 0.55rem;
    padding: 0.45rem 0.75rem;
    font-size: 0.86rem;
    font-weight: 650;
  }
  .ed-rail-grow { flex: 1; }
  .ed-session {
    margin-top: 1.4rem;
    padding-top: 0.85rem;
    border-top: 1px solid #b7ddd4;
    color: #6d827e;
    font-size: 0.82rem;
  }

  .ed-eyebrow {
    color: var(--ed-teal-deep);
    font-size: 0.78rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    margin: 0.2rem 0 0.85rem;
  }
  .ed-eyebrow::before {
    content: "";
    display: inline-block;
    width: 0.45rem;
    height: 0.45rem;
    margin-right: 0.45rem;
    border-radius: 999px;
    background: var(--ed-teal);
    vertical-align: 0.05rem;
  }
  .ed-panel-title {
    font-size: clamp(1.4rem, 2.1vw, 1.85rem);
    font-weight: 800;
    letter-spacing: -0.025em;
    line-height: 1.2;
    margin: 0 0 0.55rem;
  }
  .ed-panel-copy {
    color: var(--ed-muted);
    font-size: 0.98rem;
    line-height: 1.55;
    max-width: 40rem;
    margin: 0 0 1.25rem;
  }

  .ed-user {
    background: var(--ed-user);
    color: var(--ed-ink);
    border-radius: 1rem 1rem 0.35rem 1rem;
    padding: 0.85rem 1rem;
    margin: 0.35rem 0 0.85rem auto;
    max-width: 82%;
    line-height: 1.45;
    font-weight: 500;
  }
  .ed-assistant {
    background: #ffffff;
    border: 1px solid var(--ed-line);
    border-left: 4px solid var(--ed-teal);
    border-radius: 0.85rem;
    padding: 1rem 1.1rem;
    margin: 0.25rem 0 1rem;
    max-width: 95%;
    box-shadow: 0 8px 24px rgba(20, 32, 30, 0.04);
  }
  /* Refusal matches Stitch editorial-03: flat cool grey, no teal rail. */
  .ed-assistant.ed-refuse {
    background: var(--ed-refuse-bg);
    border: 1px solid var(--ed-refuse-line);
    border-left: 1px solid var(--ed-refuse-line);
    box-shadow: none;
  }
  .ed-badge {
    display: inline-block;
    font-size: 0.72rem;
    font-weight: 750;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--ed-teal-deep);
    background: #e5f6f2;
    border-radius: 999px;
    padding: 0.2rem 0.6rem;
    margin-bottom: 0.55rem;
  }
  .ed-badge.mf-badge-refuse {
    color: var(--ed-refuse-badge-text);
    background: var(--ed-refuse-badge-bg);
  }
  .ed-badge.mf-badge-redirect {
    color: #0b7d6e;
    background: #e5f6f2;
  }
  .ed-answer-body {
    line-height: 1.55;
    margin-bottom: 0.7rem;
  }
  .ed-source a {
    color: var(--ed-teal-deep);
    font-weight: 650;
    text-decoration: none;
  }
  .ed-source a:hover { text-decoration: underline; }
  .ed-divider {
    border: none;
    border-top: 1px solid var(--ed-line);
    margin: 0.75rem 0 0.45rem;
  }
  .ed-footer-date {
    color: var(--ed-muted);
    font-size: 0.82rem;
  }

  .ed-operator {
    text-align: center;
    border: 1.5px solid var(--ed-warn-border);
    background: #fff8ef;
    border-radius: 1rem;
    padding: 2.1rem 1.5rem;
    margin: 3rem auto 1.2rem;
    max-width: 28rem;
  }
  .ed-operator-icon {
    width: 2.4rem;
    height: 2.4rem;
    margin: 0 auto 0.75rem;
    border-radius: 0.55rem;
    background: #f0d7b8;
    color: #8a5a28;
    display: grid;
    place-items: center;
    font-weight: 800;
  }
  .ed-operator h2 {
    margin: 0 0 0.45rem;
    font-size: 1.3rem;
  }
  .ed-operator p {
    color: var(--ed-muted);
    margin: 0;
    line-height: 1.5;
  }

  .ed-try {
    color: var(--ed-muted);
    font-size: 0.75rem;
    font-weight: 750;
    letter-spacing: 0.08em;
    margin: 0.4rem 0 0.55rem;
  }

  div[data-testid="stButton"] > button {
    border: 1px solid var(--ed-line);
    border-left: 4px solid var(--ed-teal);
    background: white;
    color: var(--ed-ink);
    text-align: left;
    justify-content: flex-start;
    padding: 0.95rem 1rem;
    border-radius: 0.85rem;
    font-weight: 550;
    box-shadow: 0 6px 18px rgba(20, 32, 30, 0.04);
  }
  div[data-testid="stButton"] > button:hover {
    border-color: var(--ed-teal);
    background: #f3fbf9;
    color: var(--ed-ink);
  }

  div[data-testid="stForm"] {
    border: 1px solid var(--ed-line);
    border-radius: 999px;
    padding: 0.35rem 0.35rem 0.35rem 1rem;
    background: #fff;
    box-shadow: 0 10px 28px rgba(20, 32, 30, 0.05);
    margin-top: 1rem;
  }
  /* Flatten Streamlit's nested text-input chrome inside the pill. */
  div[data-testid="stForm"] [data-testid="stTextInput"],
  div[data-testid="stForm"] [data-testid="stTextInput"] > div,
  div[data-testid="stForm"] [data-testid="stTextInputRootElement"],
  div[data-testid="stForm"] .react-aria-TextField {
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    outline: none !important;
  }
  div[data-testid="stForm"] [data-testid="stTextInputRootElement"]:focus,
  div[data-testid="stForm"] [data-testid="stTextInputRootElement"]:focus-within,
  div[data-testid="stForm"] [data-testid="stTextInputRootElement"]:hover {
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    outline: none !important;
  }
  div[data-testid="stForm"] [data-testid="stTextInput"] input,
  div[data-testid="stForm"] [data-testid="stTextInputField"] {
    border: none !important;
    background: transparent !important;
    box-shadow: none !important;
    outline: none !important;
    caret-color: var(--ed-teal) !important;
  }
  div[data-testid="stForm"] [data-testid="stTextInputField"]:focus {
    border: none !important;
    box-shadow: none !important;
    outline: none !important;
  }
  /* Hide Streamlit's "Press Enter to submit form" overlay — it overlaps typed text. */
  div[data-testid="stForm"] [data-testid="InputInstructions"],
  div[data-testid="stForm"] [data-testid="stTextInputRootElement"] > div:not(:has(input)) {
    display: none !important;
  }
  /* Streamlit 1.67+ uses stFormSubmitButton, not stButton, for form CTAs. */
  div[data-testid="stFormSubmitButton"] button,
  button[data-testid="stBaseButton-secondaryFormSubmit"],
  button[data-testid="stBaseButton-primaryFormSubmit"] {
    border: none !important;
    border-left: none !important;
    background: var(--ed-teal) !important;
    color: #ffffff !important;
    font-weight: 750 !important;
    justify-content: center !important;
    text-align: center !important;
    border-radius: 999px !important;
    min-height: 2.6rem;
    box-shadow: none !important;
    padding: 0.55rem 1.2rem !important;
  }
  div[data-testid="stFormSubmitButton"] button:hover,
  button[data-testid="stBaseButton-secondaryFormSubmit"]:hover,
  button[data-testid="stBaseButton-primaryFormSubmit"]:hover {
    background: var(--ed-teal-deep) !important;
    color: #ffffff !important;
    border-color: transparent !important;
  }
  div[data-testid="stFormSubmitButton"] button:disabled,
  button[data-testid="stBaseButton-secondaryFormSubmit"]:disabled,
  button[data-testid="stBaseButton-primaryFormSubmit"]:disabled {
    background: #c5d4d1 !important;
    color: #f5f8f7 !important;
  }

  @media (max-width: 900px) {
    .ed-rail, .ed-main { min-height: auto; }
    .ed-main { padding-left: 0.2rem; padding-right: 0.2rem; }
  }
</style>
        """,
        unsafe_allow_html=True,
    )


def _render_brand_rail(scheme_count: int, *, ready: bool) -> None:
    footer = (
        f"{scheme_count} schemes indexed · Ephemeral session"
        if ready
        else "Index unavailable · Ephemeral session"
    )
    st.markdown(
        f"""
<div class="ed-rail">
  <div class="ed-mark">🌿</div>
  <h1 class="ed-brand-title">{html.escape(PAGE_TITLE)}</h1>
  <p class="ed-brand-sub">{html.escape(WELCOME_SUBHEAD)}</p>
  <div class="ed-disclaimer">ⓘ {html.escape(DISCLAIMER)}</div>
  <div class="ed-rail-grow"></div>
  <div class="ed-session">{html.escape(footer)}</div>
</div>
        """,
        unsafe_allow_html=True,
    )


def _render_home_panel() -> None:
    st.markdown(
        f"""
<div class="ed-eyebrow">{html.escape(KB_EYEBROW)}</div>
<h2 class="ed-panel-title">{html.escape(KB_HEADLINE)}</h2>
<p class="ed-panel-copy">{html.escape(KB_BODY)}</p>
        """,
        unsafe_allow_html=True,
    )


def _render_operator_error() -> None:
    st.markdown(
        f"""
<div class="ed-operator">
  <div class="ed-operator-icon">▣</div>
  <h2>{html.escape(OPERATOR_HEADLINE)}</h2>
  <p>{html.escape(OPERATOR_MESSAGE)}</p>
</div>
        """,
        unsafe_allow_html=True,
    )
    if st.button("Refresh page", key="refresh_kb"):
        st.rerun()


def _render_turn(turn: ChatTurn) -> None:
    if turn.role == "user":
        st.markdown(
            f'<div class="ed-user">{html.escape(turn.text)}</div>',
            unsafe_allow_html=True,
        )
        return

    modifier, badge_text = display_badge(turn.label)
    refuse_class = " ed-refuse" if turn.label == "Refusal" else ""
    source = ""
    if turn.source_url:
        host_path = turn.source_url.removeprefix("https://").removeprefix("http://")
        if turn.label == "Factual Answer":
            source = (
                f'<div class="ed-source">'
                f'<a href="{html.escape(turn.source_url)}" target="_blank" '
                f'rel="noopener noreferrer">{html.escape(host_path)} ↗</a></div>'
            )
        else:
            source = (
                f'<hr class="ed-divider" />'
                f'<div class="ed-source">For official guidance, see: '
                f'<a href="{html.escape(turn.source_url)}" target="_blank" '
                f'rel="noopener noreferrer">{html.escape(turn.source_url)} ↗</a></div>'
            )
    footer = ""
    if turn.last_updated is not None and turn.label == "Factual Answer":
        footer = (
            f'<hr class="ed-divider" />'
            f'<div class="ed-footer-date">'
            f"Last updated from sources: {turn.last_updated.isoformat()}"
            f"</div>"
        )
    st.markdown(
        f"""
<div class="ed-assistant{refuse_class}">
  <div class="ed-badge{modifier}">{html.escape(badge_text)}</div>
  <div class="ed-answer-body">{html.escape(turn.text)}</div>
  {source}
  {footer}
</div>
        """,
        unsafe_allow_html=True,
    )


def _ensure_session() -> None:
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "pending_question" not in st.session_state:
        st.session_state.pending_question = None


def _append_exchange(question: str, result: AskResult) -> None:
    messages: list[ChatTurn] = list(st.session_state.messages)
    messages.append(ChatTurn(role="user", text=question))
    messages.append(turn_from_result(result))
    st.session_state.messages = messages


def _submit(question: str, orchestrator: Orchestrator) -> None:
    text = (question or "").strip()
    if not text:
        return
    result = ask_question(orchestrator, text)
    _append_exchange(text, result)


def _render_examples(questions: list[str], *, short: bool = False) -> None:
    if short:
        st.markdown('<div class="ed-try">TRY ASKING</div>', unsafe_allow_html=True)
    for index, question in enumerate(questions):
        label = _SHORT_EXAMPLES.get(question, question) if short else question
        key = f"example_short_{index}" if short else f"example_{index}"
        if st.button(label, key=key, use_container_width=True):
            st.session_state.pending_question = question
            st.rerun()


def _render_ask_form(*, disabled: bool = False) -> str | None:
    with st.form("ask_form", clear_on_submit=not disabled):
        cols = st.columns([5, 1])
        with cols[0]:
            question = st.text_input(
                "Question",
                placeholder=INPUT_UNAVAILABLE if disabled else INPUT_PLACEHOLDER,
                disabled=disabled,
                label_visibility="collapsed",
            )
        with cols[1]:
            submitted = st.form_submit_button(
                ASK_LABEL,
                type="primary",
                use_container_width=True,
                disabled=disabled,
            )
    if submitted and not disabled:
        return question
    return None


def main() -> None:
    st.set_page_config(page_title=PAGE_TITLE, page_icon="🌿", layout="wide")
    _inject_css()
    _ensure_session()

    settings = get_settings()
    operator_error = knowledge_base_status(settings)
    ready = operator_error is None
    scheme_count = indexed_scheme_count(settings) if ready else 0

    left, right = st.columns([0.95, 1.35], gap="medium")

    with left:
        _render_brand_rail(scheme_count or SCHEME_COUNT, ready=ready)

    with right:
        st.markdown('<div class="ed-main">', unsafe_allow_html=True)
        if not ready:
            _render_operator_error()
            _render_ask_form(disabled=True)
            st.markdown("</div>", unsafe_allow_html=True)
            return

        orchestrator = get_orchestrator()
        messages: list[ChatTurn] = list(st.session_state.messages)

        if not messages:
            _render_home_panel()
            _render_examples(list(EXAMPLE_QUESTIONS), short=False)
        else:
            for turn in messages:
                _render_turn(turn)
            asked = {turn.text for turn in messages if turn.role == "user"}
            remaining = [q for q in EXAMPLE_QUESTIONS if q not in asked]
            if remaining:
                _render_examples(remaining, short=True)

        pending = st.session_state.pending_question
        if pending:
            st.session_state.pending_question = None
            with st.spinner("Looking up scheme facts…"):
                _submit(pending, orchestrator)
            st.rerun()

        question = _render_ask_form(disabled=False)
        if question:
            _submit(question, orchestrator)
            st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)


if __name__ == "__main__":
    main()
