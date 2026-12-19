(function () {
  "use strict";

  const progressCard = document.getElementById("favoritesSyncProgress");
  const syncForm = document.getElementById("syncFavoritesForm");
  const syncBtn = document.getElementById("syncFavoritesBtn");
  if (!progressCard || !syncForm || !syncBtn) {
    return;
  }

  const startUrl = progressCard.getAttribute("data-start-url");
  const statusUrlTemplate = progressCard.getAttribute("data-status-url-template");
  const initialJobId = (progressCard.getAttribute("data-active-job-id") || "").trim();

  const spinnerEl = progressCard.querySelector("[data-sync-spinner]");
  const headingEl = progressCard.querySelector("[data-sync-heading]");
  const barEl = progressCard.querySelector("[data-sync-bar]");
  const stageEl = progressCard.querySelector("[data-sync-stage]");
  const elapsedLabelEl = progressCard.querySelector("[data-sync-elapsed-label]");
  const elapsedEl = progressCard.querySelector("[data-sync-elapsed]");
  const errorEl = progressCard.querySelector("[data-sync-error]");
  const reportIframe = document.querySelector("iframe.report-iframe");

  let elapsedTimerId = null;
  let localStartedAt = null;

  function formatDuration(seconds) {
    const safe = typeof seconds === "number" && seconds >= 0 ? seconds : 0;
    if (safe < 60) {
      return safe.toFixed(1) + "s";
    }
    const totalSeconds = Math.floor(safe);
    const minutes = Math.floor(totalSeconds / 60);
    const secs = totalSeconds % 60;
    return minutes + "m " + String(secs).padStart(2, "0") + "s";
  }

  function startLocalTimer(initialSeconds) {
    stopLocalTimer();
    const offsetMs = (typeof initialSeconds === "number" ? initialSeconds : 0) * 1000;
    localStartedAt = Date.now() - offsetMs;
    elapsedTimerId = window.setInterval(function () {
      if (localStartedAt !== null && elapsedEl) {
        elapsedEl.textContent = formatDuration((Date.now() - localStartedAt) / 1000);
      }
    }, 200);
  }

  function stopLocalTimer() {
    if (elapsedTimerId !== null) {
      window.clearInterval(elapsedTimerId);
      elapsedTimerId = null;
    }
    localStartedAt = null;
  }

  function setSyncButtonBusy(busy) {
    if (busy) {
      if (!syncBtn.dataset.originalHtml) {
        syncBtn.dataset.originalHtml =
          '<i class="bi bi-arrow-clockwise me-1" aria-hidden="true"></i>Refresh from Apple Music';
      }
      syncBtn.disabled = true;
      syncBtn.innerHTML =
        '<span class="spinner-border spinner-border-sm me-1" role="status" aria-hidden="true"></span>Syncing&hellip;';
    } else {
      syncBtn.disabled = false;
      syncBtn.innerHTML =
        syncBtn.dataset.originalHtml ||
        '<i class="bi bi-arrow-clockwise me-1" aria-hidden="true"></i>Refresh from Apple Music';
    }
  }

  function showError(message) {
    if (message) {
      errorEl.textContent = message;
      errorEl.classList.remove("d-none");
    } else {
      errorEl.textContent = "";
      errorEl.classList.add("d-none");
    }
  }

  function renderState(data) {
    progressCard.classList.remove("d-none");
    if (stageEl && data.stage) {
      stageEl.textContent = data.stage;
    }
    if (elapsedEl && typeof data.elapsed_seconds === "number") {
      elapsedEl.textContent = formatDuration(data.elapsed_seconds);
    }

    if (data.status === "completed") {
      stopLocalTimer();
      spinnerEl.classList.add("d-none");
      headingEl.textContent = "Apple Music Favorites Sync Complete";
      if (elapsedLabelEl) {
        elapsedLabelEl.textContent = "Time taken";
      }
      barEl.classList.remove("progress-bar-animated", "progress-bar-striped", "bg-danger");
      barEl.classList.add("bg-success");
      showError("");
      setSyncButtonBusy(false);
      if (reportIframe) {
        reportIframe.src = reportIframe.src;
      }
    } else if (data.status === "failed") {
      stopLocalTimer();
      spinnerEl.classList.add("d-none");
      headingEl.textContent = "Apple Music Favorites Sync Failed";
      if (elapsedLabelEl) {
        elapsedLabelEl.textContent = "Elapsed";
      }
      barEl.classList.remove("progress-bar-animated", "progress-bar-striped", "bg-success");
      barEl.classList.add("bg-danger");
      showError(data.error_message || "Unable to sync favorites from Apple Music.");
      setSyncButtonBusy(false);
    } else {
      spinnerEl.classList.remove("d-none");
      headingEl.textContent = "Syncing Favorite Statuses from Apple Music…";
      if (elapsedLabelEl) {
        elapsedLabelEl.textContent = "Elapsed";
      }
      barEl.classList.remove("bg-success", "bg-danger");
      barEl.classList.add("progress-bar-striped", "progress-bar-animated");
      showError("");
      setSyncButtonBusy(true);
    }
  }

  function pollSyncJob(jobId) {
    const statusUrl = statusUrlTemplate.replace("__JOB_ID__", encodeURIComponent(jobId));

    async function tick() {
      try {
        const resp = await fetch(statusUrl, { headers: { Accept: "application/json" } });
        const data = await resp.json();
        if (!resp.ok) {
          renderState({
            status: "failed",
            stage: "Sync failed.",
            error_message: data.error || "Unable to check sync status.",
          });
          return;
        }
        renderState(data);
        if (data.status === "running") {
          window.setTimeout(tick, 400);
        }
      } catch (_err) {
        renderState({
          status: "failed",
          stage: "Sync interrupted.",
          error_message: "Lost connection while checking Apple Music favorites sync progress.",
        });
      }
    }

    tick();
  }

  syncForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (syncBtn.disabled) {
      return;
    }

    renderState({
      status: "running",
      stage: "Reading favorite statuses from Apple Music…",
      elapsed_seconds: 0,
    });
    startLocalTimer(0);

    try {
      const resp = await fetch(startUrl, {
        method: "POST",
        headers: { Accept: "application/json" },
      });
      const data = await resp.json();
      if (!resp.ok) {
        renderState({
          status: "failed",
          stage: "Sync failed.",
          error_message: data.error || "Unable to start Apple Music favorites sync.",
        });
        return;
      }

      renderState(data);
      if (data.status === "running") {
        pollSyncJob(data.job_id);
      }
    } catch (_err) {
      renderState({
        status: "failed",
        stage: "Sync failed.",
        error_message: "Unable to reach the server to start Apple Music favorites sync.",
      });
    }
  });

  if (initialJobId) {
    setSyncButtonBusy(true);
    startLocalTimer(0);
    pollSyncJob(initialJobId);
  }
})();
