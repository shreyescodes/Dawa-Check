import { connection } from "next/server";

import { type ApiState, copy } from "./copy";

// Read at request time, so one built image works in every environment.
const DEFAULT_API_BASE_URL = "http://localhost:8010";

async function readApiState(): Promise<ApiState> {
  const base = process.env.API_BASE_URL ?? DEFAULT_API_BASE_URL;
  try {
    const response = await fetch(`${base}/readyz`, { signal: AbortSignal.timeout(2000) });
    return response.ok ? "ready" : "not-ready";
  } catch {
    return "unreachable";
  }
}

export async function ApiStatus() {
  // The status differs per request, so it must never be prerendered into the static shell.
  await connection();
  const state = await readApiState();

  // The state is in the text, not only in a colour (WCAG: colour is never the only signal).
  return (
    <p data-testid="api-status" data-state={state} role="status">
      {copy.status[state]}
    </p>
  );
}
