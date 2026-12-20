"use client";

import { useEffect, useRef, useState } from "react";
import { AnswerText, SourceCard } from "@/components/Citations";
import Recorder from "@/components/Recorder";
import ReadAloud from "@/components/ReadAloud";
import Shell, { useMe } from "@/components/Shell";
import { api, AskResult, Matter } from "@/lib/api";
import { matterColour } from "@/lib/ui";

const SUGGESTIONS = [
  { q: "What's the termination clause in the Mehta lease?", hint: "Agreement" },
  { q: "Which order set the next hearing date?", hint: "Court order" },
  { q: "What did Mr Mehta want in the termination notice, and by when?", hint: "Client call" },
  { q: "How many days of earned leave do staff get?", hint: "Firm policy" },
];

function Ask() {
  const me = useMe();
  const [question, setQuestion] = useState("");
  const [asked, setAsked] = useState("");
  const [matterId, setMatterId] = useState("");
  const [matters, setMatters] = useState<Matter[]>([]);
  const [result, setResult] = useState<AskResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [active, setActive] = useState<number | null>(null);
  const inFlight = useRef(false);
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    api<Matter[]>("/v1/matters").then(setMatters).catch(() => {});
    box.current?.focus();
  }, []);

  async function run(send: () => Promise<AskResult>, label: string) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    setResult(null);
    setActive(null);
    setAsked(label);
    try {
      const started = performance.now();
      const r = await send();
      if (r.question) {
        setQuestion(r.question);
        setAsked(r.question);
      }
      setResult({ ...r, e2e_ms: performance.now() - started });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  function ask(q: string) {
    if (!q.trim() || busy) return;
    run(() => api<AskResult>("/v1/ask", { method: "POST", body: JSON.stringify({ question: q, matter_id: matterId || null }) }), q);
  }

  function askByVoice(file: File) {
    const form = new FormData();
    form.append("audio", file);
    if (matterId) form.append("matter_id", matterId);
    run(() => api<AskResult>("/v1/ask/voice", { method: "POST", body: form }), "Your voice question");
  }

  function showSource(n: number) {
    setActive(n);
    document.getElementById(`source-${n}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  const scope = matters.find((m) => m.id === matterId);
  const answered = result && !result.refused;

  return (
    <div className="ask-layout">
      <div className="ask-main">
        <div className="ask-intro">
          <h1>Ask</h1>
          <p>Ask about any document or call on your matters. Every answer shows where it came from.</p>
        </div>

        <form
          className="query"
          onSubmit={(e) => {
            e.preventDefault();
            ask(question);
          }}
        >
          <textarea
            ref={box}
            rows={2}
            aria-label="Your question"
            placeholder="What did the client agree to on the March call?"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                ask(question);
              }
            }}
          />
          <div className="query-foot">
            <label className="scope">
              <span>Search in</span>
              <select value={matterId} onChange={(e) => setMatterId(e.target.value)}>
                <option value="">everything I can access</option>
                {matters.map((m) => (
                  <option key={m.id} value={m.id}>{m.client_name}, {m.name}</option>
                ))}
              </select>
            </label>
            <span className="spacer" />
            <Recorder disabled={busy} onDone={askByVoice} label="Ask by voice" onError={setError} />
            <button className="btn" type="submit" disabled={busy || !question.trim()}>Ask</button>
          </div>
        </form>

        {error && <div className="notice err" style={{ marginTop: 16 }}>{error}</div>}

        {!result && !busy && (
          <div className="suggest">
            <h2>Try one of these on the demo files</h2>
            <ul>
              {SUGGESTIONS.map((s) => (
                <li key={s.q}>
                  <button onClick={() => { setQuestion(s.q); ask(s.q); }}>
                    <span>{s.q}</span>
                    <span>{s.hint}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {busy && (
          <div className="working" role="status">
            <i aria-hidden="true" /> Searching {scope ? `${scope.client_name}, ${scope.name}` : "your documents and calls"}…
          </div>
        )}

        {result && result.refused && (
          <div className="refusal" role="status">
            <p>{result.reason === "no_access" ? "You don't have access to that matter." : "Nothing in the files you can access answers this."}</p>
            <span>
              {result.reason === "no_access"
                ? "Ask a partner to add you to the matter."
                : "Try naming the client, the document or the date. If the file is on a matter you're not on, ask a partner for access."}
            </span>
          </div>
        )}

        {answered && (
          <section className="result-answer" aria-label="Answer">
            <div className="asked">{asked}</div>
            <AnswerText text={result.answer} active={active} onRef={showSource} />
            <div className="response-time">End to end: {((result.e2e_ms ?? result.runtime_ms) / 1000).toFixed(2)}s · engine: {(result.runtime_ms / 1000).toFixed(2)}s</div>
            <ReadAloud text={result.answer} />
            <p className="disclaimer">Quoted from your files. Check the source before relying on it; this is not legal advice.</p>
          </section>
        )}
      </div>

      <aside className="ask-rail" aria-label={answered ? "Sources" : "Your matters"}>
        {answered ? (
          <>
            <h2>{result.citations.length === 1 ? "1 source" : `${result.citations.length} sources`}</h2>
            {result.citations.map((c) => (
              <SourceCard key={c.n} c={c} active={active === c.n} />
            ))}
          </>
        ) : (
          <>
            <h2>{me.capabilities.all_matters ? "All matters" : "Your matters"}</h2>
            <ul className="matters">
              <li>
                <button aria-pressed={!matterId} onClick={() => setMatterId("")}>
                  <span className="matter-name">Everything I can access</span>
                  <span className="matter-sub">Your matters and firm-wide files</span>
                </button>
              </li>
              {matters.map((m) => (
                <li key={m.id}>
                  <button aria-pressed={matterId === m.id} onClick={() => setMatterId(m.id)}
                    style={{ ["--matter" as string]: matterColour(m.client_name) }}>
                    <span className="matter-name matter">{m.client_name}</span>
                    <span className="matter-sub">{m.name}</span>
                  </button>
                </li>
              ))}
            </ul>
            {!matters.length && <p className="muted">You're not on any matter yet. A partner can add you.</p>}
          </>
        )}
      </aside>
    </div>
  );
}

export default function Page() {
  return (
    <Shell>
      <Ask />
    </Shell>
  );
}
