const runForm = document.getElementById("run-form");
const runBtn = document.getElementById("run-btn");
const runStatus = document.getElementById("run-status");
const textInput = document.getElementById("text-input");
const textFile = document.getElementById("text-file");
const imageFile = document.getElementById("image-file");
const runSelect = document.getElementById("run-select");
const fileList = document.getElementById("file-list");
const jsonViewer = document.getElementById("json-viewer");
const jsonTitle = document.getElementById("json-title");
const refreshRuns = document.getElementById("refresh-runs");
const showDebug = document.getElementById("show-debug");
const modal = document.getElementById("done-modal");
const closeModal = document.getElementById("close-modal");
const errorModal = document.getElementById("error-modal");
const closeErrorModal = document.getElementById("close-error-modal");
const errorMessage = document.getElementById("error-message");
const copyJson = document.getElementById("copy-json");
const downloadFile = document.getElementById("download-file");
const themeToggle = document.getElementById("theme-toggle");
const openProtege = document.getElementById("open-protege");
const openProtegeCore = document.getElementById("open-protege-core");
const replaceCore = document.getElementById("replace-core");
const openGraphdb = document.getElementById("open-graphdb");
const progressBar = document.getElementById("progress-bar");
const llmProvider = document.getElementById("llm-provider");
const llmTextModel = document.getElementById("llm-text-model");
const llmVisionModel = document.getElementById("llm-vision-model");
const visionModelField = document.getElementById("vision-model-field");

const state = {
  runs: [],
  files: [],
  activeFile: null,
  statusTimer: null,
};

const PROTEGE_FILE = "ilog_extended.ttl";
const GRAPHDB_FILES = new Set([
  "explicit_kg.ttl",
  "kg_enriched_local_clean.ttl",
]);
const DOWNLOAD_FILES = new Set([PROTEGE_FILE, ...GRAPHDB_FILES]);
const CORE_FILES = new Set([
  "input.json",
  "input.txt",
  "status.json",
  "runtime.json",
  "triples_extracted.json",
  "classified_triples.json",
  "triples_canonical.json",
  "triples_aligned.json",
  "triples_aligned_extended.json",
  "ilog_extended.ttl",
  "final_triples_valid_extended.json",
  "attributes_materialized.json",
  "explicit_kg.ttl",
  "kg_enriched_local_clean.ttl",
]);

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("theme", theme);
  themeToggle.textContent = theme === "dark" ? "Light mode" : "Dark mode";
}

function setModality(modality) {
  const isText = modality === "text";
  textInput.disabled = !isText;
  textFile.disabled = !isText;
  imageFile.disabled = isText;
  if (llmVisionModel) {
    llmVisionModel.disabled = isText;
  }
  if (visionModelField) {
    visionModelField.classList.toggle("is-disabled", isText);
  }
  if (isText) {
    imageFile.value = "";
  } else {
    textInput.value = "";
    textFile.value = "";
  }
}

document.querySelectorAll("input[name='modality']").forEach((radio) => {
  radio.addEventListener("change", (event) => {
    setModality(event.target.value);
  });
});

if (llmProvider) {
  llmProvider.addEventListener("change", applyProviderFilter);
}

themeToggle.addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  applyTheme(next);
});

async function fetchRuns() {
  const resp = await fetch("/api/runs");
  const data = await resp.json();
  state.runs = data.runs || [];
  renderRuns();
}

function setProgress(percent) {
  const clamped = Math.max(0, Math.min(100, percent || 0));
  progressBar.style.width = `${clamped}%`;
}

function stopStatusPolling() {
  if (state.statusTimer) {
    clearInterval(state.statusTimer);
    state.statusTimer = null;
  }
}

function startStatusPolling(runId) {
  stopStatusPolling();
  state.statusTimer = setInterval(async () => {
    try {
      const resp = await fetch(`/api/runs/${runId}/status`);
      const data = await resp.json();
      if (data.state === "pending") {
        runStatus.textContent = "Pipeline queued...";
        setProgress(0);
        return;
      }
      if (data.state === "error") {
        const message = data.error || "Pipeline failed.";
        runStatus.textContent = message;
        setProgress(0);
        stopStatusPolling();
        showErrorModal(message);
        return;
      }
      if (data.state === "completed" && data.stage === "finalize") {
        runStatus.textContent = "Pipeline completed.";
        setProgress(100);
        stopStatusPolling();
        showModal();
        await fetchRuns();
        runSelect.value = runId;
        fetchFiles(runId);
        return;
      }
      const stage = data.stage ? data.stage.replace("_", " ") : "running";
      runStatus.textContent = `Running: ${stage}`;
      setProgress(data.progress || 0);
    } catch {
      runStatus.textContent = "Status unavailable.";
    }
  }, 1000);
}

function renderRuns() {
  runSelect.innerHTML = "";
  if (!state.runs.length) {
    const opt = document.createElement("option");
    opt.textContent = "No runs yet";
    opt.disabled = true;
    runSelect.appendChild(opt);
    fileList.innerHTML = "";
    jsonViewer.textContent = "No runs available.";
    return;
  }
  state.runs.forEach((runId) => {
    const opt = document.createElement("option");
    opt.value = runId;
    opt.textContent = runId;
    runSelect.appendChild(opt);
  });
  runSelect.value = state.runs[0];
  fetchFiles(runSelect.value);
}

function filterModelOptions(selectEl, provider) {
  if (!selectEl) return;
  const options = Array.from(selectEl.options);
  let hasSelection = false;
  options.forEach((option) => {
    const allowed = option.dataset.provider === provider;
    option.hidden = !allowed;
    option.disabled = !allowed;
    if (allowed && option.selected) {
      hasSelection = true;
    }
  });
  if (!hasSelection) {
    const firstVisible = options.find((option) => !option.hidden);
    if (firstVisible) {
      firstVisible.selected = true;
    }
  }
}

function applyProviderFilter() {
  const provider = llmProvider ? llmProvider.value : "Gemini";
  filterModelOptions(llmTextModel, provider);
  filterModelOptions(llmVisionModel, provider);
}

async function fetchFiles(runId) {
  if (!runId) return;
  const resp = await fetch(`/api/runs/${runId}/files`);
  const data = await resp.json();
  state.files = data.files || [];
  state.activeFile = null;
  renderFiles();
  updateProtegeButton();
}

function getVisibleFiles() {
  if (showDebug && showDebug.checked) {
    return state.files;
  }
  return state.files.filter((file) => CORE_FILES.has(file));
}

function renderFiles() {
  fileList.innerHTML = "";
  const visibleRunFiles = getVisibleFiles();
  if (!visibleRunFiles.length) {
    jsonViewer.textContent = showDebug && showDebug.checked
      ? "No output files in this run folder."
      : "No core files found. Enable debug files to see everything.";
    state.activeFile = null;
    jsonTitle.textContent = "JSON Viewer";
    updateProtegeButton();
    return;
  }
  if (state.activeFile) {
    if (!visibleRunFiles.includes(state.activeFile.filename)) {
      state.activeFile = null;
      jsonTitle.textContent = "JSON Viewer";
      jsonViewer.textContent = "Select a file to view its JSON.";
    }
  }
  visibleRunFiles.forEach((file) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "file-item";
    btn.textContent = file;
    btn.addEventListener("click", () => {
      if (file.endsWith(".ttl")) {
        selectTtl(file);
      } else if (file.endsWith(".txt")) {
        loadText(file);
      } else {
        loadJson(file);
      }
    });
    if (
      state.activeFile &&
      state.activeFile.filename === file
    ) {
      btn.classList.add("active");
    }
    fileList.appendChild(btn);
  });
  updateProtegeButton();
}

function selectTtl(filename) {
  state.activeFile = { filename };
  jsonTitle.textContent = filename;
  if (filename === PROTEGE_FILE) {
    jsonViewer.textContent = "TTL file selected. Use the actions to download or open in Protege.";
  } else if (GRAPHDB_FILES.has(filename)) {
    jsonViewer.textContent = "TTL file selected. Use the action to download or import into GraphDB.";
  } else {
    jsonViewer.textContent = "TTL file selected.";
  }
  jsonViewer.scrollTop = 0;
  renderFiles();
  updateProtegeButton();
}

async function loadJson(filename) {
  const runId = runSelect.value;
  if (!runId) return;
  const encoded = encodeURIComponent(filename);
  const resp = await fetch(`/api/runs/${runId}/raw/${encoded}`);
  const data = await resp.json();
  if (data.error) {
    jsonViewer.textContent = data.error;
    return;
  }
  state.activeFile = { filename };
  jsonTitle.textContent = filename;
  jsonViewer.textContent = data.text;
  jsonViewer.scrollTop = 0;
  renderFiles();
  updateProtegeButton();
}

async function loadText(filename) {
  const runId = runSelect.value;
  if (!runId) return;
  const encoded = encodeURIComponent(filename);
  const resp = await fetch(`/api/runs/${runId}/text/${encoded}`);
  const data = await resp.json();
  if (data.error) {
    jsonViewer.textContent = data.error;
    return;
  }
  state.activeFile = { filename };
  jsonTitle.textContent = filename;
  jsonViewer.textContent = data.text;
  jsonViewer.scrollTop = 0;
  renderFiles();
  updateProtegeButton();
}

function updateProtegeButton() {
  const active = state.activeFile;
  const filename = active ? active.filename : null;
  const shouldShow = filename === PROTEGE_FILE;
  openProtege.classList.toggle("hidden", !shouldShow);
  openProtegeCore.classList.toggle("hidden", !shouldShow);
  replaceCore.classList.toggle("hidden", !shouldShow);

  const showGraphdb = filename && GRAPHDB_FILES.has(filename);
  openGraphdb.classList.toggle("hidden", !showGraphdb);

  const showDownload = filename && DOWNLOAD_FILES.has(filename);
  downloadFile.classList.toggle("hidden", !showDownload);

  const showCopy = Boolean(filename && (filename.endsWith(".json") || filename.endsWith(".txt")));
  copyJson.classList.toggle("hidden", !showCopy);
}

runSelect.addEventListener("change", (event) => {
  fetchFiles(event.target.value);
});

refreshRuns.addEventListener("click", () => {
  fetchRuns();
});

showDebug.addEventListener("change", () => {
  renderFiles();
});

runForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  runBtn.disabled = true;
  runStatus.textContent = "Starting pipeline...";
  setProgress(0);
  const formData = new FormData(runForm);
  try {
    const resp = await fetch("/api/run", {
      method: "POST",
      body: formData,
    });
    const data = await resp.json();
    if (!resp.ok) {
      runStatus.textContent = data.error || "Pipeline failed.";
      runBtn.disabled = false;
      return;
    }
    if (data.run_id) {
      startStatusPolling(data.run_id);
    }
  } catch (err) {
    runStatus.textContent = "Pipeline failed to start.";
  } finally {
    runBtn.disabled = false;
  }
});

function showModal() {
  modal.classList.add("show");
  modal.setAttribute("aria-hidden", "false");
}

function hideModal() {
  modal.classList.remove("show");
  modal.setAttribute("aria-hidden", "true");
}

function showErrorModal(message) {
  errorMessage.textContent = message;
  errorModal.classList.add("show");
  errorModal.setAttribute("aria-hidden", "false");
}

function hideErrorModal() {
  errorModal.classList.remove("show");
  errorModal.setAttribute("aria-hidden", "true");
}

closeModal.addEventListener("click", hideModal);
modal.addEventListener("click", (event) => {
  if (event.target === modal) {
    hideModal();
  }
});

closeErrorModal.addEventListener("click", hideErrorModal);
errorModal.addEventListener("click", (event) => {
  if (event.target === errorModal) {
    hideErrorModal();
  }
});

copyJson.addEventListener("click", async () => {
  const text = jsonViewer.textContent;
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    copyJson.textContent = "Copied";
    setTimeout(() => (copyJson.textContent = "Copy"), 1200);
  } catch {
    copyJson.textContent = "Failed";
    setTimeout(() => (copyJson.textContent = "Copy"), 1200);
  }
});

downloadFile.addEventListener("click", () => {
  const runId = runSelect.value;
  if (!runId || !state.activeFile) return;
  const encoded = encodeURIComponent(state.activeFile.filename);
  window.location.href = `/api/runs/${runId}/download/${encoded}`;
});


openProtege.addEventListener("click", async () => {
  const runId = runSelect.value;
  if (!runId || !state.activeFile) return;
  if (state.activeFile.filename !== "ilog_extended.ttl") return;
  try {
    const resp = await fetch(`/api/runs/${runId}/protege`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename: state.activeFile.filename }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      jsonViewer.textContent = data.error || "Unable to open Protégé.";
      return;
    }
    jsonViewer.textContent = "Opening in Protege...";
  } catch {
    jsonViewer.textContent = "Unable to reach the server.";
  }
});

openProtegeCore.addEventListener("click", async () => {
  const runId = runSelect.value;
  if (!runId || !state.activeFile) return;
  if (state.activeFile.filename !== "ilog_extended.ttl") return;
  try {
    const resp = await fetch(`/api/runs/${runId}/protege-core`, {
      method: "POST",
    });
    const data = await resp.json();
    if (!resp.ok) {
      jsonViewer.textContent = data.error || "Unable to open Protege.";
      return;
    }
    jsonViewer.textContent = "Opening core ontology in Protege...";
  } catch {
    jsonViewer.textContent = "Unable to reach the server.";
  }
});

replaceCore.addEventListener("click", async () => {
  const runId = runSelect.value;
  if (!runId || !state.activeFile) return;
  if (state.activeFile.filename !== "ilog_extended.ttl") return;
  const confirmed = window.confirm(
    "Replace core ontology with this ilog_extended.ttl?"
  );
  if (!confirmed) return;
  try {
    const resp = await fetch(`/api/runs/${runId}/replace-core`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename: state.activeFile.filename }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      jsonViewer.textContent = data.error || "Replace failed.";
      return;
    }
    jsonViewer.textContent = "Core ontology replaced.";
  } catch {
    jsonViewer.textContent = "Unable to reach the server.";
  }
});

openGraphdb.addEventListener("click", async () => {
  const runId = runSelect.value;
  if (!runId || !state.activeFile) return;
  try {
    const resp = await fetch(`/api/runs/${runId}/graphdb-import`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename: state.activeFile.filename }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      jsonViewer.textContent = data.error || "GraphDB import failed.";
      return;
    }
    jsonViewer.textContent = "Imported into GraphDB.";
  } catch {
    jsonViewer.textContent = "Unable to reach the server.";
  }
});

setModality("text");
applyProviderFilter();
const storedTheme = localStorage.getItem("theme");
const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
applyTheme(storedTheme || (prefersDark ? "dark" : "light"));
fetchRuns();
