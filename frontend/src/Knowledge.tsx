import { ArrowRight, BookOpen, CheckCircle2, Code2, Layers, ShieldCheck } from "lucide-react";
import { glossary, tools } from "./knowledge-data";

export const sourceModules = [
  "contracts", "errors", "service", "base", "fixture", "azure_openai", "openai_compatible", "store", "main",
] as const;

const moduleCaptions: Record<string, string> = {
  contracts: "Versioned Pydantic contracts: strict fields, bounded budgets, a stable payload fingerprint and the error taxonomy.",
  errors: "Normalises SDK exceptions into the shared taxonomy with fixed, safe messages.",
  service: "The provider-independent policy: capability gates, deadline, bounded retries, token budget and JSON validation.",
  base: "The one interface every adapter implements, plus the shared LangChain invocation helper.",
  fixture: "Deterministic offline adapter with fault-injection scenarios. It is not model inference.",
  azure_openai: "Azure OpenAI through LangChain AzureChatOpenAI. Retries disabled in the SDK; not retry-safe.",
  openai_compatible: "Any chat-completions server through LangChain ChatOpenAI, with explicit base URL and model.",
  store: "Durable invocation records, tenant-scoped idempotency and reconciliation of stale in-progress rows.",
  main: "FastAPI routes, authentication, idempotent submission, metrics and the allowlisted source endpoint.",
};

export function Architecture() {
  return <div className="architecture" aria-label="Authenticated request flows through gates, one adapter, policy and normalised record">
    {[["01", "Authenticate", "Credential sets tenant"], ["02", "Negotiate", "Capabilities + config"],
      ["03", "Call", "One adapter, bounded"], ["04", "Normalise", "Taxonomy + record"]].map(
      ([number, title, caption], index) => <div className="arch-pair" key={number}>
        <div className={`arch-node node-${index}`}><span>{number}</span><strong>{title}</strong><small>{caption}</small></div>
        {index < 3 && <ArrowRight className="flow-arrow" size={18} />}
      </div>,
    )}
  </div>;
}

export function RetryFlow() {
  const steps = ["Attempt", "Failure?", "Retry-safe?", "Deadline left?", "Backoff"];
  return <figure className="retry-flow card" aria-label="Retry decision loop">
    <svg viewBox="0 0 760 170" role="img" aria-labelledby="retry-title">
      <title id="retry-title">Attempt, classify the failure, check retry safety and deadline, then back off and retry</title>
      <path className="flow-track" d="M70 85 H690" />
      <path className="flow-pulse" d="M70 85 H690" />
      {steps.map((label, index) => {
        const x = 70 + index * 155;
        return <g key={label}>
          <rect x={x - 52} y={62} width={104} height={46} rx={10} className={index === 4 ? "node-back" : "node-step"} />
          <text x={x} y={90} textAnchor="middle" className="svg-label">{label}</text>
        </g>;
      })}
      <path className="flow-return" d="M690 118 C690 160 70 160 70 118" />
      <text x={380} y={156} textAnchor="middle" className="svg-caption">unknown outcome stops the loop: never assumed successful</text>
    </svg>
    <figcaption>Only rate limits and retry-safe transport failures loop back. Everything else ends with a normalised record.</figcaption>
  </figure>;
}

export default function Knowledge({ page, module, setModule, source }: {
  page: string; module: string; setModule: (module: string) => void; source: string;
}) {
  return <section className="fade-in">
    <div className="section-heading"><span className="eyebrow">KNOWLEDGE BASE / P02</span>
      <h1>{page}</h1><p>Understand the boundaries between the caller, the policy and the vendor.</p></div>
    {page === "About this Project" && <>
      <article className="hero knowledge-hero"><div><span className="pill">CHAPTER 02 / MODEL INTEGRATION</span>
        <h2>One interface.<br />Many vendors.<br />One policy.</h2>
        <p>Send a prompt through a typed adapter. Compare providers, see the normalised response, latency, token usage and the error taxonomy, and learn why retries are only safe in some cases.</p></div>
        <ShieldCheck size={100} strokeWidth={1} /></article>
      <Architecture />
      <RetryFlow />
      <div className="knowledge-grid">
        <article className="card"><BookOpen className="teal" /><h2>Provider-neutral by construction</h2>
          <p>Fixture, Azure OpenAI and an OpenAI-compatible server each implement ModelProvider. The service never branches on vendor names, so a new adapter is one file.</p></article>
        <article className="card"><ShieldCheck className="teal" /><h2>Capability negotiation first</h2>
          <p>JSON output and fault injection are checked against declared features before any call. A gap is recorded as capability_unsupported and costs nothing.</p></article>
        <article className="card"><Layers className="teal" /><h2>Errors become a taxonomy</h2>
          <p>Rate limits, timeouts, auth failures and server errors map to fixed categories with a retryable flag. Provider messages, which can echo prompts, are never copied.</p></article>
        <article className="card"><CheckCircle2 className="teal" /><h2>Honest accounting</h2>
          <p>Usage is summed across attempts. Missing usage is charged at an estimate and labelled. Fixture tokens are not billing data, and live Azure was not verified.</p></article>
      </div></>}
    {page === "Term Glossary" && <div className="glossary-grid">{glossary.map(([term, definition], index) =>
      <article className="card" key={term}><span className="term-number">{String(index + 1).padStart(2, "0")}</span>
        <h2>{term}</h2><p>{definition}</p></article>)}</div>}
    {page === "Tools & Frameworks" && <div className="tools-grid">{tools.map(([name, description, tag]) =>
      <article className="card tool-card" key={name}><span className="tag">{tag}</span><Layers size={24} className="teal" />
        <h2>{name}</h2><p>{description}</p></article>)}</div>}
    {page === "Code Explained" && <>
      <div className="card code-intro"><Code2 className="teal" /><div><h2>Read the code that is actually running</h2>
        <p>These are allowlisted backend modules, read from the API container. Configuration, keys and environment files are never exposed.</p></div></div>
      <div className="tabs">{sourceModules.map((name) =>
        <button key={name} className={module === name ? "selected" : ""} onClick={() => setModule(name)}>{name}.py</button>)}</div>
      <div className="code-caption">{moduleCaptions[module]}</div>
      <pre className="source-code"><code>{source || "Connect to the API to load source."}</code></pre>
    </>}
  </section>;
}
