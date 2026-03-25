from __future__ import annotations

import argparse
from pathlib import Path

from app import (
    build_bilingual_rows,
    export_bilingual_docx,
    export_bilingual_pdf,
    extract_text,
    parse_glossary_file,
    parse_glossary_lines,
    split_paragraphs,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="离线文献翻译 CLI（无需网页上传）")
    parser.add_argument("input", type=Path, help="输入文件路径（pdf/docx/txt/md）")
    parser.add_argument("--model", default="en-zh", help="翻译方向：en-zh/zh-en/de-en/fr-en")
    parser.add_argument("--glossary-file", type=Path, default=None, help="术语词典文件（txt/csv/json）")
    parser.add_argument("--glossary-lines", default="", help="临时术语，格式 source=target，可用 ; 分隔多条")
    parser.add_argument("--out-prefix", default="translated", help="输出文件前缀")
    args = parser.parse_args()

    if not args.input.exists():
        raise SystemExit(f"输入文件不存在: {args.input}")

    glossary: dict[str, str] = {}
    if args.glossary_file:
        glossary.update(parse_glossary_file(args.glossary_file))
    if args.glossary_lines.strip():
        glossary.update(parse_glossary_lines(args.glossary_lines.replace(";", "\n")))

    raw_text = extract_text(args.input)
    paragraphs = split_paragraphs(raw_text)
    rows = build_bilingual_rows(paragraphs, model_key=args.model, glossary=glossary)

    out_txt = Path(f"{args.out_prefix}.txt")
    with out_txt.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(f"[{row.index}]\n")
            f.write(f"SRC: {row.source}\n")
            f.write(f"TRG: {row.translation}\n\n")

    out_pdf = Path(f"{args.out_prefix}.pdf")
    out_pdf.write_bytes(export_bilingual_pdf(rows))

    out_docx = Path(f"{args.out_prefix}.docx")
    out_docx.write_bytes(export_bilingual_docx(rows))

    print(f"完成：{len(rows)} 段")
    print(f"TXT:  {out_txt.resolve()}")
    print(f"PDF:  {out_pdf.resolve()}")
    print(f"DOCX: {out_docx.resolve()}")


if __name__ == "__main__":
    main()
