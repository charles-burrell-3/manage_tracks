(function () {
  "use strict";

  const modalEl = document.getElementById("directoryPickerModal");
  if (!modalEl) {
    return;
  }

  const browseUrl = modalEl.getAttribute("data-browse-url");
  const mkdirUrl = modalEl.getAttribute("data-mkdir-url");
  const titleEl = modalEl.querySelector("[data-picker-title]");
  const shortcutsEl = modalEl.querySelector("[data-picker-shortcuts]");
  const upBtn = modalEl.querySelector("[data-picker-up]");
  const currentInput = modalEl.querySelector("[data-picker-current]");
  const hiddenToggle = modalEl.querySelector("[data-picker-hidden]");
  const newFolderToggleBtn = modalEl.querySelector("[data-picker-new-folder-toggle]");
  const newFolderForm = modalEl.querySelector("[data-picker-new-folder-form]");
  const newFolderInput = modalEl.querySelector("[data-picker-new-folder-input]");
  const newFolderCreateBtn = modalEl.querySelector("[data-picker-new-folder-create]");
  const newFolderCancelBtn = modalEl.querySelector("[data-picker-new-folder-cancel]");
  const errorEl = modalEl.querySelector("[data-picker-error]");
  const listEl = modalEl.querySelector("[data-picker-list]");
  const selectBtn = modalEl.querySelector("[data-picker-select]");

  let activeTargetInput = null;
  let currentPath = "";
  let parentPath = null;
  let allowCreate = false;

  function showError(message) {
    if (message) {
      errorEl.textContent = message;
      errorEl.classList.remove("d-none");
    } else {
      errorEl.textContent = "";
      errorEl.classList.add("d-none");
    }
  }

  function hideNewFolderForm() {
    if (newFolderForm) {
      newFolderForm.classList.add("d-none");
    }
    if (newFolderInput) {
      newFolderInput.value = "";
    }
  }

  function renderShortcuts(shortcuts) {
    shortcutsEl.innerHTML = "";
    shortcuts.forEach(function (item) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-outline-secondary btn-sm";
      btn.textContent = item.label;
      btn.addEventListener("click", function () {
        loadDirectory(item.path);
      });
      shortcutsEl.appendChild(btn);
    });
  }

  function renderDirectories(directories) {
    listEl.innerHTML = "";
    if (!directories.length) {
      const empty = document.createElement("div");
      empty.className = "list-group-item text-body-secondary small text-center py-4";
      empty.textContent = "No subdirectories in this folder.";
      listEl.appendChild(empty);
      return;
    }

    directories.forEach(function (dir) {
      const item = document.createElement("button");
      item.type = "button";
      item.className =
        "list-group-item list-group-item-action d-flex align-items-center gap-2";

      const icon = document.createElement("i");
      icon.className = "bi bi-folder-fill text-warning";
      icon.setAttribute("aria-hidden", "true");

      const label = document.createElement("span");
      label.className = "text-truncate";
      label.textContent = dir.name;

      item.appendChild(icon);
      item.appendChild(label);
      item.addEventListener("click", function () {
        loadDirectory(dir.path);
      });
      listEl.appendChild(item);
    });
  }

  async function loadDirectory(path) {
    showError("");
    listEl.innerHTML =
      '<div class="list-group-item text-body-secondary small text-center py-4">Loading&hellip;</div>';

    const params = new URLSearchParams();
    if (path) {
      params.set("path", path);
    }
    if (hiddenToggle && hiddenToggle.checked) {
      params.set("show_hidden", "1");
    }

    try {
      const response = await fetch(browseUrl + "?" + params.toString(), {
        headers: { Accept: "application/json" },
      });
      const data = await response.json();
      if (!response.ok) {
        if (path) {
          loadDirectory("");
          return;
        }
        showError(data.error || "Unable to browse directory.");
        listEl.innerHTML = "";
        return;
      }

      currentPath = data.current_path;
      parentPath = data.parent_path;
      currentInput.value = currentPath;
      upBtn.disabled = !parentPath;
      showError(data.error || "");
      renderShortcuts(data.shortcuts || []);
      renderDirectories(data.directories || []);
    } catch (_err) {
      showError("Unable to load directories from the server.");
      listEl.innerHTML = "";
    }
  }

  async function createNewFolder() {
    if (!mkdirUrl || !currentPath || !newFolderInput) {
      return;
    }
    const folderName = newFolderInput.value.trim();
    if (!folderName) {
      showError("Please enter a folder name.");
      newFolderInput.focus();
      return;
    }

    showError("");
    newFolderCreateBtn.disabled = true;
    try {
      const response = await fetch(mkdirUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify({
          parent_path: currentPath,
          folder_name: folderName,
        }),
      });
      const data = await response.json();
      if (!response.ok) {
        showError(data.error || "Unable to create folder.");
        return;
      }

      hideNewFolderForm();
      loadDirectory(data.created_path);
    } catch (_err) {
      showError("Unable to create folder on the server.");
    } finally {
      newFolderCreateBtn.disabled = false;
    }
  }

  modalEl.addEventListener("show.bs.modal", function (event) {
    const trigger = event.relatedTarget;
    if (!trigger) {
      return;
    }
    const selector = trigger.getAttribute("data-dir-picker-target");
    const modalTitle = trigger.getAttribute("data-dir-picker-title") || "Choose Directory";
    allowCreate = trigger.getAttribute("data-dir-picker-allow-create") === "true";

    activeTargetInput = selector ? document.querySelector(selector) : null;
    titleEl.textContent = modalTitle;

    hideNewFolderForm();
    if (newFolderToggleBtn) {
      newFolderToggleBtn.classList.toggle("d-none", !(allowCreate && mkdirUrl));
    }

    const initialPath = activeTargetInput ? activeTargetInput.value.trim() : "";
    loadDirectory(initialPath);
  });

  upBtn.addEventListener("click", function () {
    if (parentPath) {
      hideNewFolderForm();
      loadDirectory(parentPath);
    }
  });

  if (hiddenToggle) {
    hiddenToggle.addEventListener("change", function () {
      loadDirectory(currentPath);
    });
  }

  if (newFolderToggleBtn && newFolderForm && newFolderInput) {
    newFolderToggleBtn.addEventListener("click", function () {
      showError("");
      newFolderForm.classList.toggle("d-none");
      if (!newFolderForm.classList.contains("d-none")) {
        newFolderInput.focus();
      }
    });
  }

  if (newFolderCancelBtn) {
    newFolderCancelBtn.addEventListener("click", function () {
      showError("");
      hideNewFolderForm();
    });
  }

  if (newFolderCreateBtn) {
    newFolderCreateBtn.addEventListener("click", createNewFolder);
  }

  if (newFolderInput) {
    newFolderInput.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        createNewFolder();
      } else if (event.key === "Escape") {
        hideNewFolderForm();
      }
    });
  }

  selectBtn.addEventListener("click", function () {
    if (activeTargetInput && currentPath) {
      activeTargetInput.value = currentPath;
      activeTargetInput.classList.remove("is-invalid");
    }
    if (window.bootstrap) {
      window.bootstrap.Modal.getOrCreateInstance(modalEl).hide();
    }
  });
})();
