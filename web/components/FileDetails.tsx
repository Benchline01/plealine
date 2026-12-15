"use client";

import { useEffect, useRef, useState } from "react";
import { api, Finding, Inspection, IntegrityReport } from "@/lib/api";
import { ROLE_LABEL } from "@/lib/ui";

const when = (s: string | null | undefined) =>
  s ? new Date(s).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" }) : "Not recorded";

export function shortHash(h: string | null | undefined) {
  return h ? `${h.slice(0, 8)} ${h.slice(8, 16)} … ${h.slice(-8)}` : "";
}

function device(ua: string | null | undefined) {
  if (!ua) return null;
  const browser = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : null;
  const os = /Windows/.test(ua) ? "Windows" : /Mac OS X/.test(ua) ? "Mac" : /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iPhone or iPad" : /Linux/.test(ua) ? "Linux" : null;
  return browser && os ? `${browser} on ${os}` : ua.slice(0, 60);
}

export function Fingerprint({ value }: { value: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="hash">
      <code title={value}>{shortHash(value)}</code>
      <button className="link-btn" onClick={() => {
        navigator.clipboard?.writeText(value).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }).catch(() => {});
      }}>{copied ? "Copied" : "Copy"}</button>
    </span>
  );
}

export function Findings({ inspection }: { inspection: Inspection | null }) {
  if (!inspection) return <p className="muted">Metadata checks apply to PDF and Word files.</p>;
  const m = inspection.metadata || {};
  const facts: [string, unknown][] = [
    ["Author", m.author],
    ["Last saved by", m.last_changed_by],
    ["Made with", m.creator_app],
    ["Converted with", m.producer_app],
    ["Created", m.created ? when(m.created as string) : null],
    ["Last modified", m.modified ? when(m.modified as string) : null],
    ["Pages", m.pages],
    ["Times saved", m.saves],
    ["Tracked changes", m.tracked_changes || null],
    ["Comments", m.comments || null],
  ];
  return (
    <>
      <dl className="kv">
        {facts.filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) => (
          <div key={k}><dt>{k}</dt><dd>{String(v)}</dd></div>
        ))}
      </dl>
      {inspection.findings.length ? (
        <ul className="findings">
          {inspection.findings.map((f: Finding) => (
            <li key={f.code} className={f.level}>{f.message}</li>
          ))}
        </ul>
      ) : (
        <p className="muted">Nothing unusual in the file's metadata.</p>
      )}
    </>
  );
}

export default function FileDetails({ id, onClose }: { id: string; onClose: () => void }) {
  const [r, setR] = useState<IntegrityReport | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    setR(null);
    setErr(null);
    api<IntegrityReport>(`/v1/documents/${id}/integrity`).then(setR).catch((e) => setErr((e as Error).message));
  }, [id]);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const p = r?.provenance;
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-title">
        <header>
          <div>
            <div className="eyebrow">File record</div>
            <h2 id="sheet-title">{r?.title || "Loading…"}</h2>
          </div>
          <button ref={closeRef} className="btn quiet small" onClick={onClose}>Close</button>
        </header>

        {err && <div className="notice err">{err}</div>}
        {!r && !err && <div className="working"><i /> Re-reading the archived file…</div>}

        {r && (
          <div className="sheet-body">
            <div className={`verdict ${r.intact ? "ok" : "bad"}`}>
              <strong>{r.intact ? "Unchanged since it was added" : "Changed since it was added"}</strong>
              <span>
                {r.intact
                  ? "The archived file was re-read just now and matches the fingerprint taken on upload. The custody record is intact."
                  : "Treat this copy with caution and tell a partner."}
                {r.intact && !!r.inspection?.warnings && (
                  <> This covers what happened after upload; the file's own metadata raised {r.inspection.warnings === 1 ? "a warning" : `${r.inspection.warnings} warnings`} when it arrived (below).</>
                )}
              </span>
              {!r.intact && <ul>{r.problems.map((x) => <li key={x}>{x}</li>)}</ul>}
            </div>

            <section>
              <h3>Who added it</h3>
              <dl className="kv">
                <div><dt>Added by</dt><dd>{p?.added_by ? <>{p.added_by.name.replace(/\s*\(.*\)/, "")} <span className="muted">· {ROLE_LABEL[p.added_by.role] || p.added_by.role}</span></> : "Not recorded"}</dd></div>
                <div><dt>When</dt><dd>{when(p?.received_at)}</dd></div>
                <div><dt>From</dt><dd>{p?.channel === "web" ? [device(p?.device), p?.ip].filter(Boolean).join(", ") || "Web" : p?.channel || "Not recorded"}</dd></div>
                <div><dt>Original name</dt><dd>{p?.original_filename || "Not recorded"}</dd></div>
                {p?.size_bytes != null && <div><dt>Size</dt><dd>{(p.size_bytes / 1024).toFixed(p.size_bytes < 10240 ? 1 : 0)} KB</dd></div>}
                <div><dt>Fingerprint</dt><dd><Fingerprint value={r.fingerprint} /></dd></div>
              </dl>
              <p className="fine">The fingerprint (SHA-256) changes if even one character of the file changes. Give it to anyone who needs to check their copy.</p>
            </section>

            <section>
              <h3>What the file says about itself</h3>
              <Findings inspection={r.inspection} />
              <p className="fine">These checks read the file's own metadata. They can show signs of editing; they can't prove a document is genuine.</p>
            </section>

            <section>
              <h3>Custody record</h3>
              <ol className="timeline">
                {r.custody.map((c, i) => (
                  <li key={i}>
                    <div><strong>{c.event === "added" ? "Added" : "Deleted"}</strong> by {c.by?.replace(/\s*\(.*\)/, "") || "system"}</div>
                    <div className="muted">{when(c.at)} · entry <code>{c.entry}</code></div>
                  </li>
                ))}
              </ol>
            </section>

            {r.versions.length > 1 && (
              <section>
                <h3>Versions</h3>
                <table className="table compact">
                  <tbody>
                    {r.versions.map((v) => (
                      <tr key={v.id} className={v.id === r.document_id ? "current" : ""}>
                        <td>Version {v.version}</td>
                        <td>{when(v.added_at)}<div className="sub">{v.added_by?.replace(/\s*\(.*\)/, "")}</div></td>
                        <td><code>{v.fingerprint.slice(0, 8)}</code>{v.id !== r.document_id && v.same_as_this && <div className="sub">Same file</div>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            )}
          </div>
        )}
      </aside>
    </>
  );
}
