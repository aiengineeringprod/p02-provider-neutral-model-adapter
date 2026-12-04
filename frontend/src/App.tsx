import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  Activity, ArrowDown, ArrowRight, BookOpen, Braces, Check, ChevronRight, CircleHelp, Code2,
  ExternalLink, Info, Layers, LogOut, Play, Send, ShieldCheck, Sparkles, X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import Knowledge, { Architecture } from "./Knowledge";
import Quiz from "./Quiz";
import BookLink from "./BookLink";
import { QrCode } from "lucide-react";
import { attemptLines, budgetPercent, formatLatency, formatTokens, outcomeSentence, statusLabel } from "./format";
import type {
  ApiOperation, Invocation, Provider, ProviderInfo, ResponseFormat, Scenario, Session, TaxonomyEntry,
} from "./types";

const knowledgePages = ["About this Project", "From the Book", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer"];
const workspacePages = ["Model Workbench", "Invocation History"];
const providerLabel: Record<Provider, string> = {
  fixture: "Fixture (offline)", azure_openai: "Azure OpenAI", openai_compatible: "OpenAI-compatible",
};
const scenarios: Scenario[] = [
  "none", "rate_limited_once", "timeout_then_ok", "server_error", "auth_failure", "malformed_output", "unknown_outcome",
];

function Badge({ status }: { status: string }) {
  return <span className={`status status-${status}`}><span />{statusLabel(status)}</span>;
}

function ProviderStrip({ providers, selected, onSelect }: {
  providers: ProviderInfo[]; selected: Provider; onSelect: (provider: Provider) => void;
}) {
  return <div className="provider-strip" role="radiogroup" aria-label="Choose a provider">{providers.map((provider) =>
    <button key={provider.name} role="radio" aria-checked={selected === provider.name}
      className={`provider-card ${selected === provider.name ? "active" : ""} ${provider.configured ? "" : "unconfigured"}`}
      onClick={() => onSelect(provider.name)}>
      <strong>{providerLabel[provider.name]}</strong>
      <small>{provider.configured ? (provider.model ?? "configured") : "not configured"}</small>
      <span className="chip-row">{provider.capabilities.map((capability) => <span className="chip" key={capability}>{capability}</span>)}</span>
      <small>{provider.retry_safe ? "retry-safe" : "not retry-safe"}</small>
    </button>)}</div>;
}

function ResultPanel({ invocation, taxonomy }: { invocation: Invocation | undefined; taxonomy: TaxonomyEntry[] }) {
  if (!invocation) return <article className="card evidence-panel">
    <div className="card-heading"><div><span className="eyebrow">NORMALISED RESPONSE</span><h2>Result</h2></div><span className="tag">Awaiting a call</span></div>
    <div className="empty"><ShieldCheck size={40} strokeWidth={1.2} /><h3>Nothing sent yet.</h3>
      <p>Send a prompt through the adapter to see the normalised output, latency, usage and any error category.</p></div></article>;
  const entry = invocation.error ? taxonomy.find((item) => item.category === invocation.error?.category) : undefined;
  const percent = budgetPercent(invocation.usage, invocation.limits.token_budget);
  return <article className="card evidence-panel">
    <div className="card-heading"><div><span className="eyebrow">NORMALISED RESPONSE</span><h2>{providerLabel[invocation.provider]}</h2></div>
      <Badge status={invocation.status} /></div>
    <p className="outcome-sentence">{outcomeSentence(invocation)}</p>
    <div className="mini-metrics">
      <div><strong>{formatLatency(invocation.latency_ms)}</strong><span>end-to-end latency</span></div>
      <div><strong>{invocation.attempts.length}</strong><span>attempts</span></div>
      <div><strong>{invocation.usage.total_tokens}</strong><span>tokens charged</span></div>
    </div>
    {invocation.output !== null && <>
      <h3 className="panel-subheading">Output</h3>
      <pre className="output-block" aria-label="Normalised output">{invocation.output}</pre>
    </>}
    {invocation.parsed && <pre className="output-block json" aria-label="Parsed JSON">{JSON.stringify(invocation.parsed, null, 2)}</pre>}
    <h3 className="panel-subheading">Token usage</h3>
    <div className="budget-bar" role="progressbar" aria-label="Token budget used" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
      <span style={{ width: `${percent}%` }} />
    </div>
    <p className="muted small">{formatTokens(invocation.usage)} of {invocation.limits.token_budget} budget
      {invocation.usage.prompt_tokens !== null && ` (prompt ${invocation.usage.prompt_tokens}, completion ${invocation.usage.completion_tokens})`}</p>
    <h3 className="panel-subheading">Attempts</h3>
    {invocation.attempts.length === 0 ? <p className="muted small">No remote call was made.</p> :
      <ol className="evidence-list">{attemptLines(invocation).map((line) => <li key={line}><span className="step-check"><Check size={12} /></span><div>{line}</div></li>)}</ol>}
    {invocation.error && <div className="error-card" role="status">
      <strong>{invocation.error.category}</strong><code>{invocation.error.code}</code>
      <p>{invocation.error.message}</p>
      <small>{entry ? entry.meaning : ""} Retryable: {invocation.error.retryable ? "yes" : "no"}.</small>
    </div>}
    <div className="receipt-footer"><span>Trace {invocation.trace_id.slice(0, 16)}</span><span>Key {invocation.idempotency_key.slice(0, 8)}</span></div>
  </article>;
}

export default function App() {
  const [page, setPage] = useState("Model Workbench");
  const [key, setKey] = useState("");
  const [keyDraft, setKeyDraft] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [taxonomy, setTaxonomy] = useState<TaxonomyEntry[]>([]);
  const [invocations, setInvocations] = useState<Invocation[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [provider, setProvider] = useState<Provider>("fixture");
  const [prompt, setPrompt] = useState("Explain why a provider adapter needs deadlines and retry limits.");
  const [purpose, setPurpose] = useState("Compare providers on one prompt");
  const [responseFormat, setResponseFormat] = useState<ResponseFormat>("text");
  const [scenario, setScenario] = useState<Scenario>("none");
  const [maxOutputTokens, setMaxOutputTokens] = useState(256);
  const [tokenBudget, setTokenBudget] = useState(4096);
  const [timeout, setTimeoutSeconds] = useState(20);
  const [maxRetries, setMaxRetries] = useState(2);
  const [module, setModule] = useState("contracts");
  const [source, setSource] = useState("");
  const [operations, setOperations] = useState<ApiOperation[]>([]);
  const [swagger, setSwagger] = useState(false);

  const api = useCallback(async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const response = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", "X-API-Key": key, ...init?.headers },
    });
    const data = await response.json();
    if (!response.ok) throw new Error(`${data.error?.code || response.status}: ${data.error?.message || "Request failed"}`);
    return data;
  }, [key]);

  useEffect(() => {
    if (!session) return;
    let disposed = false;
    void Promise.all([api<ProviderInfo[]>("/api/v1/providers"), api<TaxonomyEntry[]>("/api/v1/taxonomy"),
      api<Invocation[]>("/api/v1/generations")]).then(([providerList, taxonomyList, history]) => {
      if (disposed) return;
      setProviders(providerList); setTaxonomy(taxonomyList); setInvocations(history);
    }).catch((failure: unknown) => {
      if (!disposed) setError(failure instanceof Error ? failure.message : "Loading failed");
    });
    return () => { disposed = true; };
  }, [api, session]);

  useEffect(() => {
    if (page !== "Code Explained" || !session) return;
    let disposed = false;
    setSource("");
    api<{ source: string }>(`/api/v1/code/${module}`).then((result) => {
      if (!disposed) setSource(result.source);
    }).catch((failure: unknown) => {
      if (!disposed) setError(failure instanceof Error ? failure.message : "Source loading failed");
    });
    return () => { disposed = true; };
  }, [api, module, page, session]);

  useEffect(() => {
    if (page !== "API Explorer") return;
    let disposed = false;
    api<{ paths: Record<string, Record<string, { summary?: string }>> }>("/openapi.json").then((schema) => {
      if (!disposed) setOperations(Object.entries(schema.paths).flatMap(([path, methods]) =>
        Object.entries(methods).filter(([method]) => ["get", "post"].includes(method))
          .map(([method, operation]) => ({ path, method, summary: operation.summary || path }))));
    }).catch((failure: unknown) => {
      if (!disposed) setError(failure instanceof Error ? failure.message : "OpenAPI loading failed");
    });
    return () => { disposed = true; };
  }, [api, page]);

  const connect = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const response = await fetch("/api/v1/session", { headers: { "X-API-Key": keyDraft } });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.message || "Connection failed");
      setKey(keyDraft); setKeyDraft(""); setSession(result);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Connection failed"); }
    finally { setBusy(false); }
  };

  const send = async () => {
    if (!session) return;
    setBusy(true); setError("");
    try {
      const invocation = await api<Invocation>("/api/v1/generations", {
        method: "POST",
        headers: { "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({
          tenant_id: session.tenant_id, caller_id: session.caller_id, purpose, provider, prompt,
          response_format: responseFormat, scenario, max_output_tokens: maxOutputTokens,
          token_budget: tokenBudget, timeout_seconds: timeout, max_retries: maxRetries,
        }),
      });
      setSelectedId(invocation.id);
      setInvocations((previous) => [invocation, ...previous.filter((item) => item.id !== invocation.id)]);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Submission failed"); }
    finally { setBusy(false); }
  };

  const selected = invocations.find((item) => item.id === selectedId) || invocations[0];
  const selectedProvider = providers.find((item) => item.name === provider);
  const succeeded = invocations.filter((item) => item.status === "succeeded").length;
  const nav = (label: string, Icon: LucideIcon, sub = false) => <button key={label}
    className={`nav-item ${page === label ? "active" : ""} ${sub ? "sub" : ""}`}
    aria-current={page === label ? "page" : undefined} onClick={() => setPage(label)}>
    <Icon size={17} /><span>{label}</span>{page === label && <span className="nav-indicator" />}</button>;

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-icon"><Layers size={23} /></div><div>AGENT<span>ENGINEERING LABS</span></div></div>
      <div className="project-switch"><span className="project-icon">02</span><div>Model Adapter<small>Volume 05 / Project 02</small></div><ChevronRight size={15} /></div>
      <nav aria-label="Main navigation">
        <span className="nav-label">WORKSPACE</span>
        {workspacePages.map((label, index) => nav(label, [Send, QrCode, Activity][index]))}
        <span className="nav-label knowledge-label"><BookOpen size={13} /> KNOWLEDGE BASE</span>
        {knowledgePages.map((label, index) => nav(label, [Info, QrCode, Code2, Layers, BookOpen, Braces][index], true))}
      </nav>
      <div className="sidebar-bottom">
        {nav("Check My Understanding", CircleHelp)}
        <div className="environment"><span className={`connection-dot ${session ? "online" : ""}`} />
          <div>{session ? "Connected workspace" : "Workspace disconnected"}<small>{session ? session.tenant_id : "Connect with your API key"}</small></div>
          {session && <button className="icon-button" aria-label="Disconnect" onClick={() => {
            setKey(""); setSession(null); setProviders([]); setTaxonomy([]); setInvocations([]); setSource(""); setSelectedId("");
          }}><LogOut size={15} /></button>}</div>
      </div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div>Projects <ChevronRight size={13} /> <span>P02</span><ChevronRight size={13} /><strong>{page}</strong></div>
        <span className="top-label"><ShieldCheck size={14} /> Capability-gated</span></header>
      <main>
        {error && <div className="error-banner" role="alert">{error}<button aria-label="Dismiss error" onClick={() => setError("")}><X size={16} /></button></div>}
        {!session && <form className="connection-card card" onSubmit={(event) => { void connect(event); }}>
          <div><strong>Connect to your learning workspace</strong><p>Use P02_API_KEY from your local .env. The key stays in memory and is cleared on refresh.</p></div>
          <label className="sr-only" htmlFor="api-key">API key</label>
          <input id="api-key" type="password" autoComplete="off" placeholder="Enter your API key" value={keyDraft} onChange={(event) => setKeyDraft(event.target.value)} required />
          <button className="primary" disabled={busy}>{busy ? "Connecting..." : "Connect"}</button>
        </form>}

        {page === "Model Workbench" && <section className="fade-in">
          <div className="page-title"><div><span className="eyebrow">PROJECT 02 / MODEL INTEGRATION</span><h1>Send one prompt. Compare providers.</h1>
            <p>Every provider sits behind the same interface. Pick one, send a prompt, and inspect what the adapter normalised.</p></div>
            <span className="chapter-tag"><BookOpen size={14} /> Chapter 02</span></div>
          <div className="stat-grid">
            {[["PROVIDERS", String(providers.length).padStart(2, "0"), "One interface, three adapters", Layers],
              ["CAPABILITY GATES", "02", "Structured output, fault injection", ShieldCheck],
              ["SUCCEEDED RUNS", String(succeeded).padStart(2, "0"), "In latest 50 tenant records", Check],
              ["SELECTED MODE", selectedProvider?.name === "fixture" || !selectedProvider ? "Offline" : "Remote", selectedProvider?.configured ? "Configured in this deployment" : "Not configured here", Sparkles]].map(([label, value, caption, Icon]) => {
                const MetricIcon = Icon as LucideIcon;
                return <article className="stat-card" key={String(label)}><span>{String(label)}<MetricIcon size={16} /></span><strong>{String(value)}</strong><small>{String(caption)}</small></article>;
              })}
          </div>
          <div className="lab-grid">
            <article className="card configuration">
              <div className="card-heading"><div><span className="eyebrow">01 / CHOOSE AND SEND</span><h2>Provider and prompt</h2></div><Send size={20} className="teal" /></div>
              <ProviderStrip providers={providers} selected={provider} onSelect={setProvider} />
              <label className="purpose-label">Prompt<textarea aria-label="Prompt" rows={4} maxLength={4000} value={prompt} onChange={(event) => setPrompt(event.target.value)} /></label>
              <div className="form-grid">
                <label>Response format<select aria-label="Response format" value={responseFormat} onChange={(event) => setResponseFormat(event.target.value as ResponseFormat)}>
                  <option value="text">text</option><option value="json">json object</option></select></label>
                <label>Injected scenario<select aria-label="Injected scenario" value={scenario} onChange={(event) => setScenario(event.target.value as Scenario)}>
                  {scenarios.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
                <label>Max output tokens<input aria-label="Max output tokens" type="number" min={1} max={2048} value={maxOutputTokens} onChange={(event) => setMaxOutputTokens(Number(event.target.value))} /></label>
                <label>Token budget<input aria-label="Token budget" type="number" min={256} max={16384} value={tokenBudget} onChange={(event) => setTokenBudget(Number(event.target.value))} /></label>
                <label>Deadline (seconds)<input aria-label="Deadline (seconds)" type="number" min={0.1} max={60} step={0.1} value={timeout} onChange={(event) => setTimeoutSeconds(Number(event.target.value))} /></label>
                <label>Max retries<input aria-label="Max retries" type="number" min={0} max={3} value={maxRetries} onChange={(event) => setMaxRetries(Number(event.target.value))} /></label>
              </div>
              <label className="purpose-label">Purpose<input value={purpose} minLength={5} maxLength={200} onChange={(event) => setPurpose(event.target.value)} /></label>
              <p className="muted small">{scenario !== "none" ? "Scenarios need the fault_injection capability: only the fixture offers it. Other providers are refused before any call." : "Azure and OpenAI-compatible adapters need endpoint and model configuration; without it they record a configuration failure."}</p>
              <div className="boundary-note"><ShieldCheck size={15} /><p>Prompts are user content: validation errors never echo them. Output is retained only in this lab's database.</p></div>
              <button className="primary send-button" disabled={!session || busy || !prompt.trim()} onClick={() => { void send(); }}>
                <Play size={13} /> {busy ? "Sending..." : "Send through adapter"}</button>
            </article>
            <ResultPanel invocation={selected} taxonomy={taxonomy} />
          </div>
          <div className="section-subheading"><div><span className="eyebrow">ONE INTERFACE / MANY ADAPTERS</span><h2>The adapter boundary</h2></div>
            <button className="text-button" onClick={() => setPage("Code Explained")}>Explore the code <ArrowRight size={14} /></button></div>
          <Architecture />
        </section>}

        {page === "Invocation History" && <section className="fade-in">
          <div className="section-heading"><span className="eyebrow">OBSERVE / VERIFY / AUDIT</span><h1>Invocation History</h1>
            <p>Latest 50 invocations in your tenant. Select a row to inspect the normalised record.</p></div>
          <div className="history-layout">
            <div className="card history-table">{invocations.length === 0 ? <div className="empty"><Activity /><h3>No invocations yet</h3><p>Send a prompt in Model Workbench.</p></div> :
              <table><thead><tr><th>Invocation</th><th>Provider</th><th>Latency</th><th>Status</th></tr></thead><tbody>{invocations.map((item) => <tr key={item.id}>
                <td><button className="text-button" onClick={() => setSelectedId(item.id)}>{item.id.slice(0, 8)}</button><small>{new Date(item.created_at).toLocaleTimeString()}</small></td>
                <td>{providerLabel[item.provider]}<small>{item.error ? item.error.category : `${item.attempts.length} attempt(s)`}</small></td>
                <td>{formatLatency(item.latency_ms)}</td><td><Badge status={item.status} /></td>
              </tr>)}</tbody></table>}</div>
            <ResultPanel invocation={selected} taxonomy={taxonomy} />
          </div>
        </section>}

        {page === "API Explorer" && <section className="fade-in">
          <div className="page-title"><div><span className="eyebrow">VERSIONED CONTRACTS / OPENAPI 3.1</span><h1>API Explorer</h1><p>Every endpoint below is loaded from the running backend's OpenAPI schema.</p></div>
            <a className="secondary" href="/docs" target="_blank" rel="noreferrer">Open Swagger <ExternalLink size={14} /></a></div>
          <div className="notice">Send X-API-Key on protected routes. POST /api/v1/generations also requires Idempotency-Key. Tenant and caller must match the credential. Swagger authorization is separate and is not persisted.</div>
          <div className="api-list">{operations.map((operation) => <article className="card api-row" key={`${operation.method}${operation.path}`}>
            <span className={`http-method ${operation.method}`}>{operation.method.toUpperCase()}</span><div><code>{operation.path}</code><p>{operation.summary}</p></div><Braces size={18} className="muted" />
          </article>)}</div>
          <button className="primary" onClick={() => setSwagger(!swagger)}>{swagger ? "Hide" : "Show"} interactive Swagger <ArrowDown size={15} /></button>
          {swagger && <iframe className="swagger-frame" title="Interactive Swagger API documentation" src="/docs" />}
          <div className="knowledge-grid api-examples">
            <article className="card"><h2>Error taxonomy</h2>
              <table className="taxonomy"><thead><tr><th>Category</th><th>Retry</th><th>Meaning</th></tr></thead><tbody>{taxonomy.map((entry) =>
                <tr key={entry.category}><td><code>{entry.category}</code></td><td>{entry.retryable ? "yes" : "no"}</td><td>{entry.meaning}</td></tr>)}</tbody></table></article>
            <article className="card"><h2>Send a prompt</h2><pre>{JSON.stringify({
              tenant_id: session?.tenant_id || "learning-lab", caller_id: session?.caller_id || "local-engineer",
              purpose: "Compare providers on one prompt", provider: "fixture", prompt: "Summarise why deadlines matter.",
              response_format: "text", max_output_tokens: 128, token_budget: 2048, timeout_seconds: 10, max_retries: 2, scenario: "none",
            }, null, 2)}</pre></article>
          </div>
        </section>}

        {knowledgePages.filter((label) => label !== "API Explorer" && label !== "From the Book").includes(page) &&
          <Knowledge page={page} module={module} setModule={setModule} source={source} />}
        {page === "From the Book" && <BookLink />}
        {page === "Check My Understanding" && <Quiz />}
        <footer><span>P02 / Provider-Neutral Model Adapter</span><span>Learning project. Fixture by default. No production certification.</span></footer>
      </main>
    </div>
  </div>;
}
