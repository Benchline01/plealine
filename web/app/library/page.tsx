"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import FileDetails from "@/components/FileDetails";
import Recorder from "@/components/Recorder";
import VerifyCopy from "@/components/VerifyCopy";
import Shell, { useMe } from "@/components/Shell";
import { api, ArchiveReport, DocumentRow, Matter } from "@/lib/api";
import { matterColour } from "@/lib/ui";

type Visibility = "matter" | "firm" | "hr";
type Mode = "document" | "meeting" | "voice_note";

const KIND_LABEL: Record<string, string> = { document: "Document", meeting: "Call or meeting", voice_note: "Voice note" };

function Library() {
  const me = useMe();
  const [docs, setDocs] = useState<DocumentRow[]>([]);
  const [matters, setMatters] = useState<Matter[]>([]);
  const [filter, setFilter] = useState("");
  const [panel, setPanel] = useState<"add" | "verify" | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [archive, setArchive] = useState<ArchiveReport | null>(null);
  const [checking, setChecking] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const load = useCallback(() => {
    api<DocumentRow[]>(`/v1/documents${filter ? `?matter_id=${filter}` : ""}`).then(setDocs).catch(() => {});
  }, [filter]);

  useEffect(() => {
    load();
    api<Matter[]>("/v1/matters").then(setMatters).catch(() => {});
  }, [load]);

  useEffect(() => {
    if (!docs.some((d) => d.status === "processing")) return;
    const t = setTimeout(load, 3000);
    return () => clearTimeout(t);
  }, [docs, load]);

  const visibilities: { v: Visibility; label: string }[] = [
    ...(me.role !== "admin" ? [{ v: "matter" as Visibility, label: "People on a matter" }] : []),
    ...(me.capabilities.firm_uploads ? [{ v: "firm" as Visibility, label: "Everyone in the firm" }] : []),
    ...(me.capabilities.hr_docs ? [{ v: "hr" as Visibility, label: "HR and partners" }] : []),
  ];

  async function checkArchive() {
    setChecking(true);
    try {
      setArchive(await api<ArchiveReport>("/v1/integrity/check", { method: "POST" }));
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally {
      setChecking(false);
    }
  }

  async function remove(d: DocumentRow) {
    if (!confirm(`Delete "${d.title}" everywhere, including search? This can't be undone.`)) return;
    try {
      await api(`/v1/documents/${d.id}`, { method: "DELETE" });
      setMsg({ ok: true, text: `Deleted "${d.title}".` });
      load();
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    }
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Library</h1>
          <p>Documents, call recordings and voice notes you can see. Files are encrypted, and every opening is logged.</p>
        </div>
        <div className="actions">
          {me.capabilities.view_audit && (
            <button className="btn quiet" onClick={checkArchive} disabled={checking}>
              {checking ? "Checking every file…" : "Check the archive"}
            </button>
          )}
          <button className="btn quiet" onClick={() => setPanel(panel === "verify" ? null : "verify")} aria-expanded={panel === "verify"}>
            {panel === "verify" ? "Close" : "Verify a copy"}
          </button>
          <button className={panel === "add" ? "btn quiet" : "btn"} onClick={() => setPanel(panel === "add" ? null : "add")} aria-expanded={panel === "add"}>
            {panel === "add" ? "Close" : "Add to library"}
          </button>
        </div>
      </div>

      {msg && <div className={`notice ${msg.ok ? "ok" : "err"}`}>{msg.text}</div>}
      {archive && (
        <div className={`verdict ${archive.ok ? "ok" : "bad"}`} style={{ marginBottom: 20 }}>
          <strong>{archive.ok ? "Archive intact" : "Archive check found problems"}</strong>
          <span>
            {archive.ok
              ? `All ${archive.files_checked} files were re-read and match the fingerprints taken when they were added. The custody ledger's ${archive.ledger.entries} entries are unbroken.`
              : `${archive.files_with_problems.length} of ${archive.files_checked} files failed the check${archive.ledger.ok ? "" : ", and the custody ledger has been altered"}.`}
            {" "}Ledger seal <code>{archive.ledger.latest_hash.slice(0, 16)}</code>. Note it down: if anyone rewrites history later, it will no longer match.
          </span>
          {!archive.ok && (
            <ul>
              {archive.ledger.problems.map((x) => <li key={x}>{x}</li>)}
              {archive.files_with_problems.map((f) => (
                <li key={f.document_id}><button className="link-btn" onClick={() => setOpen(f.document_id)}>{f.title}</button>: {f.problems.join(" ")}</li>
              ))}
            </ul>
          )}
          <button className="link-btn" style={{ marginTop: 8 }} onClick={() => setArchive(null)}>Dismiss</button>
        </div>
      )}

      <div className="section">
        {panel === "verify" && <VerifyCopy onOpen={setOpen} />}
        {panel === "add" && (
          <AddForm
            matters={matters}
            visibilities={visibilities}
            onDone={(m) => {
              setMsg(m);
              if (m.ok) {
                setPanel(null);
                load();
              }
            }}
          />
        )}
        <div className="section-head">
          <h2>{docs.length} {docs.length === 1 ? "item" : "items"}</h2>
          <span style={{ flex: 1 }} />
          <select className="select" aria-label="Show matter" value={filter} onChange={(e) => setFilter(e.target.value)} style={{ width: "auto", minWidth: 220 }}>
            <option value="">All matters and firm files</option>
            {matters.map((m) => <option key={m.id} value={m.id}>{m.client_name}, {m.name}</option>)}
          </select>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>Title</th>
              <th className="hide-sm">Who can see it</th>
              <th className="hide-sm">Type</th>
              <th>Status</th>
              <th className="hide-sm">Added</th>
              <th aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.id}>
                <td>
                  <button className="title-btn" onClick={() => setOpen(d.id)}>{d.title}</button>
                  <div className="sub">
                    {d.version > 1 ? `Version ${d.version}` : d.filename}
                    {d.needs_ocr === "true" ? ", some scanned pages couldn't be read" : ""}
                  </div>
                  {!!d.metadata_warnings && (
                    <button className="flag" onClick={() => setOpen(d.id)}>
                      {d.metadata_warnings} metadata {d.metadata_warnings === 1 ? "warning" : "warnings"}
                    </button>
                  )}
                </td>
                <td className="hide-sm">
                  {d.visibility === "matter" ? (
                    <span className="matter" style={{ ["--matter" as string]: matterColour(d.client_name) }}>
                      {d.client_name}
                    </span>
                  ) : d.visibility === "hr" ? "HR and partners" : "Everyone"}
                  {d.visibility === "matter" && <div className="sub">{d.matter_name}</div>}
                </td>
                <td className="hide-sm">
                  {KIND_LABEL[d.kind]}
                  {d.speaker_count && <div className="sub">{d.speaker_count} speakers</div>}
                </td>
                <td>
                  <span className={`status ${d.status}`}>{d.status === "ready" ? "Searchable" : d.status === "failed" ? "Failed" : "Processing"}</span>
                  {d.error && <div className="sub" style={{ color: "var(--red)" }}>{d.error}</div>}
                </td>
                <td className="hide-sm">
                  {new Date(d.created_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}
                  <div className="sub">{d.uploaded_by?.replace(/\s*\(.*\)/, "")}</div>
                </td>
                <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                  <button className="btn quiet small" onClick={() => setOpen(d.id)}>Record</button>
                  {me.capabilities.delete_documents && (
                    <button className="btn danger small hide-sm" style={{ marginLeft: 6 }} onClick={() => remove(d)}>Delete</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!docs.length && <div className="empty">Nothing here yet. Add a document, a call recording or a voice note.</div>}
      </div>
      {open && <FileDetails id={open} onClose={() => setOpen(null)} />}
    </>
  );
}

function AddForm({ matters, visibilities, onDone }: {
  matters: Matter[];
  visibilities: { v: Visibility; label: string }[];
  onDone: (m: { ok: boolean; text: string }) => void;
}) {
  const [mode, setMode] = useState<Mode>("document");
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [visibility, setVisibility] = useState<Visibility>(visibilities[0]?.v || "firm");
  const [matterId, setMatterId] = useState("");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  const needsMatter = visibility === "matter" && !matterId;

  async function submit(f: File | null = file) {
    if (!f) return;
    if (needsMatter) {
      onDone({ ok: false, text: "Choose the matter this belongs to." });
      return;
    }
    setBusy(true);
    const form = new FormData();
    form.append("file", f);
    form.append("title", title);
    form.append("visibility", visibility);
    if (visibility === "matter") form.append("matter_id", matterId);
    if (mode !== "document") {
      form.append("kind", mode);
      form.append("consent_confirmed", String(mode === "voice_note" || consent));
    }
    try {
      await api(mode === "document" ? "/v1/documents" : "/v1/recordings", { method: "POST", body: form });
      onDone({ ok: true, text: `Added "${title || f.name}". It will be searchable in a moment.` });
    } catch (e) {
      onDone({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="drawer" style={{ borderTop: 0, borderBottom: "1px solid var(--line-soft)", borderRadius: "var(--r-lg) var(--r-lg) 0 0" }}>
      <div className="segmented" role="group" aria-label="What are you adding">
        {(["document", "meeting", "voice_note"] as Mode[]).map((m) => (
          <button key={m} type="button" aria-pressed={mode === m} onClick={() => { setMode(m); setFile(null); }}>
            {m === "document" ? "Document" : m === "meeting" ? "Call or meeting recording" : "Voice note"}
          </button>
        ))}
      </div>

      <div className="grid cols-3" style={{ marginTop: 18 }}>
        <div className="field">
          <label htmlFor="add-title">Title</label>
          <input id="add-title" className="input" value={title} onChange={(e) => setTitle(e.target.value)}
            placeholder={mode === "document" ? "Lease agreement, Flat 702" : mode === "meeting" ? "Call with Mr Mehta, 3 Nov" : "After call with Mr Mehta"} />
        </div>
        <div className="field">
          <label htmlFor="add-vis">Who can see it</label>
          <select id="add-vis" className="select" value={visibility} onChange={(e) => setVisibility(e.target.value as Visibility)}>
            {visibilities.map((v) => <option key={v.v} value={v.v}>{v.label}</option>)}
          </select>
        </div>
        {visibility === "matter" && (
          <div className="field">
            <label htmlFor="add-matter">Matter</label>
            <select id="add-matter" className="select" value={matterId} onChange={(e) => setMatterId(e.target.value)}>
              <option value="">Choose a matter</option>
              {matters.map((m) => <option key={m.id} value={m.id}>{m.client_name}, {m.name}</option>)}
            </select>
          </div>
        )}
      </div>

      <div style={{ marginTop: 18 }}>
        {mode === "voice_note" ? (
          <div className="dropzone" style={{ cursor: "default" }}>
            <Recorder onDone={(f) => submit(f)} label="Record voice note" onError={(t) => onDone({ ok: false, text: t })} />
            <div>
              <div style={{ fontWeight: 600, fontSize: "var(--t-sm)" }}>Record a short note after a call</div>
              <div className="muted">For example: “Client agreed to the 60-day notice and wants the draft by Friday.”</div>
            </div>
          </div>
        ) : (
          <label className="dropzone">
            <input ref={picker} type="file"
              accept={mode === "document" ? ".pdf,.docx,.txt,.md" : ".mp3,.m4a,.wav,.ogg,.opus,.webm,.mp4,.flac"}
              onChange={(e) => setFile(e.target.files?.[0] || null)} />
            <span className="btn quiet small" aria-hidden="true">Choose file</span>
            <span className="muted">
              {file ? file.name : mode === "document" ? "PDF, Word (.docx) or text" : "MP3, M4A, WAV, WebM or MP4 audio"}
            </span>
          </label>
        )}
      </div>

      {mode !== "voice_note" && (
        <div className="row-end" style={{ display: "flex", alignItems: "center", gap: 16, marginTop: 16, flexWrap: "wrap" }}>
          {mode === "meeting" && (
            <label className="check">
              <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
              Everyone on this recording was told it is being recorded.
            </label>
          )}
          <span style={{ flex: 1 }} />
          <button className="btn" disabled={busy || !file || needsMatter || (mode === "meeting" && !consent)} onClick={() => submit()}>
            {busy ? "Adding…" : "Add to library"}
          </button>
        </div>
      )}
    </div>
  );
}

export default function Page() {
  return (
    <Shell>
      <Library />
    </Shell>
  );
}
