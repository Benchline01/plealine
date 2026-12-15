"use client";

import { useEffect, useRef, useState } from "react";

/** Read the displayed answer with an installed device voice, without another AI call. */
export default function ReadAloud({ text }: { text: string }) {
  const [voice, setVoice] = useState<SpeechSynthesisVoice | null>(null);
  const [supported, setSupported] = useState(true);
  const [speaking, setSpeaking] = useState(false);
  const [error, setError] = useState("");
  const utterance = useRef<SpeechSynthesisUtterance | null>(null);

  useEffect(() => {
    if (!("speechSynthesis" in window)) {
      setSupported(false);
      return;
    }
    const synth = window.speechSynthesis;
    const chooseVoice = () => {
      const local = synth.getVoices().filter(v => v.localService && v.lang.startsWith("en"));
      setVoice(local.find(v => v.lang === navigator.language) || local.find(v => v.default) || local[0] || null);
    };
    chooseVoice();
    synth.addEventListener("voiceschanged", chooseVoice);
    return () => {
      synth.removeEventListener("voiceschanged", chooseVoice);
      if (utterance.current) {
        utterance.current.onend = null;
        utterance.current.onerror = null;
        synth.cancel();
        utterance.current = null;
      }
    };
  }, [text]);

  function toggle() {
    if (speaking) {
      window.speechSynthesis.cancel();
      utterance.current = null;
      setSpeaking(false);
      return;
    }
    if (!voice) return;
    setError("");
    const next = new SpeechSynthesisUtterance(text.replace(/\[\d+\]/g, "").trim());
    next.voice = voice;
    next.lang = voice.lang;
    next.onend = () => { setSpeaking(false); utterance.current = null; };
    next.onerror = event => {
      setSpeaking(false);
      utterance.current = null;
      if (event.error !== "canceled" && event.error !== "interrupted") {
        setError("Audio playback failed. Try Read aloud again.");
      }
    };
    utterance.current = next;
    setSpeaking(true);
    window.speechSynthesis.speak(next);
  }

  return (
    <div style={{ marginTop: 16 }}>
      <button type="button" className="btn" onClick={toggle} disabled={!supported || !voice} aria-pressed={speaking}>
        {speaking ? "Stop reading" : "Read aloud"}
      </button>
      {(!supported || !voice) && <p className="muted" role="status">{supported
        ? "To read answers aloud, enable an English system voice in your device’s speech settings."
        : "Speech playback is not supported in this browser."}</p>}
      {error && <p className="notice err" role="alert">{error}</p>}
    </div>
  );
}
