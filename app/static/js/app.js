// BookTracker: small progressive enhancements. Every page works without this file.
document.addEventListener("htmx:responseError", (e) => {
  const status = e.detail.xhr.status;
  if (status === 401) window.location.href = "/login?next=" + encodeURIComponent(location.pathname);
});
