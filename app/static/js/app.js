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
