"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import Mark from "@/components/Mark";
import { api, getToken, Me, setToken } from "@/lib/api";
import { cleanName, initials, ROLE_LABEL } from "@/lib/ui";

const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext) as Me;

const LINKS = [
  { href: "/", label: "Ask", show: () => true },
  { href: "/library", label: "Library", show: () => true },
  { href: "/admin", label: "People & matters", show: (m: Me) => m.capabilities.manage_users || m.capabilities.manage_matters || m.capabilities.enroll_speakers },
  { href: "/audit", label: "Audit log", show: (m: Me) => m.capabilities.view_audit },
];

export default function Shell({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [firm, setFirm] = useState("");
  const [open, setOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const router = useRouter();
  const path = usePathname();

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    api<Me>("/v1/auth/me").then(setMe).catch(() => router.replace("/login"));
    api<{ firm: string }>("/v1/health").then((h) => setFirm(h.firm)).catch(() => {});
  }, [router]);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !menuRef.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  if (!me) return null;

  return (
    <MeContext.Provider value={me}>
      <header className="bar">
        <div className="bar-inner">
          <Link href="/" className="mark">
            <Mark />
            <span>Firm Memory</span>
          </Link>
          <nav className="nav" aria-label="Main">
            {LINKS.filter((l) => l.show(me)).map((l) => (
              <Link key={l.href} href={l.href} aria-current={path === l.href ? "page" : undefined}>
                {l.label}
              </Link>
            ))}
          </nav>
          <div className="bar-end">
            <span className="firm-name">{firm}</span>
            <div className="user" ref={menuRef}>
              <button className="user-btn" aria-haspopup="true" aria-expanded={open} onClick={() => setOpen(!open)}>
                <span className="avatar" aria-label={me.name}>{initials(me.name).toUpperCase()}</span>
              </button>
              {open && (
                <div className="menu" role="menu">
                  <div className="who">{cleanName(me.name)}</div>
                  <div className="meta">{ROLE_LABEL[me.role]}, {me.email}</div>
                  <button
                    className="btn quiet small"
                    role="menuitem"
                    style={{ width: "100%" }}
                    onClick={() => {
                      setToken(null);
                      router.replace("/login");
                    }}
                  >
                    Sign out
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </header>
      <main className="page">{children}</main>
    </MeContext.Provider>
  );
}
