"use client";

import { useCallback, useEffect, useState } from "react";
import Shell, { useMe } from "@/components/Shell";
import { api, Matter } from "@/lib/api";
import { cleanName, matterColour, ROLE_LABEL } from "@/lib/ui";

interface UserRow { id: string; name: string; role: string; email?: string; active?: boolean }
interface Client { id: string; name: string }
interface Speaker { id: string; name: string; consent_ref: string; consent_at: string }
type Tab = "matters" | "users" | "voices";
type Run = (fn: () => Promise<unknown>, ok: string) => Promise<void>;

const ROLES = ["partner", "associate", "clerk", "hr", "admin"];

function Admin() {
  const me = useMe();
  const tabs: { id: Tab; label: string }[] = [
    ...(me.capabilities.manage_matters ? [{ id: "matters" as Tab, label: "Matters" }] : []),
    ...(me.capabilities.manage_users ? [{ id: "users" as Tab, label: "Users" }] : []),
    ...(me.capabilities.enroll_speakers ? [{ id: "voices" as Tab, label: "Enrolled voices" }] : []),
  ];
  const [tab, setTab] = useState<Tab>(tabs[0]?.id || "matters");
  const [users, setUsers] = useState<UserRow[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [matters, setMatters] = useState<Matter[]>([]);
  const [speakers, setSpeakers] = useState<Speaker[]>([]);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const load = useCallback(() => {
    api<UserRow[]>("/v1/users").then(setUsers).catch(() => {});
    api<Client[]>("/v1/clients").then(setClients).catch(() => {});
    api<Matter[]>("/v1/matters").then(setMatters).catch(() => {});
    if (me.capabilities.enroll_speakers) api<Speaker[]>("/v1/speakers").then(setSpeakers).catch(() => {});
  }, [me]);
  useEffect(load, [load]);

  const run: Run = async (fn, ok) => {
    try {
      await fn();
      setMsg({ ok: true, text: ok });
      load();
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    }
  };

  return (
    <>
      <div className="page-head">
        <div>
          <h1>People & matters</h1>
          <p>Who is on a matter decides what they can search. Every change here is recorded in the audit log.</p>
        </div>
      </div>
      {tabs.length > 1 && (
        <div className="segmented" role="tablist" style={{ marginBottom: 20 }}>
          {tabs.map((t) => (
            <button key={t.id} role="tab" aria-pressed={tab === t.id} aria-selected={tab === t.id} onClick={() => { setTab(t.id); setMsg(null); }}>
              {t.label}
            </button>
          ))}
        </div>
      )}
      {msg && <div className={`notice ${msg.ok ? "ok" : "err"}`}>{msg.text}</div>}
      {tab === "matters" && <Matters users={users} clients={clients} matters={matters} run={run} />}
      {tab === "users" && <Users users={users} run={run} />}
      {tab === "voices" && <Voices users={users} speakers={speakers} run={run} />}
    </>
  );
}

function Matters({ users, clients, matters, run }: { users: UserRow[]; clients: Client[]; matters: Matter[]; run: Run }) {
  const [clientName, setClientName] = useState("");
  const [clientId, setClientId] = useState("");
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const nameOf = (id: string) => cleanName(users.find((u) => u.id === id)?.name || "Unknown");
  const assignable = users.filter((u) => ["associate", "clerk", "hr"].includes(u.role));

  return (
    <>
      <div className="section">
        <div className="section-head">
          <h2>Open a matter</h2>
          <p>Partners see every matter. Add associates, clerks and HR to the matters they work on.</p>
        </div>
        <div className="section-body">
          <div className="grid cols-4" style={{ alignItems: "end" }}>
            <div className="field">
              <label htmlFor="m-client">Client</label>
              <select id="m-client" className="select" value={clientId} onChange={(e) => setClientId(e.target.value)}>
                <option value="">Choose a client</option>
                {clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="m-name">Matter name</label>
              <input id="m-name" className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Supply dispute with Nirmal" />
            </div>
            <div className="field">
              <label htmlFor="m-code">Reference</label>
              <input id="m-code" className="input" value={code} onChange={(e) => setCode(e.target.value)} placeholder="KAP-2026-02" />
            </div>
            <button className="btn" disabled={!clientId || !name || !code}
              onClick={() => run(() => api("/v1/matters", { method: "POST", body: JSON.stringify({ client_id: clientId, name, code }) }).then(() => { setName(""); setCode(""); }), `Opened ${name}.`)}>
              Open matter
            </button>
          </div>
          <div className="grid cols-4" style={{ alignItems: "end", marginTop: 14 }}>
            <div className="field" style={{ gridColumn: "span 2" }}>
              <label htmlFor="c-name">New client</label>
              <input id="c-name" className="input" value={clientName} onChange={(e) => setClientName(e.target.value)} placeholder="Client or company name" />
            </div>
            <button className="btn quiet" disabled={!clientName.trim()}
              onClick={() => run(() => api("/v1/clients", { method: "POST", body: JSON.stringify({ name: clientName }) }).then(() => setClientName("")), `Added ${clientName}.`)}>
              Add client
            </button>
          </div>
        </div>
      </div>

      <div className="section">
        <div className="section-head"><h2>Matters and who is on them</h2></div>
        <table className="table">
          <thead><tr><th>Matter</th><th>People on it</th><th className="hide-sm">Add someone</th></tr></thead>
          <tbody>
            {matters.map((m) => (
              <tr key={m.id}>
                <td>
                  <span className="matter title" style={{ ["--matter" as string]: matterColour(m.client_name) }}>{m.client_name}</span>
                  <div className="sub">{m.name}, {m.code}</div>
                </td>
                <td>
                  <div className="people">
                    {m.member_ids.map((id) => (
                      <span key={id} className="person">
                        {nameOf(id)}
                        <button aria-label={`Remove ${nameOf(id)}`}
                          onClick={() => run(() => api(`/v1/matters/${m.id}/members`, { method: "PUT", body: JSON.stringify({ user_ids: m.member_ids.filter((x) => x !== id) }) }), `Removed ${nameOf(id)} from ${m.client_name}.`)}>
                          ×
                        </button>
                      </span>
                    ))}
                    {!m.member_ids.length && <span className="muted">Partners only</span>}
                  </div>
                </td>
                <td className="hide-sm" style={{ width: 220 }}>
                  <select className="select" aria-label={`Add someone to ${m.name}`} value=""
                    onChange={(e) => e.target.value && run(() => api(`/v1/matters/${m.id}/members`, { method: "PUT", body: JSON.stringify({ user_ids: [...m.member_ids, e.target.value] }) }), `Added ${nameOf(e.target.value)} to ${m.client_name}.`)}>
                    <option value="">Choose a person</option>
                    {assignable.filter((u) => !m.member_ids.includes(u.id)).map((u) => <option key={u.id} value={u.id}>{cleanName(u.name)}</option>)}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!matters.length && <div className="empty">No matters yet. Open one above.</div>}
      </div>
    </>
  );
}

function Users({ users, run }: { users: UserRow[]; run: Run }) {
  const blank = { email: "", name: "", password: "", role: "associate" };
  const [form, setForm] = useState(blank);
  return (
    <>
      <div className="section">
        <div className="section-head"><h2>Add a person</h2><p>They can change the temporary password after signing in.</p></div>
        <div className="section-body">
          <div className="grid cols-4" style={{ alignItems: "end" }}>
            <div className="field"><label htmlFor="u-name">Name</label><input id="u-name" className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
            <div className="field"><label htmlFor="u-email">Work email</label><input id="u-email" type="email" className="input" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
            <div className="field"><label htmlFor="u-pw">Temporary password</label><input id="u-pw" type="password" className="input" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="At least 10 characters" /></div>
            <div className="field">
              <label htmlFor="u-role">Role</label>
              <select id="u-role" className="select" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
              </select>
            </div>
          </div>
          <div style={{ marginTop: 14, textAlign: "right" }}>
            <button className="btn" disabled={!form.email || !form.name || form.password.length < 10}
              onClick={() => run(() => api("/v1/users", { method: "POST", body: JSON.stringify(form) }).then(() => setForm(blank)), `Added ${form.name}.`)}>
              Add person
            </button>
          </div>
        </div>
      </div>
      <div className="section">
        <div className="section-head"><h2>{users.length} people</h2></div>
        <table className="table">
          <thead><tr><th>Name</th><th>Role</th><th aria-label="Access" /></tr></thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id}>
                <td><div className="title">{cleanName(u.name)}</div><div className="sub">{u.email}</div></td>
                <td style={{ width: 200 }}>
                  <select className="select" aria-label={`Role for ${u.name}`} value={u.role}
                    onChange={(e) => run(() => api(`/v1/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ role: e.target.value }) }), `${cleanName(u.name)} is now ${ROLE_LABEL[e.target.value]}.`)}>
                    {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
                  </select>
                </td>
                <td style={{ textAlign: "right" }}>
                  {u.active ? (
                    <button className="btn danger small" onClick={() => run(() => api(`/v1/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ active: false }) }), `Removed access for ${cleanName(u.name)}.`)}>Remove access</button>
                  ) : (
                    <button className="btn quiet small" onClick={() => run(() => api(`/v1/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ active: true }) }), `Restored access for ${cleanName(u.name)}.`)}>Restore access</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Voices({ users, speakers, run }: { users: UserRow[]; speakers: Speaker[]; run: Run }) {
  const [name, setName] = useState("");
  const [userId, setUserId] = useState("");
  const [consentRef, setConsentRef] = useState("");
  const [file, setFile] = useState<File | null>(null);

  function enroll() {
    const form = new FormData();
    form.append("name", name);
    form.append("consent_ref", consentRef);
    if (userId) form.append("user_id", userId);
    if (file) form.append("audio", file);
    run(() => api("/v1/speakers", { method: "POST", body: form }).then(() => { setName(""); setConsentRef(""); setFile(null); setUserId(""); }), `Enrolled ${name}'s voice.`);
  }

  return (
    <>
      <div className="section">
        <div className="section-head">
          <h2>Enrol a voice</h2>
          <p>Call transcripts then show this person's name. Only with their signed consent.</p>
        </div>
        <div className="section-body">
          <div className="grid cols-3">
            <div className="field">
              <label htmlFor="v-user">Staff member</label>
              <select id="v-user" className="select" value={userId}
                onChange={(e) => { setUserId(e.target.value); const u = users.find((x) => x.id === e.target.value); if (u) setName(cleanName(u.name)); }}>
                <option value="">Someone outside the firm</option>
                {users.map((u) => <option key={u.id} value={u.id}>{cleanName(u.name)}</option>)}
              </select>
            </div>
            <div className="field"><label htmlFor="v-name">Name in transcripts</label><input id="v-name" className="input" value={name} onChange={(e) => setName(e.target.value)} /></div>
            <div className="field"><label htmlFor="v-consent">Consent form reference</label><input id="v-consent" className="input" value={consentRef} onChange={(e) => setConsentRef(e.target.value)} placeholder="CONSENT-2026-014" /></div>
          </div>
          <div style={{ display: "flex", gap: 14, alignItems: "center", marginTop: 14, flexWrap: "wrap" }}>
            <label className="dropzone" style={{ flex: 1, minWidth: 260 }}>
              <input type="file" accept=".wav,.m4a,.mp3,.webm,.ogg" onChange={(e) => setFile(e.target.files?.[0] || null)} />
              <span className="btn quiet small" aria-hidden="true">Choose recording</span>
              <span className="muted">{file ? file.name : "10 to 30 seconds of this person speaking alone"}</span>
            </label>
            <button className="btn" disabled={!name || !consentRef.trim() || !file} onClick={enroll}>Enrol voice</button>
          </div>
        </div>
      </div>
      <div className="section">
        <div className="section-head"><h2>Enrolled voices</h2><p>Delete a voiceprint when the person leaves or asks.</p></div>
        <table className="table">
          <thead><tr><th>Name</th><th>Consent</th><th aria-label="Actions" /></tr></thead>
          <tbody>
            {speakers.map((s) => (
              <tr key={s.id}>
                <td className="title">{s.name}</td>
                <td>{s.consent_ref}<div className="sub">Given {new Date(s.consent_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}</div></td>
                <td style={{ textAlign: "right" }}>
                  <button className="btn danger small" onClick={() => confirm(`Delete ${s.name}'s voiceprint?`) && run(() => api(`/v1/speakers/${s.id}`, { method: "DELETE" }), `Deleted ${s.name}'s voiceprint.`)}>Delete voiceprint</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!speakers.length && <div className="empty">No voices enrolled. Calls will show “Speaker 1”, “Speaker 2” until someone is enrolled.</div>}
      </div>
    </>
  );
}

export default function Page() {
  return (
    <Shell>
      <Admin />
    </Shell>
  );
}
