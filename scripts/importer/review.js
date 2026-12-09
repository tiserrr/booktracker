// One-off import review page. All text goes in with textContent: nothing from the files is parsed as HTML.
"use strict";

let P, D;                 // proposal, decisions (only what Vitalii changed)
const books = new Map();  // row -> book
let saveTimer;

const $ = (id) => document.getElementById(id);
function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) n.append(k);
  return n;
}

const authorOf = (b) => (b.authors || []).join(", ");
function lastRead(b) { return b.reads && b.reads.length ? b.reads[b.reads.length - 1] : null; }
function bookYear(b) {
  const r = lastRead(b);
  const d = r && (r.finished_on || r.started_on);
  return d ? d.slice(0, 4) : null;
}
function bookLabel(b) {
  const y = bookYear(b);
  return `${b.title} — ${authorOf(b) || "no author"}${y ? ` (${y})` : ""}`;
}

// The value in force: Vitalii's choice, else the proposal's guess (mirrors review.apply_defaults).
function matchOf(s) { return s.key in D.match ? D.match[s.key] : s.match.book_row; }
function skipOf(s) { return s.key in D.skip ? D.skip[s.key] : s.skip; }
function kindOf(b) { return D.kind[b.row] ?? b.kind_guess.value; }
function seriesOf(b) {
  if (b.row in D.series) return D.series[b.row];
  return b.series_guess ? { name: b.series_guess.name, number: b.series_guess.number } : null;
}

function save() {
  $("saved").textContent = "Saving…";
  clearTimeout(saveTimer);
  saveTimer = setTimeout(async () => {
    try {
      const r = await fetch("/decisions", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(D),
      });
      $("saved").textContent = r.ok ? "Saved" : `Not saved (${r.status})`;
    } catch {
      $("saved").textContent = "Not saved: is the review script still running?";
    }
  }, 350);
  refreshStatus();
}

function refreshStatus() {
  const open = P.sections.filter((s) => !skipOf(s) && matchOf(s) == null).length;
  $("todo").textContent = open ? `${open} retelling${open === 1 ? "" : "s"} still need a book or Skip` : "Every retelling is decided";
  $("todo").classList.toggle("done", open === 0);
  const words = {};
  for (const s of P.sections) {
    const row = matchOf(s);
    if (skipOf(s) || row == null) continue;
    const y = bookYear(books.get(row)) || "no date";
    words[y] = (words[y] || 0) + s.words;
  }
  $("years").textContent = Object.keys(words).sort()
    .map((y) => `${y}: ${words[y].toLocaleString("en")} words`).join("   ");
  for (const s of P.sections) {
    const card = document.querySelector(`[data-key="${s.key}"]`);
    if (card) card.classList.toggle("open", !skipOf(s) && matchOf(s) == null);
  }
}

function sectionCard(s, sortedBooks) {
  const sel = el("select", { "aria-label": `Book for retelling “${s.title}”` });
  sel.append(el("option", { value: "" }, "Choose a book…"), el("option", { value: "skip" }, "Skip this retelling"));
  const best = el("optgroup", { label: "Closest guesses" });
  for (const row of s.match.alternatives) best.append(el("option", { value: String(row) }, bookLabel(books.get(row))));
  const all = el("optgroup", { label: "All books" });
  for (const b of sortedBooks) all.append(el("option", { value: String(b.row) }, bookLabel(b)));
  sel.append(best, all);
  sel.value = skipOf(s) ? "skip" : matchOf(s) == null ? "" : String(matchOf(s));
  sel.addEventListener("change", () => {
    if (sel.value === "skip") { D.match[s.key] = null; D.skip[s.key] = true; }
    else if (sel.value === "") { D.match[s.key] = null; D.skip[s.key] = false; }
    else { D.match[s.key] = Number(sel.value); D.skip[s.key] = false; }
    save();
  });
  const part = s.part ? `part ${s.part}, ` : "";
  return el("div", { class: "card", "data-key": s.key },
    el("div", { class: "doc-title", lang: "uk" }, `“${s.title}”${s.author ? `, ${s.author}` : ""}`),
    el("div", { class: "meta" }, `${part}${s.year || "no year"} heading, ${s.words.toLocaleString("en")} words, match ${Math.round(s.match.confidence * 100)}%`),
    el("div", { class: "preview", lang: "uk" }, s.preview),
    sel);
}

function kindRow(b) {
  const seg = el("div", { class: "seg", role: "group", "aria-label": `Kind of ${b.title}` });
  for (const [v, label] of [["fiction", "Fiction"], ["nonfiction", "Non-fiction"]]) {
    const btn = el("button", { type: "button", "data-v": v }, label);
    btn.addEventListener("click", () => { D.kind[b.row] = v; paintSeg(); save(); });
    seg.append(btn);
  }
  function paintSeg() {
    for (const btn of seg.children) btn.setAttribute("aria-pressed", String(btn.dataset.v === kindOf(b)));
  }
  paintSeg();
  return el("div", { class: "card row" },
    el("div", { class: "grow" }, el("div", { class: "book" }, b.title),
      el("div", { class: "why" }, `${authorOf(b)}. Guess: ${b.kind_guess.reason}`)),
    seg);
}

function seriesRow(b) {
  const cur = seriesOf(b);
  const name = el("input", { type: "text", value: cur ? cur.name : "", "aria-label": `Series of ${b.title}` });
  const num = el("input", { type: "number", step: "0.5", min: "0", value: cur && cur.number != null ? cur.number : "",
    placeholder: "No.", "aria-label": `Number in series of ${b.title}` });
  const on = el("input", { type: "checkbox" });
  on.checked = !!cur;
  function store() {
    const n = name.value.trim();
    D.series[b.row] = on.checked && n ? { name: n, number: num.value === "" ? null : Number(num.value) } : null;
    name.disabled = num.disabled = !on.checked;
    save();
  }
  name.addEventListener("input", store); num.addEventListener("input", store); on.addEventListener("change", store);
  name.disabled = num.disabled = !on.checked;
  return el("div", { class: "card" },
    el("div", { class: "book" }, b.title), el("div", { class: "why" }, authorOf(b)),
    el("div", { class: "row", style: "margin-top:8px" },
      el("label", { class: "check" }, on, "In a series"), el("div", { class: "grow" }, name), num));
}

function fill(id, nodes, emptyText) {
  const box = $(id);
  box.replaceChildren(...nodes);
  if (!nodes.length) box.append(el("p", { class: "empty" }, emptyText));
}

function acceptAll() {
  for (const b of P.books) {
    if (!(b.row in D.kind)) D.kind[b.row] = kindOf(b);
    if (!(b.row in D.series)) D.series[b.row] = seriesOf(b);
  }
  for (const s of P.sections) {
    if (!(s.key in D.match)) D.match[s.key] = matchOf(s);
    if (!(s.key in D.skip)) D.skip[s.key] = skipOf(s);
  }
  save();
  const open = P.sections.filter((s) => !skipOf(s) && matchOf(s) == null).length;
  $("accept-note").textContent = open
    ? `Accepted. ${open} retelling${open === 1 ? "" : "s"} at the top still need a book or Skip.`
    : "All done and saved. Tell Claude you've finished.";
}

async function start() {
  [P, D] = await Promise.all([fetch("/proposal").then((r) => r.json()), fetch("/decisions").then((r) => r.json())]);
  for (const k of ["kind", "series", "match", "skip"]) D[k] = D[k] || {};
  for (const b of P.books) books.set(b.row, b);
  const sorted = [...P.books].sort((a, b) => a.title.localeCompare(b.title, "uk"));
  const st = P.stats;
  $("summary").textContent = `${st.books} books, ${st.reads} reads, ${st.notes} note${st.notes === 1 ? "" : "s"}, `
    + `and ${st.sections} retellings (${st.words.toLocaleString("en")} words). Changes save as you go.`;

  const doubtful = P.sections.filter((s) => !s.match.confident && !s.skip);
  const short = P.sections.filter((s) => s.skip);
  const sure = P.sections.filter((s) => s.match.confident && !s.skip);
  fill("check", doubtful.map((s) => sectionCard(s, sorted)), "Nothing to check.");
  fill("short", short.map((s) => sectionCard(s, sorted)), "None.");
  fill("kind", P.books.filter((b) => b.kind_guess.confidence < 1).map(kindRow), "Every book had a tag.");
  fill("series", P.books.filter((b) => b.series_guess || (D.series[b.row])).map(seriesRow), "No series guessed.");
  fill("looks-right", sure.map((s) => sectionCard(s, sorted)), "None.");
  $("looks-right-title").textContent = `Matches that look right (${sure.length})`;
  $("accept").addEventListener("click", acceptAll);
  $("saved").textContent = "";
  refreshStatus();
}

start().catch((e) => { $("todo").textContent = `Couldn't load the proposal: ${e.message}`; });
