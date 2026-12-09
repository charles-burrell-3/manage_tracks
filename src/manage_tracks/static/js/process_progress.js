(function () {
  "use strict";

  const container = document.getElementById("processProgressContainer");
  if (!container) {
    return;
  }

  const startUrl = container.getAttribute("data-start-url");
  const statusUrlTemplate = container.getAttribute("data-status-url-template");
  const reportUrlTemplate = container.getAttribute("data-report-url-template") || "";

  const spinnerEl = container.querySelector("[data-progress-spinner]");
  const headingEl = container.querySelector("[data-progress-heading]");
  const percentEl = container.querySelector("[data-progress-percent]");
  const wrapperEl = container.querySelector("[data-progress-wrapper]");
  const barEl = container.querySelector("[data-progress-bar]");
  const fileEl = container.querySelector("[data-progress-file]");
  const countsEl = container.querySelector("[data-progress-counts]");
  const createdEl = container.querySelector("[data-progress-created]");
  const updatedEl = container.querySelector("[data-progress-updated]");
  const skippedEl = container.querySelector("[data-progress-skipped]");
  const elapsedLabelEl = container.querySelector("[data-progress-elapsed-label]");
  const elapsedEl = container.querySelector("[data-progress-elapsed]");
  const errorEl = container.querySelector("[data-progress-error]");

  const modalEl = document.getElementById("liveProcessCompleteModal");

  function formatDuration(seconds) {
    const safe = typeof seconds === "number" && seconds >= 0 ? seconds : 0;
    if (safe < 60) {
      return safe.toFixed(1) + "s";
    }
    const totalSeconds = Math.floor(safe);
    const hours = Math.floor(totalSeconds / 3600);
    const minutes = Math.floor((totalSeconds % 3600) / 60);
    const secs = totalSeconds % 60;
    if (hours > 0) {
      return hours + "h " + String(minutes).padStart(2, "0") + "m " + String(secs).padStart(2, "0") + "s";
    }
    return minutes + "m " + String(secs).padStart(2, "0") + "s";
  }

  function setButtonBusy(btn, busy) {
    if (!btn) {
      return;
    }
    if (busy) {
      if (!btn.dataset.originalHtml) {
        btn.dataset.originalHtml = btn.innerHTML;
      }
      btn.disabled = true;
      btn.innerHTML =
        '<span class="spinner-border spinner-border-sm me-1" role="status" aria-hidden="true"></span>Processing&hellip;';
    } else {
      btn.disabled = false;
      if (btn.dataset.originalHtml) {
        btn.innerHTML = btn.dataset.originalHtml;
      }
    }
  }

  function setButtonsForPathBusy(jsonPath, fallbackBtn, busy) {
    let matched = false;
    if (jsonPath) {
      document.querySelectorAll(".js-process-form").forEach(function (form) {
        const path = form.getAttribute("data-json-path");
        if (path && path === jsonPath) {
          const btn = form.querySelector('button[type="submit"]');
          setButtonBusy(btn, busy);
          matched = true;
        }
      });
    }
    if (!matched && fallbackBtn) {
      setButtonBusy(fallbackBtn, busy);
    }
  }

  function showProgressError(message) {
    if (message) {
      errorEl.textContent = message;
      errorEl.classList.remove("d-none");
    } else {
      errorEl.textContent = "";
      errorEl.classList.add("d-none");
    }
  }

  function updateProgressUI(data) {
    const pct = typeof data.percent === "number" ? data.percent : 0;
    percentEl.textContent = pct + "%";
    wrapperEl.setAttribute("aria-valuenow", String(pct));
    barEl.style.width = pct + "%";
    countsEl.textContent =
      (data.processed_files || 0) + " / " + (data.total_files || 0) + " files";
    createdEl.textContent = String(data.created_count || 0);
    updatedEl.textContent = String(data.updated_count || 0);
    skippedEl.textContent = String(data.skipped_count || 0);
    if (elapsedEl) {
      elapsedEl.textContent = formatDuration(data.elapsed_seconds);
    }

    if (data.status === "completed") {
      spinnerEl.classList.add("d-none");
      headingEl.textContent = "Processing Complete";
      if (elapsedLabelEl) {
        elapsedLabelEl.textContent = "Time taken";
      }
      barEl.classList.remove("progress-bar-animated", "progress-bar-striped", "bg-danger");
      barEl.classList.add("bg-success");
      percentEl.classList.remove("text-bg-primary", "text-bg-danger");
      percentEl.classList.add("text-bg-success");
      fileEl.textContent = data.json_path || "Done";
    } else if (data.status === "failed") {
      spinnerEl.classList.add("d-none");
      headingEl.textContent = "Processing Failed";
      if (elapsedLabelEl) {
        elapsedLabelEl.textContent = "Elapsed";
      }
      barEl.classList.remove("progress-bar-animated", "progress-bar-striped", "bg-success");
      barEl.classList.add("bg-danger");
      percentEl.classList.remove("text-bg-primary", "text-bg-success");
      percentEl.classList.add("text-bg-danger");
      showProgressError(data.error_message || "An error occurred while processing tracks.");
    } else {
      spinnerEl.classList.remove("d-none");
      headingEl.textContent = "Processing Tracks…";
      if (elapsedLabelEl) {
        elapsedLabelEl.textContent = "Elapsed";
      }
      barEl.classList.remove("bg-success", "bg-danger");
      barEl.classList.add("progress-bar-striped", "progress-bar-animated");
      percentEl.classList.remove("text-bg-success", "text-bg-danger");
      percentEl.classList.add("text-bg-primary");
      fileEl.textContent = data.current_file
        ? "Reading: " + data.current_file
        : "Loading audio files…";
    }
  }

  function showCompletionModal(data) {
    if (!modalEl) {
      return;
    }
    const processed = data.processed_count || 0;
    modalEl.querySelector("[data-live-modal-processed]").textContent = String(processed);
    modalEl.querySelector("[data-live-modal-label]").textContent =
      processed === 1 ? "track processed" : "tracks processed";
    modalEl.querySelector("[data-live-modal-created]").textContent = String(
      data.created_count || 0
    );
    modalEl.querySelector("[data-live-modal-updated]").textContent = String(
      data.updated_count || 0
    );
    modalEl.querySelector("[data-live-modal-skipped]").textContent = String(
      data.skipped_count || 0
    );
    const modalElapsedEl = modalEl.querySelector("[data-live-modal-elapsed]");
    if (modalElapsedEl) {
      modalElapsedEl.textContent = formatDuration(data.elapsed_seconds);
    }
    const reportLink = modalEl.querySelector("[data-live-modal-report]");
    if (reportLink) {
      if (reportUrlTemplate && data.run_id) {
        reportLink.href = reportUrlTemplate.replace("0", String(data.run_id));
        reportLink.classList.remove("d-none");
      } else {
        reportLink.classList.add("d-none");
      }
    }
    modalEl.querySelector("[data-live-modal-json]").textContent = data.json_path || "";

    const errorsBox = modalEl.querySelector("[data-live-modal-errors-box]");
    const errorsTitle = modalEl.querySelector("[data-live-modal-errors-title]");
    const errorsList = modalEl.querySelector("[data-live-modal-errors-list]");
    const errs = data.errors || [];
    if (errs.length > 0) {
      errorsTitle.textContent = "Skipped files (" + errs.length + "):";
      errorsList.innerHTML = "";
      errs.slice(0, 5).forEach(function (err) {
        const li = document.createElement("li");
        li.className = "text-break";
        li.textContent = err;
        errorsList.appendChild(li);
      });
      errorsBox.classList.remove("d-none");
    } else {
      errorsBox.classList.add("d-none");
    }

    if (window.bootstrap) {
      window.bootstrap.Modal.getOrCreateInstance(modalEl).show();
    }
  }

  function pollJob(jobId, jsonPath, triggerBtn) {
    const statusUrl = statusUrlTemplate.replace("__JOB_ID__", encodeURIComponent(jobId));

    async function tick() {
      try {
        const resp = await fetch(statusUrl, { headers: { Accept: "application/json" } });
        const data = await resp.json();
        if (!resp.ok) {
          showProgressError(data.error || "Unable to fetch processing status.");
          setButtonsForPathBusy(jsonPath, triggerBtn, false);
          return;
        }

        updateProgressUI(data);

        if (data.status === "running") {
          window.setTimeout(tick, 300);
        } else {
          setButtonsForPathBusy(data.json_path || jsonPath, triggerBtn, false);
          if (data.status === "completed") {
            showCompletionModal(data);
          }
        }
      } catch (_err) {
        showProgressError("Lost connection while checking processing progress.");
        setButtonsForPathBusy(jsonPath, triggerBtn, false);
      }
    }

    tick();
  }

  document.querySelectorAll(".js-process-form").forEach(function (form) {
    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      const submitBtn = form.querySelector('button[type="submit"]');
      const scanIdInput = form.querySelector('input[name="scan_id"]');
      const jsonPathInput = form.querySelector('input[name="json_path"]');
      const dataPath = form.getAttribute("data-json-path") || "";

      const payload = {};
      if (scanIdInput && scanIdInput.value.trim()) {
        payload.scan_id = scanIdInput.value.trim();
      }
      if (jsonPathInput && jsonPathInput.value.trim()) {
        payload.json_path = jsonPathInput.value.trim();
      }

      const targetPath = dataPath || payload.json_path || "";
      showProgressError("");
      container.classList.remove("d-none");
      updateProgressUI({
        status: "running",
        percent: 0,
        processed_files: 0,
        total_files: 0,
        created_count: 0,
        updated_count: 0,
        skipped_count: 0,
        current_file: "",
      });
      setButtonsForPathBusy(targetPath, submitBtn, true);

      try {
        const resp = await fetch(startUrl, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Accept: "application/json",
          },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok) {
          updateProgressUI({ status: "failed", error_message: data.error });
          setButtonsForPathBusy(targetPath, submitBtn, false);
          return;
        }

        const resolvedPath = data.json_path || targetPath;
        setButtonsForPathBusy(resolvedPath, submitBtn, true);
        updateProgressUI(data);

        if (data.status === "running") {
          pollJob(data.job_id, resolvedPath, submitBtn);
        } else {
          setButtonsForPathBusy(resolvedPath, submitBtn, false);
          if (data.status === "completed") {
            showCompletionModal(data);
          }
        }
      } catch (_err) {
        updateProgressUI({
          status: "failed",
          error_message: "Unable to start track processing on the server.",
        });
        setButtonsForPathBusy(targetPath, submitBtn, false);
      }
    });
  });
})();
