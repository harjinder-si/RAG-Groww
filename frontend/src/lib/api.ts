/** Client for the Railway FastAPI backend. Secrets stay off this package. */

export const DEFAULT_API_BASE_URL =
  "https://thriving-fulfillment-production-3a3173db.up.railway.app";

export const OPERATOR_MESSAGE =
  "Scheme facts or the vector index is missing or empty. Rebuild the corpus, then refresh this page.";

export const ASK_TIMEOUT_MS = 60_000;

export type ReadyResponse = {
  ready: boolean;
  schemes: number;
  chunks: number;
  detail: string | null;
};

export type AskResponse = {
  intent: string;
  retrieval_mode: string;
  validated: boolean;
  body: string;
  source_url: string;
  last_updated: string;
  formatted_text: string;
};

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function getApiBaseUrl(): string {
  const raw = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  if (!raw) return DEFAULT_API_BASE_URL;
  return raw.replace(/\/$/, "");
}

async function parseErrorDetail(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as { detail?: unknown };
    if (typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
  } catch {
    /* ignore non-JSON bodies */
  }
  return response.statusText || "Request failed";
}

export async function fetchReady(signal?: AbortSignal): Promise<ReadyResponse> {
  const response = await fetch(`${getApiBaseUrl()}/ready`, {
    method: "GET",
    signal,
    cache: "no-store",
  });
  if (!response.ok) {
    throw new ApiError(response.status, await parseErrorDetail(response));
  }
  return (await response.json()) as ReadyResponse;
}

export async function askQuestion(
  question: string,
  signal?: AbortSignal,
): Promise<AskResponse> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), ASK_TIMEOUT_MS);
  const onAbort = () => controller.abort();
  signal?.addEventListener("abort", onAbort);

  try {
    const response = await fetch(`${getApiBaseUrl()}/api/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
      signal: controller.signal,
      cache: "no-store",
    });
    if (!response.ok) {
      const detail = await parseErrorDetail(response);
      throw new ApiError(
        response.status,
        response.status === 503 ? detail || OPERATOR_MESSAGE : detail,
      );
    }
    return (await response.json()) as AskResponse;
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener("abort", onAbort);
  }
}
