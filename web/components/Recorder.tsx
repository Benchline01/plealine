"use client";

import { useEffect, useRef, useState } from "react";

function MicIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </svg>
  );
}

/** Records from the microphone and hands back an audio file. Needs HTTPS or localhost. */
export default function Recorder({ onDone, label = "Record", onError, disabled = false }: {
  onDone: (file: File) => void;
  disabled?: boolean;
  label?: string;
  onError?: (message: string) => void;
}) {
  const [recording, setRecording] = useState(false);
  const rec = useRef<MediaRecorder | null>(null);
  const [starting, setStarting] = useState(false);
  const streamRef = useRef<MediaStream | null>(null);
  const mounted = useRef(false);
  const doneRef = useRef(onDone);
  doneRef.current = onDone;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (rec.current) {
        rec.current.onstop = null;
        if (rec.current.state !== "inactive") rec.current.stop();
      }
      streamRef.current?.getTracks().forEach(t => t.stop());
    };
  }, []);

  async function start() {
    if (disabled || starting) return;
    setStarting(true);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mounted.current) {
        stream.getTracks().forEach(t => t.stop());
        return;
      }
      streamRef.current = stream;
      const mr = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      mr.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      mr.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const type = mr.mimeType || "audio/webm";
        const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
        rec.current = null;
        streamRef.current = null;
        if (mounted.current) {
          setRecording(false);
          doneRef.current(new File(chunks, `recording.${ext}`, { type }));
        }
      };
      mr.start();
      rec.current = mr;
      setRecording(true);
    } catch {
      streamRef.current?.getTracks().forEach(t => t.stop());
      streamRef.current = null;
      onError?.("The microphone isn't available. Allow microphone access in your browser.");
    } finally {
      if (mounted.current) setStarting(false);
    }
  }

  function stop() {
    rec.current?.stop();
    setRecording(false);
  }

  return (
    <button
      type="button"
      disabled={starting || (disabled && !recording)}
      className={`mic ${recording ? "live" : ""}`}
      title={recording ? "Stop recording" : label}
      aria-label={recording ? "Stop recording" : label}
      aria-pressed={recording}
      onClick={recording ? stop : start}
    >
      {recording ? <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><rect width="12" height="12" rx="2" fill="currentColor" /></svg> : <MicIcon />}
    </button>
  );
}
