const fileInput = document.getElementById("fileInput");
const uploadBtn = document.getElementById("uploadBtn");
const exportBtn = document.getElementById("exportBtn");
const exportDocxBtn = document.getElementById("exportDocxBtn");
const statsBtn = document.getElementById("statsBtn");
const modelSelect = document.getElementById("modelSelect");
const preprocessMode = document.getElementById("preprocessMode");
const glossaryInput = document.getElementById("glossary");
const savedGlossarySelect = document.getElementById("savedGlossarySelect");
const glossaryNameInput = document.getElementById("glossaryName");
const glossaryFileInput = document.getElementById("glossaryFile");
const uploadGlossaryBtn = document.getElementById("uploadGlossaryBtn");
const refreshGlossaryBtn = document.getElementById("refreshGlossaryBtn");
const autoGlossary = document.getElementById("autoGlossary");
const grid = document.getElementById("grid");
const statusEl = document.getElementById("status");
const statsPanel = document.getElementById("statsPanel");
const selectedText = document.getElementById("selectedText");
const translateSelectionBtn = document.getElementById("translateSelectionBtn");
const selectionTranslation = document.getElementById("selectionTranslation");
const selectionBox = document.getElementById("selectionBox");

let currentFileId = null;
let currentModelKey = "en-zh";

function setStatus(message, isError = false) {
  statusEl.textContent = message;
  statusEl.style.color = isError ? "#d93025" : "#3c4043";
}

function renderRows(rows) {
  grid.innerHTML = "";
  rows.forEach((row) => {
    const wrapper = document.createElement("article");
    wrapper.className = "row";

    const source = document.createElement("div");
    source.className = "cell source";
    source.innerHTML = `<div class="idx">#${row.index}</div><div>${row.source.replaceAll("\n", "<br/>")}</div>`;

    const target = document.createElement("div");
    target.className = "cell";
    target.innerHTML = `<div class="idx">#${row.index}</div><div>${row.translation.replaceAll("\n", "<br/>")}</div>`;

    wrapper.append(source, target);
    grid.appendChild(wrapper);
  });
}

async function refreshGlossaryList() {
  try {
    const res = await fetch("/glossary/list");
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "加载词典失败");

    const keep = savedGlossarySelect.value;
    savedGlossarySelect.innerHTML = `<option value="">不使用</option>`;
    data.items.forEach((name) => {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name;
      savedGlossarySelect.appendChild(option);
    });
    savedGlossarySelect.value = keep;
  } catch (err) {
    setStatus(err.message, true);
  }
}

uploadGlossaryBtn.addEventListener("click", async () => {
  if (!glossaryFileInput.files?.length) {
    setStatus("请先选择词典文件。", true);
    return;
  }
  const name = glossaryNameInput.value.trim();
  if (!name) {
    setStatus("请填写词典名称。", true);
    return;
  }

  const formData = new FormData();
  formData.append("name", name);
  formData.append("file", glossaryFileInput.files[0]);

  try {
    const res = await fetch("/glossary/upload", { method: "POST", body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "词典上传失败");
    setStatus(`词典导入成功：${data.name}（${data.size} 条）`);
    await refreshGlossaryList();
    savedGlossarySelect.value = data.name;
  } catch (err) {
    setStatus(err.message, true);
  }
});

refreshGlossaryBtn.addEventListener("click", refreshGlossaryList);

uploadBtn.addEventListener("click", async () => {
  if (!fileInput.files?.length) {
    setStatus("请先选择文件。", true);
    return;
  }

  const formData = new FormData();
  formData.append("file", fileInput.files[0]);
  formData.append("model_key", modelSelect.value);
  formData.append("preprocess_mode", preprocessMode.value);
  formData.append("glossary", glossaryInput.value || "");
  formData.append("glossary_name", savedGlossarySelect.value || "");
  formData.append("auto_glossary", autoGlossary.checked ? "1" : "0");

  setStatus("正在读取并翻译，请稍候...");
  uploadBtn.disabled = true;
  statsPanel.classList.add("hidden");

  try {
    const res = await fetch("/upload", { method: "POST", body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "上传失败");

    currentFileId = data.file_id;
    currentModelKey = data.model_key;
    renderRows(data.rows);

    exportBtn.disabled = false;
    exportDocxBtn.disabled = false;
    statsBtn.disabled = false;
    setStatus(`完成：共 ${data.rows.length} 段。自动词典条目：${data.auto_glossary_size}。已启用工具：${data.tools.join("、")}`);
  } catch (err) {
    setStatus(err.message, true);
  } finally {
    uploadBtn.disabled = false;
  }
});

exportBtn.addEventListener("click", () => {
  if (!currentFileId) return;
  window.location.href = `/export/${currentFileId}`;
});

exportDocxBtn.addEventListener("click", () => {
  if (!currentFileId) return;
  window.location.href = `/export_docx/${currentFileId}`;
});

statsBtn.addEventListener("click", async () => {
  if (!currentFileId) return;
  try {
    const res = await fetch(`/word_stats/${currentFileId}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "词频统计失败");
    const lines = data.stats.map((i, idx) => `${idx + 1}. ${i.word} (${i.count})`);
    statsPanel.textContent = `词频 Top ${data.stats.length}:\n` + lines.join("\n");
    statsPanel.classList.remove("hidden");
  } catch (err) {
    setStatus(err.message, true);
  }
});

document.addEventListener("mouseup", () => {
  const text = window.getSelection()?.toString().trim();
  if (!text) return;
  selectedText.textContent = text;
  selectionTranslation.textContent = "";
  selectionBox.classList.remove("hidden");
});

translateSelectionBtn.addEventListener("click", async () => {
  const text = selectedText.textContent.trim();
  if (!text) return;

  selectionTranslation.textContent = "翻译中...";
  try {
    const res = await fetch("/translate_selection", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, model_key: currentModelKey }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "翻译失败");
    selectionTranslation.textContent = data.translation;
  } catch (err) {
    selectionTranslation.textContent = err.message;
  }
});
