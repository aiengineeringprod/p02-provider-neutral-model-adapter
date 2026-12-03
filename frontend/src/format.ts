import type { Invocation, Usage } from "./types";

/** Human-readable latency. Sub-second values stay in milliseconds for the teaching view. */
export function formatLatency(milliseconds: number | null): string {
  if (milliseconds === null || Number.isNaN(milliseconds)) return "not finished";
  if (milliseconds < 1000) return `${Math.round(milliseconds)} ms`;
  return `${(milliseconds / 1000).toFixed(2)} s`;
}

/** Share of the request budget consumed, clamped to 0-100 for a progress bar. */
export function budgetPercent(usage: Usage, tokenBudget: number): number {
  if (tokenBudget <= 0) return 0;
  return Math.min(100, Math.max(0, Math.round((usage.total_tokens / tokenBudget) * 100)));
}

export function formatTokens(usage: Usage): string {
  if (!usage.reported) return `${usage.total_tokens} (estimated, not reported)`;
  return `${usage.total_tokens} total`;
}

/** One line per attempt, e.g. "1 failed: rate_limit" or "2 succeeded". */
export function attemptLines(invocation: Invocation): string[] {
  return invocation.attempts.map((attempt) =>
    attempt.outcome === "succeeded"
      ? `Attempt ${attempt.number}: succeeded in ${formatLatency(attempt.latency_ms)}`
      : `Attempt ${attempt.number}: ${attempt.category ?? "failed"}${attempt.retryable ? `, retried after ${attempt.backoff_ms} ms` : ", not retried"}`,
  );
}

export function statusLabel(status: string): string {
  return status.replaceAll("_", " ");
}

/** The sentence shown under a status: what the caller may safely conclude. */
export function outcomeSentence(invocation: Invocation): string {
  switch (invocation.status) {
    case "succeeded":
      return "Verified output returned. Usage recorded for every attempt.";
    case "unknown_outcome":
      return "The provider outcome is unknown. Do not treat this as success or resend under a new key without reconciling.";
    case "in_progress":
      return "Still running under its deadline.";
    default:
      return invocation.error ? `Refused or failed: ${invocation.error.category}. No output was returned.` : "Failed.";
  }
}
