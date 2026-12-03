export type Provider = "fixture" | "azure_openai" | "openai_compatible";
export type ResponseFormat = "text" | "json";
export type Scenario =
  | "none"
  | "rate_limited_once"
  | "timeout_then_ok"
  | "server_error"
  | "auth_failure"
  | "malformed_output"
  | "unknown_outcome";
export type Status = "in_progress" | "succeeded" | "failed" | "unknown_outcome";
export type Capability = "structured_output" | "token_usage" | "fault_injection";

export interface Session {
  tenant_id: string;
  caller_id: string;
  role: "engineer" | "operator";
}

export interface ProviderInfo {
  name: Provider;
  configured: boolean;
  model: string | null;
  capabilities: Capability[];
  retry_safe: boolean;
}

export interface TaxonomyEntry {
  category: string;
  retryable: boolean;
  http_status: number;
  meaning: string;
}

export interface Usage {
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number;
  reported: boolean;
}

export interface Attempt {
  number: number;
  outcome: "succeeded" | "failed";
  category: string | null;
  code: string | null;
  latency_ms: number;
  total_tokens: number | null;
  retryable: boolean;
  backoff_ms: number;
}

export interface ErrorInfo {
  category: string;
  code: string;
  message: string;
  retryable: boolean;
}

export interface Invocation {
  id: string;
  tenant_id: string;
  caller_id: string;
  idempotency_key: string;
  purpose: string;
  provider: Provider;
  model: string | null;
  status: Status;
  response_format: ResponseFormat;
  scenario: Scenario;
  limits: { max_output_tokens: number; token_budget: number; timeout_seconds: number; max_retries: number };
  prompt_chars: number;
  prompt_sha256: string;
  request_fingerprint: string;
  capabilities_required: string[];
  output: string | null;
  parsed: Record<string, unknown> | null;
  usage: Usage;
  attempts: Attempt[];
  latency_ms: number | null;
  error: ErrorInfo | null;
  trace_id: string;
  created_at: string;
  completed_at: string | null;
}

export interface ApiOperation {
  path: string;
  method: string;
  summary: string;
}

export const isTerminal = (invocation: Invocation) => invocation.status !== "in_progress";
