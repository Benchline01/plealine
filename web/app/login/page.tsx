"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import Mark from "@/components/Mark";
import { api, setToken } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const { token } = await api<{ token: string }>("/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setToken(token);
      router.replace("/");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <div className="login-card">
        <div className="mark"><Mark size={26} /><span>Firm Memory</span></div>
        <h1>Sign in</h1>
        <p>Use your work email. You'll only see the matters you're on.</p>
        <form onSubmit={submit} className="grid">
          <div className="field">
            <label htmlFor="email">Work email</label>
            <input id="email" className="input" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus />
          </div>
          <div className="field">
            <label htmlFor="pw">Password</label>
            <input id="pw" className="input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          </div>
          <button type="submit" className="btn" disabled={busy} style={{ height: 42, marginTop: 6 }}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
          {error && <div className="notice err" style={{ margin: 0 }}>{error}</div>}
        </form>
      </div>
    </div>
  );
}
