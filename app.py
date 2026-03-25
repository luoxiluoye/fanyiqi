from __future__ import annotations

import io
import json
import os
import re
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import fitz  # PyMuPDF
from docx import Document
from flask import Flask, jsonify, render_template, request, send_file
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from transformers import MarianMTModel, MarianTokenizer

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
GLOSSARY_DIR = BASE_DIR / "glossaries"
GLOSSARY_DIR.mkdir(exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024

MODEL_PRESETS = {
    "en-zh": "Helsinki-NLP/opus-mt-en-zh",
    "zh-en": "Helsinki-NLP/opus-mt-zh-en",
    "de-en": "Helsinki-NLP/opus-mt-de-en",
    "fr-en": "Helsinki-NLP/opus-mt-fr-en",
}


@dataclass
class BilingualRow:
    index: int
    source: str
    translation: str


@dataclass
class CacheEntry:
    rows: list[BilingualRow]
    raw_text: str
    model_key: str


class TranslatorPool:
    def __init__(self) -> None:
        self._models: dict[str, tuple[MarianTokenizer, MarianMTModel]] = {}

    def _get(self, model_key: str) -> tuple[MarianTokenizer, MarianMTModel]:
        if model_key not in MODEL_PRESETS:
            raise ValueError("不支持该翻译方向")
        if model_key not in self._models:
            model_name = MODEL_PRESETS[model_key]
            tokenizer = MarianTokenizer.from_pretrained(model_name)
            model = MarianMTModel.from_pretrained(model_name)
            self._models[model_key] = (tokenizer, model)
        return self._models[model_key]

    def translate(self, text: str, model_key: str) -> str:
        text = text.strip()
        if not text:
            return ""
        tokenizer, model = self._get(model_key)
        encoded = tokenizer([text], return_tensors="pt", truncation=True, max_length=512)
        generated = model.generate(**encoded, max_new_tokens=512)
        return tokenizer.decode(generated[0], skip_special_tokens=True)

    def translate_batch(self, texts: list[str], model_key: str, batch_size: int = 8) -> list[str]:
        tokenizer, model = self._get(model_key)
        results: list[str] = []
        for i in range(0, len(texts), batch_size):
            chunk = texts[i : i + batch_size]
            encoded = tokenizer(chunk, return_tensors="pt", padding=True, truncation=True, max_length=512)
            generated = model.generate(**encoded, max_new_tokens=512)
            results.extend(tokenizer.decode(g, skip_special_tokens=True) for g in generated)
        return results


translator_pool = TranslatorPool()
CACHE: dict[str, CacheEntry] = {}


def clean_text(text: str, mode: str) -> str:
    mode = mode or "normal"
    text = re.sub(r"\r\n?", "\n", text)
    if mode == "academic":
        text = re.sub(r"-\n", "", text)
        text = re.sub(r"\n(?=[a-z])", " ", text)
    return text


def split_paragraphs(text: str) -> list[str]:
    chunks = [c.strip() for c in re.split(r"\n{2,}", text) if c.strip()]
    if chunks:
        return chunks
    return [line.strip() for line in text.split("\n") if line.strip()]


def parse_glossary_lines(content: str) -> dict[str, str]:
    glossary: dict[str, str] = {}
    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            glossary[k.strip()] = v.strip()
    return glossary


def parse_glossary_file(path: Path) -> dict[str, str]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k).strip(): str(v).strip() for k, v in raw.items() if str(k).strip()}
        raise ValueError("JSON 词典必须是对象格式，例如 {\"term\": \"译法\"}")
    if suffix in {".txt", ".csv"}:
        return parse_glossary_lines(path.read_text(encoding="utf-8", errors="ignore"))
    raise ValueError("词典仅支持 .txt / .csv / .json")


def load_saved_glossary(name: str) -> dict[str, str]:
    if not name:
        return {}
    safe_name = re.sub(r"[^a-zA-Z0-9_\-]", "", name)
    path = GLOSSARY_DIR / f"{safe_name}.json"
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {str(k): str(v) for k, v in payload.items()}


def save_glossary(name: str, glossary: dict[str, str]) -> None:
    safe_name = re.sub(r"[^a-zA-Z0-9_\-]", "", name)
    if not safe_name:
        raise ValueError("词典名称无效")
    path = GLOSSARY_DIR / f"{safe_name}.json"
    path.write_text(json.dumps(glossary, ensure_ascii=False, indent=2), encoding="utf-8")


def list_glossaries() -> list[str]:
    names = []
    for p in GLOSSARY_DIR.glob("*.json"):
        names.append(p.stem)
    return sorted(names)


def load_auto_glossary(model_key: str) -> dict[str, str]:
    """Automatically load local dictionaries without manual upload click each time.

    Priority:
    1) glossaries/default_<model_key>.json
    2) glossaries/default.json
    3) merge all glossaries/auto_*.json
    """
    merged: dict[str, str] = {}

    model_default = GLOSSARY_DIR / f"default_{model_key}.json"
    global_default = GLOSSARY_DIR / "default.json"

    for path in [global_default, model_default]:
        if path.exists():
            payload = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                merged.update({str(k): str(v) for k, v in payload.items()})

    for path in sorted(GLOSSARY_DIR.glob("auto_*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            merged.update({str(k): str(v) for k, v in payload.items()})

    return merged


def apply_glossary(text: str, glossary: dict[str, str]) -> str:
    out = text
    for src, target in glossary.items():
        out = re.sub(re.escape(src), target, out, flags=re.IGNORECASE)
    return out


def read_pdf(path: Path) -> str:
    parts: list[str] = []
    with fitz.open(path) as doc:
        for page in doc:
            txt = page.get_text("text")
            if txt.strip():
                parts.append(txt)
    return "\n\n".join(parts)


def read_docx(path: Path) -> str:
    doc = Document(path)
    return "\n\n".join(p.text.strip() for p in doc.paragraphs if p.text.strip())


def read_txt(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return read_pdf(path)
    if suffix == ".docx":
        return read_docx(path)
    if suffix in {".txt", ".md"}:
        return read_txt(path)
    raise ValueError("仅支持 PDF / DOCX / TXT / MD")


def build_bilingual_rows(paragraphs: Iterable[str], model_key: str, glossary: dict[str, str]) -> list[BilingualRow]:
    items = [p.strip() for p in paragraphs if p.strip()]
    translated = translator_pool.translate_batch(items, model_key=model_key)
    rows = []
    for i, (src, tr) in enumerate(zip(items, translated, strict=False), start=1):
        rows.append(BilingualRow(index=i, source=src, translation=apply_glossary(tr, glossary)))
    return rows


def export_bilingual_pdf(rows: list[BilingualRow]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.2 * cm, rightMargin=1.2 * cm)
    styles = getSampleStyleSheet()
    story = [Paragraph("Bilingual Reading Export", styles["Title"]), Spacer(1, 0.4 * cm)]

    data = [["No.", "Original", "Translation"]]
    for row in rows:
        data.append([
            str(row.index),
            Paragraph(row.source.replace("\n", "<br/>"), styles["BodyText"]),
            Paragraph(row.translation.replace("\n", "<br/>"), styles["BodyText"]),
        ])

    table = Table(data, colWidths=[1.2 * cm, 7.7 * cm, 8.0 * cm], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
            ]
        )
    )
    story.append(table)
    doc.build(story)
    buf.seek(0)
    return buf.read()


def export_bilingual_docx(rows: list[BilingualRow]) -> bytes:
    doc = Document()
    doc.add_heading("Bilingual Reading Export", level=1)
    table = doc.add_table(rows=1, cols=3)
    hdr = table.rows[0].cells
    hdr[0].text = "No."
    hdr[1].text = "Original"
    hdr[2].text = "Translation"
    for row in rows:
        cells = table.add_row().cells
        cells[0].text = str(row.index)
        cells[1].text = row.source
        cells[2].text = row.translation
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.read()


def calc_word_stats(text: str, top_n: int = 20) -> list[dict[str, int | str]]:
    tokens = re.findall(r"[A-Za-z][A-Za-z\-']+", text.lower())
    stop = {"the", "a", "an", "and", "or", "to", "in", "of", "for", "with", "on", "at", "is", "are", "was", "were"}
    cnt = Counter(t for t in tokens if t not in stop and len(t) > 2)
    return [{"word": w, "count": c} for w, c in cnt.most_common(top_n)]


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", glossary_names=list_glossaries())


@app.route("/glossary/list", methods=["GET"])
def glossary_list():
    return jsonify({"items": list_glossaries()})


@app.route("/glossary/upload", methods=["POST"])
def glossary_upload():
    f = request.files.get("file")
    name = (request.form.get("name") or "").strip()
    if not f or not f.filename:
        return jsonify({"error": "请先上传词典文件"}), 400
    if not name:
        return jsonify({"error": "请填写词典名称"}), 400

    file_id = str(uuid.uuid4())
    ext = Path(f.filename).suffix.lower()
    temp = UPLOAD_DIR / f"{file_id}{ext}"
    f.save(temp)
    try:
        glossary = parse_glossary_file(temp)
        if not glossary:
            return jsonify({"error": "词典为空，请检查格式"}), 400
        save_glossary(name, glossary)
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": f"词典导入失败: {e}"}), 400
    finally:
        if temp.exists():
            os.remove(temp)

    return jsonify({"ok": True, "name": name, "size": len(glossary)})


@app.route("/glossary/auto_status", methods=["GET"])
def glossary_auto_status():
    model_key = request.args.get("model_key", "en-zh")
    payload = load_auto_glossary(model_key)
    return jsonify({"enabled": True, "model_key": model_key, "count": len(payload)})


@app.route("/upload", methods=["POST"])
def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "请先上传文件"}), 400

    ext = Path(f.filename).suffix.lower()
    if ext not in {".pdf", ".docx", ".txt", ".md"}:
        return jsonify({"error": "仅支持 PDF / DOCX / TXT / MD"}), 400

    model_key = request.form.get("model_key", "en-zh")
    preprocess_mode = request.form.get("preprocess_mode", "normal")
    manual_glossary = parse_glossary_lines(request.form.get("glossary", ""))
    glossary_name = request.form.get("glossary_name", "")
    auto_glossary_enabled = request.form.get("auto_glossary", "1") == "1"
    auto_glossary = load_auto_glossary(model_key) if auto_glossary_enabled else {}
    saved_glossary = load_saved_glossary(glossary_name)
    glossary = {**auto_glossary, **saved_glossary, **manual_glossary}

    file_id = str(uuid.uuid4())
    dest = UPLOAD_DIR / f"{file_id}{ext}"
    f.save(dest)

    try:
        raw_text = extract_text(dest)
        cleaned = clean_text(raw_text, preprocess_mode)
        paragraphs = split_paragraphs(cleaned)
        rows = build_bilingual_rows(paragraphs, model_key=model_key, glossary=glossary)
        CACHE[file_id] = CacheEntry(rows=rows, raw_text=cleaned, model_key=model_key)
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": f"处理失败: {e}"}), 500
    finally:
        if dest.exists():
            os.remove(dest)

    return jsonify(
        {
            "file_id": file_id,
            "rows": [{"index": r.index, "source": r.source, "translation": r.translation} for r in rows],
            "model_key": model_key,
            "tools": ["自动本地词典", "词典导入", "术语表", "文本清洗", "划词翻译", "词频统计", "PDF/DOCX 导出"],
            "auto_glossary_size": len(auto_glossary),
        }
    )


@app.route("/translate_selection", methods=["POST"])
def translate_selection():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    model_key = data.get("model_key", "en-zh")
    if not text:
        return jsonify({"error": "未选中内容"}), 400
    return jsonify({"translation": translator_pool.translate(text, model_key=model_key)})


@app.route("/word_stats/<file_id>", methods=["GET"])
def word_stats(file_id: str):
    entry = CACHE.get(file_id)
    if not entry:
        return jsonify({"error": "记录不存在，请重新上传"}), 404
    return jsonify({"stats": calc_word_stats(entry.raw_text)})


@app.route("/export/<file_id>", methods=["GET"])
def export_pdf(file_id: str):
    entry = CACHE.get(file_id)
    if not entry:
        return jsonify({"error": "记录不存在，请重新上传"}), 404
    payload = export_bilingual_pdf(entry.rows)
    return send_file(io.BytesIO(payload), as_attachment=True, download_name="bilingual_export.pdf", mimetype="application/pdf")


@app.route("/export_docx/<file_id>", methods=["GET"])
def export_docx(file_id: str):
    entry = CACHE.get(file_id)
    if not entry:
        return jsonify({"error": "记录不存在，请重新上传"}), 404
    payload = export_bilingual_docx(entry.rows)
    return send_file(
        io.BytesIO(payload),
        as_attachment=True,
        download_name="bilingual_export.docx",
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
