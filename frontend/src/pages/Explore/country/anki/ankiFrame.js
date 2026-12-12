// The page the card preview lives in. It is a sandboxed iframe, so the note type's own scripts run in it the way
// they do in Anki: the question side is shown, and flipping to the answer side puts the back template in the same
// page (the person's clicks, zoom and pan stay, as in Anki). The parent talks to it with messages:
//   -> { type: "card", front, back, css, media, question, answer, highlight }   a new card (shows its question side)
//   -> { type: "side", side }        "front" | "back"
//   -> { type: "highlight", highlight }
//   <- { type: "size", height }      the card's height, so the iframe can grow to it
//   <- { type: "edit", field, value }  the person changed the question / answer text (the elements with data-edit)
const BASE_CSS = `
html, body { margin: 0; overflow: hidden; background: #161b22; }
.card { font-family: arial; font-size: 20px; text-align: center; color: #e6edf3; background: #161b22; padding: 20px; box-sizing: border-box; }
.card img { max-width: 100%; height: auto; }
.card hr { border: 0; border-top: 1px solid #2a3340; margin: 16px 0; }
.card input#typeans { width: 80%; font-size: 20px; text-align: center; padding: 6px; box-sizing: border-box; color: inherit; background: #0d1117; border: 1px solid #2a3340; border-radius: 6px; }
.card [data-edit] { display: inline-block; min-width: 4em; min-height: 1.3em; padding: 0 4px; border-radius: 4px; cursor: text; white-space: pre-wrap; outline: none; }
.card [data-edit]:hover { background: rgba(120, 120, 120, .2); }
.card [data-edit].editing { background: #0d1117; box-shadow: 0 0 0 1px #2d7ea3; }
`;

const BOOT = `
(function () {
  var root = document.getElementById("qa");
  var st = { front: "", back: "", media: {}, q: "", a: "", hl: false, side: "front" };
  var esc = function (t) { return String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#x27;"); };
  var rich = function (t) {
    return esc(t).replace(/\\*\\*(.+?)\\*\\*/g, "<b>$1</b>").replace(/__(.+?)__/g, "<u>$1</u>").replace(/\\*(.+?)\\*/g, "<i>$1</i>")
      .replace(/\\[([^\\]]+)\\]\\((https?:\\/\\/[^\\s)]+)\\)/g, '<a href="$2">$1</a>').replace(/\\n/g, "<br>");
  };
  function size() { parent.postMessage({ type: "size", height: Math.ceil(root.getBoundingClientRect().height) }, "*"); }
  function fill() {
    root.querySelectorAll("[data-edit]").forEach(function (el) {
      var v = el.getAttribute("data-edit") === "question" ? st.q : st.a;
      if (el.hasAttribute("data-rich")) el.innerHTML = rich(v); else el.textContent = v;
    });
  }
  function show() {
    var html = (st.side === "back" ? st.back : st.front).split("@@HIGHLIGHT@@").join(st.hl ? "true" : "false");
    Object.keys(st.media).forEach(function (n) { html = html.split('src="' + n + '"').join('src="' + st.media[n] + '"'); });
    root.innerHTML = html;
    fill();
    root.querySelectorAll("script").forEach(function (old) {
      var s = document.createElement("script");
      s.text = old.text;
      old.parentNode.replaceChild(s, old);
    });
    fill();
    size();
  }
  function edit(el) {
    if (el.isContentEditable) return;
    var field = el.getAttribute("data-edit");
    var before = field === "question" ? st.q : st.a;
    el.textContent = before;
    el.contentEditable = "plaintext-only";
    if (el.contentEditable !== "plaintext-only") el.contentEditable = "true";
    el.classList.add("editing");
    var done = function () {
      var v = el.textContent.replace(/\\n+$/, "");
      el.removeEventListener("blur", done);
      el.removeEventListener("keydown", key);
      el.removeEventListener("input", size);
      el.removeAttribute("contenteditable");
      el.classList.remove("editing");
      if (field === "question") st.q = v; else st.a = v;
      parent.postMessage({ type: "edit", field: field, value: v }, "*");
      fill();
      size();
    };
    var key = function (e) {
      if (e.key === "Escape") { el.textContent = before; el.blur(); }
      else if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); el.blur(); }
    };
    el.addEventListener("blur", done);
    el.addEventListener("keydown", key);
    el.addEventListener("input", size);
    el.focus();
    var r = document.createRange();
    r.selectNodeContents(el);
    r.collapse(false);
    var sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(r);
    size();
  }
  root.addEventListener("click", function (e) {
    var el = e.target.closest && e.target.closest("[data-edit]");
    if (el) edit(el);
  });
  window.addEventListener("message", function (e) {
    var m = e.data || {};
    if (e.source !== parent) return;
    if (m.type === "card") {
      st.front = m.front; st.back = m.back; st.media = m.media || {}; st.q = m.question; st.a = m.answer; st.hl = !!m.highlight; st.side = "front";
      document.getElementById("note-css").textContent = m.css || "";
      show();
    } else if (m.type === "side") { st.side = m.side; show(); }
    else if (m.type === "highlight") { st.hl = !!m.highlight; st.side = "front"; show(); }
  });
  if (window.ResizeObserver) new ResizeObserver(size).observe(root);
})();
`;

export const FRAME_DOC = `<!doctype html><html><head><meta charset="utf-8"><style>${BASE_CSS}</style><style id="note-css"></style></head>`
  + `<body><div class="card" id="qa"></div><script>${BOOT.replace(/<\/script/g, "<\\/script")}</script></body></html>`;
