(function () {
  "use strict";

  const STORAGE_KEY = "theme";
  const root = document.documentElement;
  const toggleBtn = document.getElementById("theme-toggle");
  const toggleIcon = document.getElementById("theme-toggle-icon");
  const toggleLabel = document.getElementById("theme-toggle-label");

  function getPreferredTheme() {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored === "light" || stored === "dark") {
      return stored;
    }
    return window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }

  function applyTheme(theme) {
    root.setAttribute("data-bs-theme", theme);
    document.querySelectorAll("iframe.report-iframe").forEach(function (frame) {
      try {
        if (frame.contentDocument && frame.contentDocument.documentElement) {
          frame.contentDocument.documentElement.setAttribute("data-bs-theme", theme);
        }
      } catch (_err) {
        // Ignore cross-origin iframes
      }
    });
    if (toggleIcon && toggleLabel) {
      if (theme === "dark") {
        toggleIcon.className = "bi bi-sun-fill";
        toggleLabel.textContent = "Light";
      } else {
        toggleIcon.className = "bi bi-moon-stars-fill";
        toggleLabel.textContent = "Dark";
      }
    }
  }

  applyTheme(getPreferredTheme());

  if (toggleBtn) {
    toggleBtn.addEventListener("click", function () {
      const current = root.getAttribute("data-bs-theme") || "light";
      const next = current === "dark" ? "light" : "dark";
      localStorage.setItem(STORAGE_KEY, next);
      applyTheme(next);
    });
  }

  window
    .matchMedia("(prefers-color-scheme: dark)")
    .addEventListener("change", function (event) {
      if (!localStorage.getItem(STORAGE_KEY)) {
        applyTheme(event.matches ? "dark" : "light");
      }
    });
})();
