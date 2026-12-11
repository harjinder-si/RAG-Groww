import { SHORT_EXAMPLES } from "@/lib/copy";

type ExampleQuestionsProps = {
  questions: readonly string[];
  short?: boolean;
  disabled?: boolean;
  onSelect: (question: string) => void;
};

export function ExampleQuestions({
  questions,
  short = false,
  disabled = false,
  onSelect,
}: ExampleQuestionsProps) {
  if (questions.length === 0) return null;

  return (
    <div className="ed-examples">
      {short ? <div className="ed-try">TRY ASKING</div> : null}
      {questions.map((question) => {
        const label =
          short && SHORT_EXAMPLES[question] ? SHORT_EXAMPLES[question] : question;
        return (
          <button
            key={question}
            type="button"
            className="ed-example"
            disabled={disabled}
            onClick={() => onSelect(question)}
          >
            {label}
          </button>
        );
      })}
    </div>
  );
}
