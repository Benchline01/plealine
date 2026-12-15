"use client";

import { useState } from "react";
import { api, VerifyResult } from "@/lib/api";
import { Findings, Fingerprint } from "./FileDetails";

/** Someone hands you a file: is it exactly the one in the library? */
export default function VerifyCopy({ onOpen }: { onOpen: (id: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [r, setR] = useState<VerifyResult | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function check(f: File) {
    setBusy(true);
    setErr(null);
    setR(null);
    setName(f.name);
    const form = new FormData();
    form.append("file", f);
    try {
      setR(await api<VerifyResult>("/v1/verify", { method: "POST", body: form }));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const matched = !!r?.matches.length;
  return (
    <div className="drawer" style={{ borderTop: 0, borderBottom: "1px solid var(--line-soft)", borderRadius: "var(--r-lg) var(--r-lg) 0 0" }}>
      <div style={{ fontWeight: 600 }}>Verify a copy</div>
      <p className="muted" style={{ margin: "4px 0 14px", maxWidth: "68ch" }}>
        Drop in a file you received by email or WhatsApp, or one opposing counsel filed. We fingerprint it here and
        say whether it is byte-for-byte the same as a file in the library. The copy is not stored.
      </p>
      <label className="dropzone">
        <input type="file" onChange={(e) => e.target.files?.[0] && check(e.target.files[0])} />
        <span className="btn quiet small" aria-hidden="true">{busy ? "Checking…" : "Choose file"}</span>
        <span className="muted">{name || "Any file type"}</span>
      </label>
      {err && <div className="notice err" style={{ marginTop: 14 }}>{err}</div>}
      {r && (
        <div className="verify-result">
          <div className={`verdict ${matched ? "ok" : "warn"}`}>
            <strong>{matched ? "Identical to the library copy" : "No identical file in the library"}</strong>
            <span>
              {matched
                ? "Every byte matches. Nothing has been changed in this copy."
                : "Either this file was changed, or it was never added to a matter you can see. Even re-saving a file without edits changes its fingerprint."}
            </span>
            {matched && (
              <ul className="plain">
                {r.matches.map((m) => (
                  <li key={m.document_id}>
                    <button className="link-btn" onClick={() => onOpen(m.document_id)}>{m.title}</button>
                    <span className="muted">
                      {" "}· version {m.version}, added {new Date(m.added_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}
                      {m.added_by ? ` by ${m.added_by.replace(/\s*\(.*\)/, "")}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="verify-grid">
            <div>
              <h3>This copy</h3>
              <dl className="kv">
                <div><dt>Fingerprint</dt><dd><Fingerprint value={r.fingerprint} /></dd></div>
                <div><dt>Size</dt><dd>{(r.size_bytes / 1024).toFixed(1)} KB</dd></div>
              </dl>
            </div>
            <div>
              <h3>What the file says about itself</h3>
              <Findings inspection={r.inspection} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
