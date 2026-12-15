"use client";

import { useCallback, useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { api, apiBlob } from "@/lib/api";
import { cleanName } from "@/lib/ui";

interface AuditRow {
  id: number;
  at: string;
  action: string;
  target_type: string | null;
  target_id: string | null;
  detail: Record<string, unknown>;
  user_name: string | null;
}

const ACTIONS: { id: string; label: string }[] = [
  { id: "", label: "Everything" },
  { id: "ask", label: "Questions" },
  { id: "open", label: "Files opened" },
  { id: "upload", label: "Files added" },
  { id: "delete", label: "Files deleted" },
  { id: "login", label: "Sign-ins" },
  { id: "login_failed", label: "Failed sign-ins" },
  { id: "set_matter_members", label: "Matter access changes" },
  { id: "enroll_speaker", label: "Voices enrolled" },
];

const VERB: Record<string, string> = {
  ask: "asked", open: "opened", upload: "added", delete: "deleted", login: "signed in", login_failed: "failed to sign in",
  create_user: "added a user", update_user: "changed a user", create_matter: "opened a matter", create_client: "added a client",
  set_matter_members: "changed who is on a matter", enroll_speaker: "enrolled a voice", delete_speaker: "deleted a voiceprint",
  run_retention: "ran the retention clean-up",
};

function detail(r: AuditRow): React.ReactNode {
  const d = r.detail;
  if (r.action === "ask") {
    const n = Array.isArray(d.sources) ? d.sources.length : 0;
    return (
      <>
        <span style={{ fontFamily: "var(--serif)" }}>“{String(d.question || "")}”</span>
        <div className="sub">{d.refused ? (d.reason === "no_access" ? "Refused: no access to that matter" : "No answer found") : `Answered from ${n} source${n === 1 ? "" : "s"}`}</div>
      </>
    );
  }
  if (r.action === "upload" || r.action === "delete") return String(d.title || "");
  if (r.action === "open") return d.what === "transcript" ? "A call transcript" : "A file";
  if (r.action === "login_failed") return String(d.email || "");
  if (d.name) return String(d.name);
  return null;
}

function Audit() {
  const [rows, setRows] = useState<AuditRow[]>([]);
  const [action, setAction] = useState("");

  const load = useCallback(() => {
    api<AuditRow[]>(`/v1/audit?limit=300${action ? `&action=${action}` : ""}`).then(setRows).catch(() => {});
  }, [action]);
  useEffect(load, [load]);

  async function exportCsv() {
    const blob = await apiBlob(`/v1/audit/export.csv${action ? `?action=${action}` : ""}`);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "audit-log.csv";
    a.click();
    URL.revokeObjectURL(a.href);
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Audit log</h1>
          <p>Who asked, opened, added or deleted what, and when. Entries can't be edited or removed.</p>
        </div>
        <div className="actions"><button className="btn quiet" onClick={exportCsv}>Export CSV</button></div>
      </div>
      <div className="section">
        <div className="section-head">
          <select className="select" aria-label="Show" value={action} onChange={(e) => setAction(e.target.value)} style={{ width: "auto", minWidth: 220 }}>
            {ACTIONS.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
          </select>
          <span className="muted">Latest {rows.length}</span>
        </div>
        <table className="table">
          <thead><tr><th style={{ width: 170 }}>When</th><th style={{ width: 240 }}>Who</th><th>Details</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="muted" style={{ whiteSpace: "nowrap" }}>
                  {new Date(r.at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })},{" "}
                  {new Date(r.at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}
                </td>
                <td>
                  <span className="title">{r.user_name ? cleanName(r.user_name) : "Someone"}</span>{" "}
                  <span className="muted">{VERB[r.action] || r.action}</span>
                </td>
                <td>{detail(r)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <div className="empty">Nothing recorded for this filter yet.</div>}
      </div>
    </>
  );
}

export default function Page() {
  return (
    <Shell>
      <Audit />
    </Shell>
  );
}
