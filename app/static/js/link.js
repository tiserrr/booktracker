// One-time link pages (/join, /reset). The secret arrives in the URL fragment, which the browser never sends
// to the server. Keep it in this tab's sessionStorage (so a reload still works), drop it from the address bar,
// check it with the server, then show the form or the "doesn't work" message.
(() => {
  const root = document.querySelector("[data-link-page]");
  if (!root) return;
  const kind = root.dataset.linkPage;
  const key = "bt-link-" + kind;

  if (location.hash.length > 1) {
    sessionStorage.setItem(key, location.hash.slice(1));
    history.replaceState(null, "", location.pathname);
  }
  const secret = sessionStorage.getItem(key) || "";
  root.querySelectorAll('input[name="secret"]').forEach((i) => { i.value = secret; });
  const tz = root.querySelector('input[name="timezone"]');
  if (tz) {
    try { tz.value = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { /* server falls back */ }
  }

  const show = (state) => { root.dataset.state = state; };
  if (root.dataset.state !== "checking") return;
  if (!secret) { show("bad"); return; }

  fetch(`/${kind}/check`, { method: "POST", body: new URLSearchParams({ secret }), credentials: "same-origin" })
    .then((r) => (r.ok ? r.json() : null))
    .then((d) => {
      if (!d || !d.ok) { show("bad"); return; }
      if (d.kind) root.dataset.kind = d.kind;
      const who = root.querySelector("[data-username]");
      if (who && d.username) who.textContent = d.username;
      show("form");
      const first = root.querySelector("form input:not([type=hidden]):not([tabindex='-1'])");
      if (first) first.focus();
    })
    .catch(() => show("bad"));
})();
