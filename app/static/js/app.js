// BookTracker: small progressive enhancements. Every page works without this file.
document.addEventListener("htmx:responseError", (e) => {
  if (e.detail.xhr.status === 401) location.href = "/login?next=" + encodeURIComponent(location.pathname);
});

// Forms with data-confirm ask before submitting (deletes, abandon).
document.addEventListener("submit", (e) => {
  const msg = e.target.dataset && e.target.dataset.confirm;
  if (msg && !confirm(msg)) e.preventDefault();
});

// "Use this" on an Open Library result fills the add-book form.
document.addEventListener("click", (e) => {
  const btn = e.target.closest(".use-candidate");
  if (!btn) return;
  const form = document.getElementById("book-form");
  for (const name of ["title", "authors", "total_pages", "isbn", "publisher", "cover_url"]) {
    const field = form.elements[name];
    if (field && btn.dataset[name] !== undefined) field.value = btn.dataset[name];
  }
  const preview = document.getElementById("cover-preview");
  preview.replaceChildren();
  if (btn.dataset.cover_url) {
    const img = new Image();
    img.src = btn.dataset.cover_url; img.alt = ""; img.className = "cover cover-lg";
    preview.append(img);
  }
  document.getElementById("lookup-results").replaceChildren();
  form.elements.title.focus();
  form.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
});

// Add book: "Want to read" sends no start date or page, even if some were typed before switching.
document.addEventListener("change", (e) => {
  if (e.target.name !== "shelf") return;
  const off = e.target.value !== "reading";
  e.target.form.querySelectorAll(".start-fields input").forEach((i) => (i.disabled = off));
});

// Forms marked data-once disable their buttons after submitting, so a double tap saves once.
document.addEventListener("submit", (e) => {
  const form = e.target;
  if (e.defaultPrevented || !form.hasAttribute || !form.hasAttribute("data-once")) return;
  setTimeout(() => form.querySelectorAll("button[type=submit], button:not([type])").forEach((b) => (b.disabled = true)));
  document.querySelectorAll(`button[form="${form.id}"]`).forEach((b) => setTimeout(() => (b.disabled = true)));
});

// Record screen: the progress field follows the chosen book (pages, %, or h/m, and where it was left),
// and says how many pages were read. Called again after the tab bar swaps in a new page.
function syncRecord() {
  const pick = document.querySelector("#record-form input[name=read_id]:checked");
  if (!pick) return;
  document.querySelectorAll("[data-for-unit]").forEach((group) => {
    const on = group.dataset.forUnit === pick.dataset.unit;
    group.hidden = !on;
    group.querySelectorAll("input").forEach((i) => (i.disabled = !on));
  });
  const page = document.querySelector("[data-for-unit=pages] input");
  if (pick.dataset.unit === "pages" && pick.dataset.from) page.dataset.from = pick.dataset.from;
  else delete page.dataset.from;
  showPagesRead();
}
function showPagesRead() {
  const page = document.querySelector("[data-for-unit=pages] input");
  if (!page) return;
  const typed = page.value.trim();
  const n = page.dataset.from && /^\d+$/.test(typed) ? Math.floor(Number(typed) - Number(page.dataset.from)) : 0;
  const count = String(n).replace(/\B(?=(\d{3})+$)/g, "\u202f");
  page.closest("[data-for-unit]").querySelector(".pages-read").textContent =
    n > 0 ? `${count} ${n === 1 ? "page" : "pages"} read` : "";
}
document.addEventListener("input", (e) => { if (e.target.name === "progress_end") showPagesRead(); });
document.addEventListener("change", (e) => { if (e.target.name === "read_id") syncRecord(); });
// A tapped book closes the list again. Arrow keys (no pointer, detail 0) leave it open.
document.addEventListener("click", (e) => {
  const pick = e.detail && e.target.closest(".book-pick");
  const change = pick && pick.closest(".book-choice").querySelector(".book-change");
  if (change && change.open) setTimeout(() => (change.open = false));
});
syncRecord();

// Running timer: tick the clock locally; the server stays the source of truth.
// Called again after the tab bar swaps in a new page.
let clockTimer = null;
function startClocks() {
  clearInterval(clockTimer);
  const clocks = document.querySelectorAll(".timer-clock[data-running]");
  if (!clocks.length) return;
  const t0 = Date.now();
  const fmt = (s) => {
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h ? `${h}:${pad(m)}:${pad(sec)}` : `${m}:${pad(sec)}`;
  };
  clockTimer = setInterval(() => {
    clocks.forEach((c) => (c.textContent = fmt(Number(c.dataset.elapsed) + Math.floor((Date.now() - t0) / 1000))));
  }, 1000);
}
startClocks();

// A shelf too long for the screen starts at its newest books.
function showNewestBooks() {
  document.querySelectorAll(".home-shelf").forEach((s) => (s.scrollLeft = s.scrollWidth));
}
showNewestBooks();
// The wide shelf can't be scrolled while hidden, so do it again when it appears.
matchMedia("(min-width: 900px)").addEventListener("change", showNewestBooks);

// With many tabs (years) the chosen one may be out of view: move its strip, never the page.
function showCurrentTab() {
  document.querySelectorAll(".tabs").forEach((strip) => {
    const tab = strip.querySelector("[aria-current]");
    if (!tab) return;
    const s = strip.getBoundingClientRect(), t = tab.getBoundingClientRect();
    if (t.left < s.left || t.right > s.right) strip.scrollLeft += t.left + t.width / 2 - s.left - s.width / 2;
  });
}
showCurrentTab();

// Tab bar: light the tapped tab at once, start loading when the finger touches down,
// and swap in only the new page's body (styles, fonts and scripts stay loaded).
// Anything unexpected (logged out, an error, a page without the tab bar, new styles or scripts after a deploy)
// falls back to a normal load.
(() => {
  const pending = new Map(); // url -> Promise<{ok, html}>, kept briefly so a tap reuses its touch-down fetch
  const load = (url) => {
    if (!pending.has(url)) {
      const p = fetch(url, { credentials: "same-origin" }).then(async (r) => ({
        ok: r.ok && !r.redirected && (r.headers.get("content-type") || "").includes("text/html"),
        html: await r.text(),
      }));
      pending.set(url, p);
      setTimeout(() => pending.get(url) === p && pending.delete(url), 10000);
    }
    return pending.get(url);
  };
  const tabLink = (e) => {
    const a = e.target.closest && e.target.closest(".bottom-bar a");
    return a && new URL(a.href).origin === location.origin ? a : null;
  };
  // Their addresses carry a content hash, so they differ once a deploy has changed them.
  const assets = (doc) => [...doc.head.querySelectorAll('link[rel="stylesheet"][href^="/static/"], script[src^="/static/"]')]
    .map((el) => el.getAttribute("href") || el.getAttribute("src")).join(" ");
  const swap = (html) => {
    const doc = new DOMParser().parseFromString(html, "text/html");
    if (!doc.querySelector(".bottom-bar") || assets(doc) !== assets(document)) return false;
    document.title = doc.title;
    document.body.className = doc.body.className;
    document.body.replaceChildren(...doc.body.childNodes);
    if (window.htmx) window.htmx.process(document.body);
    startClocks();
    showNewestBooks();
    showCurrentTab();
    syncRecord();
    window.scrollTo(0, 0);
    return true;
  };
  let navId = 0;
  const go = async (url, push) => {
    const id = ++navId;
    try {
      const res = await load(url);
      pending.delete(url);
      if (id !== navId) return; // a later tap won
      if (!res.ok || !swap(res.html)) throw new Error("fallback");
      if (push) history.pushState({ tab: true }, "", url);
    } catch (err) {
      if (id === navId) location.href = url;
    }
  };

  document.addEventListener("pointerdown", (e) => {
    const a = e.isPrimary && tabLink(e);
    if (a) load(a.href);
  }, { passive: true });

  document.addEventListener("click", (e) => {
    const a = tabLink(e);
    if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    if (a.href === location.href) { pending.delete(a.href); window.scrollTo({ top: 0, behavior: "smooth" }); return; }
    document.querySelectorAll(".bottom-bar a[aria-current]").forEach((x) => x.removeAttribute("aria-current"));
    a.setAttribute("aria-current", "page");
    go(a.href, true);
  });

  window.addEventListener("popstate", () => go(location.href, false));
})();

// Copy buttons (admin page: one-time links).
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-copy]");
  if (!btn) return;
  const done = () => { const t = btn.textContent; btn.textContent = "Copied"; setTimeout(() => { btn.textContent = t; }, 1600); };
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(btn.dataset.copy).then(done, () => {});
  } else {
    const field = btn.parentElement.querySelector(".link-out");
    if (field) { field.select(); document.execCommand("copy"); done(); }
  }
});
