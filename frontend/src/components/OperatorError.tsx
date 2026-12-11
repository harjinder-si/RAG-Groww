import { OPERATOR_HEADLINE } from "@/lib/copy";

type OperatorErrorProps = {
  message: string;
  onRefresh: () => void;
};

export function OperatorError({ message, onRefresh }: OperatorErrorProps) {
  return (
    <div className="ed-operator" role="alert">
      <div className="ed-operator-icon" aria-hidden>
        ▣
      </div>
      <h2>{OPERATOR_HEADLINE}</h2>
      <p>{message}</p>
      <button type="button" className="ed-refresh" onClick={onRefresh}>
        Refresh page
      </button>
    </div>
  );
}
