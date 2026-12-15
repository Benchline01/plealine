"use client";

import { useEffect, useState } from "react";
import { apiBlob, Citation, formatTime } from "@/lib/api";
import { matterColour } from "@/lib/ui";

/** Answer text with clickable source numbers. */
export function AnswerText({ text, active, onRef }: { text: string; active: number | null; onRef: (n: number) => void }) {
  const parts = text.split(/(\[\d+\])/g);
  return (
    <div className="answer">
      {parts.map((p, i) => {
        const m = p.match(/^\[(\d+)\]$/);
        if (!m) return <span key={i}>{p}</span>;
        const n = Number(m[1]);
        return (
          <button key={i} className="ref" aria-pressed={active === n} aria-label={`Source ${n}`} onClick={() => onRef(n)}>
            {n}
          </button>
        );
      })}
    </div>
  );
}

function where(c: Citation): string {
  if (c.start_sec != null) {
    const who = c.speaker ? `, ${c.speaker}` : "";
    return `${c.kind === "voice_note" ? "Voice note" : "Call"} at ${formatTime(c.start_sec)}${who}`;
  }
  return c.page != null ? `Page ${c.page}` : "";
}

export function SourceCard({ c, active }: { c: Citation; active: boolean }) {
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [error, setError] = useState("");
  const isCall = c.kind !== "document";

  useEffect(() => () => {
    if (audioUrl) URL.revokeObjectURL(audioUrl);
  }, [audioUrl]);

  async function open() {
    setError("");
    try {
      const blob = await apiBlob(`/v1/documents/${c.document_id}/file`);
      if (isCall) {
        if (!blob.type.startsWith("audio/") && !blob.type.startsWith("video/")) {
          setError("This call was added as a transcript, so there's no audio to play.");
          return;
        }
        setAudioUrl(URL.createObjectURL(blob));
        return;
      }
      const url = URL.createObjectURL(blob);
      window.open(c.page ? `${url}#page=${c.page}` : url, "_blank", "noopener");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <article id={`source-${c.n}`} className={`source ${active ? "active" : ""}`} style={{ ["--matter" as string]: matterColour(c.client) }}>
      <div className="source-top">
        <span className="source-n">{c.n}</span>
        <div>
          <div className="source-title">{c.title}</div>
          <div className="source-where">{[where(c), c.client].filter(Boolean).join(", ")}</div>
        </div>
      </div>
      <blockquote>{c.quote}</blockquote>
      <button className="btn quiet small" onClick={open}>
        {isCall ? `Play from ${formatTime(c.start_sec)}` : c.page ? `Open page ${c.page}` : "Open document"}
      </button>
      {audioUrl && (
        <audio
          src={audioUrl}
          controls
          autoPlay
          onLoadedMetadata={(e) => {
            (e.target as HTMLAudioElement).currentTime = Math.max(0, (c.start_sec || 0) - 1);
          }}
        />
      )}
      {error && <p className="muted" style={{ color: "var(--red)", margin: "8px 0 0" }}>{error}</p>}
    </article>
  );
}
