import { describe, expect, test } from "vitest";
import { attemptLines, budgetPercent, formatLatency, formatTokens, outcomeSentence } from "./format";
import type { Invocation } from "./types";

const base = {
  id: "1", status: "succeeded", tenant_id: "t", caller_id: "c", idempotency_key: "k", purpose: "Unit test purpose",
  provider: "fixture", model: "fixture-deterministic-v1", response_format: "text", scenario: "none",
  limits: { max_output_tokens: 64, token_budget: 512, timeout_seconds: 5, max_retries: 2 },
  prompt_chars: 10, prompt_sha256: "0".repeat(64), request_fingerprint: "f", capabilities_required: [],
  output: null, parsed: null, usage: { prompt_tokens: 3, completion_tokens: 4, total_tokens: 7, reported: true },
  attempts: [], latency_ms: 12.4, error: null, trace_id: "0".repeat(32),
  created_at: "2026-01-01T00:00:00Z", completed_at: "2026-01-01T00:00:01Z",
} as Invocation;

describe("formatLatency", () => {
  test("keeps sub-second values in milliseconds and rounds", () => {
    expect(formatLatency(12.4)).toBe("12 ms");
    expect(formatLatency(999.6)).toBe("1000 ms");
  });
  test("switches to seconds at one second", () => {
    expect(formatLatency(1500)).toBe("1.50 s");
  });
  test("reports missing latency honestly", () => {
    expect(formatLatency(null)).toBe("not finished");
    expect(formatLatency(Number.NaN)).toBe("not finished");
  });
});

describe("budgetPercent", () => {
  test("computes share of the budget and clamps to 0-100", () => {
    expect(budgetPercent(base.usage, 14)).toBe(50);
    expect(budgetPercent({ ...base.usage, total_tokens: 900 }, 512)).toBe(100);
    expect(budgetPercent(base.usage, 0)).toBe(0);
  });
});

describe("formatTokens", () => {
  test("marks unreported usage as an estimate", () => {
    expect(formatTokens({ ...base.usage, reported: false })).toContain("estimated");
    expect(formatTokens(base.usage)).toBe("7 total");
  });
});

describe("attemptLines", () => {
  test("describes retried and terminal failures and successes", () => {
    const invocation = {
      ...base,
      attempts: [
        { number: 1, outcome: "failed", category: "rate_limit", code: "X", latency_ms: 2, total_tokens: null, retryable: true, backoff_ms: 250 },
        { number: 2, outcome: "succeeded", category: null, code: null, latency_ms: 8, total_tokens: 7, retryable: false, backoff_ms: 0 },
      ],
    } as Invocation;
    expect(attemptLines(invocation)).toEqual([
      "Attempt 1: rate_limit, retried after 250 ms",
      "Attempt 2: succeeded in 8 ms",
    ]);
  });
});

describe("outcomeSentence", () => {
  test("never describes an unknown outcome as success", () => {
    const sentence = outcomeSentence({ ...base, status: "unknown_outcome" } as Invocation);
    expect(sentence).toContain("unknown");
    expect(sentence).not.toContain("Verified output");
  });
  test("names the error category for a failure", () => {
    const sentence = outcomeSentence({
      ...base, status: "failed", error: { category: "authentication", code: "X", message: "m", retryable: false },
    } as Invocation);
    expect(sentence).toContain("authentication");
  });
});
