import { useEffect, useMemo, useRef, useState } from "react";
import { fileUrl } from "../url.js";
import { FRAME_DOC } from "./ankiFrame.js";

const b64 = (s) => {
  const bytes = new TextEncoder().encode(s);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
};

/** The card as Anki shows it (see ankiFrame.js). `side` is "front" or "back"; onEdit(field, value) reports the text
 *  the person typed into the question / answer. The question and answer props are only read when a new card arrives. */
export default function AnkiCard({ card, side, highlight, question, answer, onEdit }) {
  const frame = useRef(null);
  const edit = useRef(onEdit);
  edit.current = onEdit;
  const [ready, setReady] = useState(false);
  const [height, setHeight] = useState(240);
  const latest = useRef({ question, answer, highlight });
  latest.current = { question, answer, highlight };

  const media = useMemo(() => {
    const out = {};
    if (card.svg_name) out[card.svg_name] = `data:image/svg+xml;base64,${b64(card.svg)}`;
    if (card.image) out[card.image_name] = new URL(fileUrl(card.cc, card.image), window.location.href).href;
    return out;
  }, [card]);

  useEffect(() => {
    const on = (e) => {
      if (e.source !== frame.current?.contentWindow) return;
      const m = e.data ?? {};
      if (m.type === "size") setHeight(m.height);
      else if (m.type === "edit") edit.current(m.field, m.value);
    };
    window.addEventListener("message", on);
    return () => window.removeEventListener("message", on);
  }, []);

  useEffect(() => {
    if (!ready) return;
    const { question: q, answer: a, highlight: h } = latest.current;
    frame.current.contentWindow.postMessage({ type: "card", front: card.front, back: card.back, css: card.css, media, question: q, answer: a, highlight: h }, "*");
  }, [ready, card, media]);

  useEffect(() => { if (ready) frame.current.contentWindow.postMessage({ type: "side", side }, "*"); }, [side]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (ready) frame.current.contentWindow.postMessage({ type: "highlight", highlight }, "*"); }, [highlight]); // eslint-disable-line react-hooks/exhaustive-deps

  return <iframe ref={frame} className="anki-frame" title="Anki" sandbox="allow-scripts" scrolling="no" srcDoc={FRAME_DOC}
    style={{ height }} onLoad={() => setReady(true)} />;
}
