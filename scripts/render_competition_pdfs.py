#!/usr/bin/env python3
"""Validate a competition record and render archive + brief PDFs."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Iterable
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Flowable,
    HRFlowable,
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


ALLOWED_STATUSES = {"正文明确", "官网补充", "上下文推断", "未明确", "来源冲突"}
PAGE_WIDTH, PAGE_HEIGHT = A4
LEFT_MARGIN = 18 * mm
RIGHT_MARGIN = 18 * mm
TOP_MARGIN = 20 * mm
BOTTOM_MARGIN = 18 * mm
CONTENT_WIDTH = PAGE_WIDTH - LEFT_MARGIN - RIGHT_MARGIN

NAVY = colors.HexColor("#10233F")
BLUE = colors.HexColor("#2563EB")
CYAN = colors.HexColor("#0891B2")
INK = colors.HexColor("#172033")
MUTED = colors.HexColor("#667085")
LINE = colors.HexColor("#D9E2EF")
PAPER = colors.HexColor("#F6F8FC")
PALE_BLUE = colors.HexColor("#EAF2FF")
PALE_CYAN = colors.HexColor("#E8F8FB")
PALE_ORANGE = colors.HexColor("#FFF4E5")
PALE_RED = colors.HexColor("#FDECEC")
RED = colors.HexColor("#B42318")
ORANGE = colors.HexColor("#B54708")
WHITE = colors.white


def fail(message: str) -> None:
    raise ValueError(message)


def require_dict(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        fail(f"{path} 必须是对象")
    return value


def require_list(value: Any, path: str) -> list[Any]:
    if not isinstance(value, list):
        fail(f"{path} 必须是数组")
    return value


def require_text(value: Any, path: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        fail(f"{path} 必须是{'可为空的' if allow_empty else '非空'}字符串")
    return value


def validate_fact(fact: Any, path: str, ref_ids: set[str], label_required: bool = True) -> None:
    item = require_dict(fact, path)
    if label_required:
        require_text(item.get("label"), f"{path}.label")
    require_text(item.get("value"), f"{path}.value")
    status = require_text(item.get("status"), f"{path}.status")
    if status not in ALLOWED_STATUSES:
        fail(f"{path}.status 不受支持: {status}")
    sources = require_list(item.get("sources", []), f"{path}.sources")
    for idx, source in enumerate(sources):
        source_id = require_text(source, f"{path}.sources[{idx}]")
        if source_id not in ref_ids:
            fail(f"{path}.sources[{idx}] 引用了不存在的来源: {source_id}")
    if status not in {"未明确", "上下文推断"} and not sources:
        fail(f"{path} 状态为 {status} 时必须至少引用一个来源")
    if "note" in item:
        require_text(item["note"], f"{path}.note", allow_empty=True)


def validate_record(data: Any) -> dict[str, Any]:
    root = require_dict(data, "record")
    metadata = require_dict(root.get("metadata"), "metadata")
    for key in ("competition_name", "filename_stem", "article_title", "captured_at", "source_type"):
        require_text(metadata.get(key), f"metadata.{key}")
    for key in ("source_url", "archive_note"):
        require_text(metadata.get(key, ""), f"metadata.{key}", allow_empty=True)

    refs = require_list(root.get("references"), "references")
    if not refs:
        fail("references 至少需要一个来源")
    ref_ids: set[str] = set()
    for idx, raw_ref in enumerate(refs):
        ref = require_dict(raw_ref, f"references[{idx}]")
        ref_id = require_text(ref.get("id"), f"references[{idx}].id")
        if ref_id in ref_ids:
            fail(f"来源 ID 重复: {ref_id}")
        ref_ids.add(ref_id)
        for key in ("label", "type", "checked_at"):
            require_text(ref.get(key), f"references[{idx}].{key}")
        require_text(ref.get("url", ""), f"references[{idx}].url", allow_empty=True)

    blocks = require_list(root.get("source_blocks"), "source_blocks")
    if not blocks:
        fail("source_blocks 不能为空")
    block_ids: set[str] = set()
    relevant_ids: set[str] = set()
    missing_block_ids: set[str] = set()
    allowed_block_types = {"heading", "paragraph", "list", "table", "image", "image_missing", "quote", "footer"}
    for idx, raw_block in enumerate(blocks):
        block = require_dict(raw_block, f"source_blocks[{idx}]")
        block_id = require_text(block.get("id"), f"source_blocks[{idx}].id")
        if block_id in block_ids:
            fail(f"原文块 ID 重复: {block_id}")
        block_ids.add(block_id)
        block_type = require_text(block.get("type"), f"source_blocks[{idx}].type")
        if block_type not in allowed_block_types:
            fail(f"source_blocks[{idx}].type 不受支持: {block_type}")
        if not isinstance(block.get("competition_relevant"), bool):
            fail(f"source_blocks[{idx}].competition_relevant 必须是布尔值")
        if block["competition_relevant"]:
            relevant_ids.add(block_id)
        if block_type in {"heading", "paragraph", "quote", "footer"}:
            require_text(block.get("text"), f"source_blocks[{idx}].text", allow_empty=False)
        elif block_type == "list":
            items = require_list(block.get("items"), f"source_blocks[{idx}].items")
            for item_idx, item in enumerate(items):
                require_text(item, f"source_blocks[{idx}].items[{item_idx}]")
        elif block_type == "table":
            columns = require_list(block.get("columns"), f"source_blocks[{idx}].columns")
            rows = require_list(block.get("rows"), f"source_blocks[{idx}].rows")
            if not columns:
                fail(f"source_blocks[{idx}].columns 不能为空")
            for row_idx, row in enumerate(rows):
                cells = require_list(row, f"source_blocks[{idx}].rows[{row_idx}]")
                if len(cells) != len(columns):
                    fail(f"source_blocks[{idx}].rows[{row_idx}] 列数不匹配")
        elif block_type == "image":
            image_path = require_text(block.get("path"), f"source_blocks[{idx}].path")
            if not Path(image_path).is_file():
                fail(f"图片不存在: {image_path}")
        elif block_type == "image_missing":
            if not isinstance(block.get("image_number"), int) or block["image_number"] < 1:
                fail(f"source_blocks[{idx}].image_number 必须是正整数")
            missing_block_ids.add(block_id)

    brief = require_dict(root.get("brief"), "brief")
    require_text(brief.get("summary"), "brief.summary")
    quick_facts = require_list(brief.get("quick_facts"), "brief.quick_facts")
    if not quick_facts:
        fail("brief.quick_facts 不能为空")
    for idx, fact in enumerate(quick_facts):
        validate_fact(fact, f"brief.quick_facts[{idx}]", ref_ids)

    sections = require_list(brief.get("sections"), "brief.sections")
    for idx, raw_section in enumerate(sections):
        section = require_dict(raw_section, f"brief.sections[{idx}]")
        require_text(section.get("title"), f"brief.sections[{idx}].title")
        kind = require_text(section.get("kind"), f"brief.sections[{idx}].kind")
        if kind in {"facts", "bullets"}:
            items = require_list(section.get("items"), f"brief.sections[{idx}].items")
            for item_idx, fact in enumerate(items):
                validate_fact(
                    fact,
                    f"brief.sections[{idx}].items[{item_idx}]",
                    ref_ids,
                    label_required=(kind == "facts"),
                )
        elif kind == "table":
            columns = require_list(section.get("columns"), f"brief.sections[{idx}].columns")
            rows = require_list(section.get("rows"), f"brief.sections[{idx}].rows")
            if not columns:
                fail(f"brief.sections[{idx}].columns 不能为空")
            for col_idx, column in enumerate(columns):
                require_text(column, f"brief.sections[{idx}].columns[{col_idx}]")
            if not any("来源" in str(column) or "状态" in str(column) for column in columns):
                fail(f"brief.sections[{idx}] 表格必须包含来源或状态列")
            for row_idx, row in enumerate(rows):
                cells = require_list(row, f"brief.sections[{idx}].rows[{row_idx}]")
                if len(cells) != len(columns):
                    fail(f"brief.sections[{idx}].rows[{row_idx}] 列数不匹配")
                for cell_idx, cell in enumerate(cells):
                    require_text(str(cell), f"brief.sections[{idx}].rows[{row_idx}][{cell_idx}]")
            if "col_widths" in section:
                widths = require_list(section["col_widths"], f"brief.sections[{idx}].col_widths")
                if len(widths) != len(columns) or not all(isinstance(x, (int, float)) and x > 0 for x in widths):
                    fail(f"brief.sections[{idx}].col_widths 必须与列数匹配且全部大于零")
        else:
            fail(f"brief.sections[{idx}].kind 不受支持: {kind}")

    audit = require_dict(root.get("audit"), "audit")
    missing_images = require_list(audit.get("missing_images", []), "audit.missing_images")
    missing_image_ids: set[str] = set()
    for idx, block_id in enumerate(missing_images):
        checked_id = require_text(block_id, f"audit.missing_images[{idx}]")
        if checked_id not in block_ids:
            fail(f"audit.missing_images 引用了不存在的块: {block_id}")
        missing_image_ids.add(checked_id)
    if missing_image_ids != missing_block_ids:
        missing = missing_block_ids - missing_image_ids
        extra = missing_image_ids - missing_block_ids
        details = []
        if missing:
            details.append("遗漏 " + ", ".join(sorted(missing)))
        if extra:
            details.append("非缺图块 " + ", ".join(sorted(extra)))
        fail("audit.missing_images 与 image_missing 原文块不一致: " + "；".join(details))
    unresolved_fields = require_list(audit.get("unresolved_fields", []), "audit.unresolved_fields")
    for idx, fact in enumerate(unresolved_fields):
        validate_fact(fact, f"audit.unresolved_fields[{idx}]", ref_ids)
    conflicts = require_list(audit.get("conflicts", []), "audit.conflicts")
    for idx, fact in enumerate(conflicts):
        validate_fact(fact, f"audit.conflicts[{idx}]", ref_ids)
        if fact["status"] != "来源冲突":
            fail(f"audit.conflicts[{idx}].status 必须为 来源冲突")

    coverage = require_dict(audit.get("coverage"), "audit.coverage")
    mapped = set(require_list(coverage.get("mapped_source_blocks"), "audit.coverage.mapped_source_blocks"))
    unresolved = set(require_list(coverage.get("unresolved_source_blocks"), "audit.coverage.unresolved_source_blocks"))
    overlap = mapped & unresolved
    if overlap:
        fail(f"原文块不能同时标记为已映射和未解决: {', '.join(sorted(overlap))}")
    unknown = (mapped | unresolved) - block_ids
    if unknown:
        fail(f"coverage 引用了不存在的原文块: {', '.join(sorted(unknown))}")
    uncovered = relevant_ids - mapped - unresolved
    if uncovered:
        fail(f"存在未映射且未解释的赛事相关原文块: {', '.join(sorted(uncovered))}")
    return root


def find_font() -> tuple[str, str]:
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/Library/Fonts/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/source-han-sans/SourceHanSansCN-Regular.otf",
    ]
    for candidate in candidates:
        path = Path(candidate)
        if not path.is_file():
            continue
        try:
            kwargs: dict[str, Any] = {"subfontIndex": 0} if path.suffix.lower() == ".ttc" else {}
            pdfmetrics.registerFont(TTFont("CompetitionCN", str(path), **kwargs))
            return "CompetitionCN", str(path)
        except Exception:
            continue
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light", "ReportLab CID fallback"


def build_styles(font_name: str) -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()

    def style(name: str, **kwargs: Any) -> ParagraphStyle:
        defaults = {
            "fontName": font_name,
            "textColor": INK,
            "wordWrap": "CJK",
            "allowWidows": 0,
            "allowOrphans": 0,
        }
        defaults.update(kwargs)
        return ParagraphStyle(name, parent=base["Normal"], **defaults)

    return {
        "cover_kicker": style("CoverKicker", fontSize=10, leading=14, textColor=BLUE, alignment=TA_CENTER, spaceAfter=10),
        "cover_title": style("CoverTitle", fontSize=25, leading=34, textColor=NAVY, alignment=TA_CENTER, spaceAfter=12),
        "cover_subtitle": style("CoverSubtitle", fontSize=14, leading=20, textColor=CYAN, alignment=TA_CENTER, spaceAfter=24),
        "cover_note": style("CoverNote", fontSize=9, leading=15, textColor=MUTED, alignment=TA_CENTER),
        "h1": style("H1", fontSize=17, leading=24, textColor=NAVY, spaceBefore=10, spaceAfter=8),
        "h2": style("H2", fontSize=13, leading=19, textColor=BLUE, spaceBefore=9, spaceAfter=6),
        "h3": style("H3", fontSize=10.5, leading=16, textColor=CYAN, spaceBefore=6, spaceAfter=4),
        "body": style("Body", fontSize=9.5, leading=16, spaceAfter=7),
        "small": style("Small", fontSize=7.8, leading=12, textColor=MUTED),
        "tiny": style("Tiny", fontSize=6.8, leading=9.5, textColor=MUTED),
        "table": style("Table", fontSize=7.4, leading=11, spaceAfter=0),
        "table_header": style("TableHeader", fontSize=7.8, leading=11, textColor=WHITE, alignment=TA_LEFT),
        "fact_label": style("FactLabel", fontSize=7.8, leading=11, textColor=NAVY),
        "fact_value": style("FactValue", fontSize=8.2, leading=12.5, textColor=INK),
        "fact_source": style("FactSource", fontSize=6.9, leading=10, textColor=MUTED),
        "quote": style("Quote", fontSize=9, leading=15, leftIndent=8, rightIndent=8, textColor=NAVY),
        "link": style("Link", fontSize=7.5, leading=11.5, textColor=BLUE),
    }


def paragraph(text: Any, style: ParagraphStyle) -> Paragraph:
    raw = "" if text is None else str(text)
    safe = linkify(raw).replace("\n", "<br/>")
    return Paragraph(safe, style)


URL_PATTERN = re.compile(
    r"([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|https?://[^\s<>]+|(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?:/[^\s<>]*)?)"
)


def linkify(text: str) -> str:
    text = text.replace("👇", "↓")
    parts: list[str] = []
    cursor = 0
    for match in URL_PATTERN.finditer(text):
        parts.append(escape(text[cursor : match.start()]))
        visible = match.group(0)
        trimmed = visible.rstrip("，。；：、！？,.!?:;)")
        trailing = visible[len(trimmed) :]
        if "@" in trimmed and not trimmed.startswith(("http://", "https://")):
            href = "mailto:" + trimmed
        else:
            href = trimmed if trimmed.startswith(("http://", "https://")) else "https://" + trimmed
        safe_href = escape(href, {'"': "&quot;"})
        parts.append(f'<link href="{safe_href}" color="#2563EB">{escape(trimmed)}</link>')
        parts.append(escape(trailing))
        cursor = match.end()
    parts.append(escape(text[cursor:]))
    return "".join(parts)


def link_paragraph(label: str, url: str, style: ParagraphStyle) -> Paragraph:
    safe_label = escape(label)
    safe_url = escape(url, {'"': "&quot;"})
    if url:
        return Paragraph(f'<link href="{safe_url}" color="#2563EB">{safe_label}</link>', style)
    return Paragraph(safe_label, style)


def reference_map(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {ref["id"]: ref for ref in record["references"]}


def fact_source_text(fact: dict[str, Any], refs: dict[str, dict[str, Any]]) -> str:
    labels = [refs[source_id]["label"] for source_id in fact.get("sources", [])]
    source_text = "、".join(labels) if labels else "无来源"
    return f"{fact['status']}｜{source_text}"


def make_doc(path: Path, title: str, font_name: str, document_kind: str) -> SimpleDocTemplate:
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=LEFT_MARGIN,
        rightMargin=RIGHT_MARGIN,
        topMargin=TOP_MARGIN,
        bottomMargin=BOTTOM_MARGIN,
        title=title,
        author="competition-still",
        subject=document_kind,
    )
    doc._competition_header = title  # type: ignore[attr-defined]
    doc._competition_kind = document_kind  # type: ignore[attr-defined]
    doc._competition_font = font_name  # type: ignore[attr-defined]
    return doc


def draw_first_page(canvas: Any, doc: Any) -> None:
    canvas.saveState()
    canvas.setFont(doc._competition_font, 7)
    canvas.setFillColor(MUTED)
    canvas.drawCentredString(PAGE_WIDTH / 2, 9 * mm, f"第 {doc.page} 页")
    canvas.restoreState()


def draw_later_page(canvas: Any, doc: Any) -> None:
    canvas.saveState()
    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.5)
    canvas.line(LEFT_MARGIN, PAGE_HEIGHT - 12 * mm, PAGE_WIDTH - RIGHT_MARGIN, PAGE_HEIGHT - 12 * mm)
    canvas.setFont(doc._competition_font, 7)
    canvas.setFillColor(MUTED)
    header = doc._competition_header
    if len(header) > 34:
        header = header[:34] + "…"
    canvas.drawString(LEFT_MARGIN, PAGE_HEIGHT - 9.5 * mm, header)
    canvas.drawRightString(PAGE_WIDTH - RIGHT_MARGIN, PAGE_HEIGHT - 9.5 * mm, doc._competition_kind)
    canvas.drawCentredString(PAGE_WIDTH / 2, 9 * mm, f"第 {doc.page} 页")
    canvas.restoreState()


def metadata_table(metadata: dict[str, Any], styles: dict[str, ParagraphStyle]) -> Table:
    rows = [
        [paragraph("文章标题", styles["fact_label"]), paragraph(metadata["article_title"], styles["fact_value"])],
        [paragraph("来源类型", styles["fact_label"]), paragraph(metadata["source_type"], styles["fact_value"])],
        [paragraph("来源链接", styles["fact_label"]), link_paragraph(metadata.get("source_url") or "未提供", metadata.get("source_url", ""), styles["link"])],
        [paragraph("归档时间", styles["fact_label"]), paragraph(metadata["captured_at"], styles["fact_value"])],
        [paragraph("归档说明", styles["fact_label"]), paragraph(metadata.get("archive_note", ""), styles["fact_value"])],
    ]
    table = Table(rows, colWidths=[30 * mm, CONTENT_WIDTH - 30 * mm], hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), PALE_BLUE),
                ("BACKGROUND", (1, 0), (1, -1), WHITE),
                ("GRID", (0, 0), (-1, -1), 0.4, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return table


class MissingImageBox(Flowable):
    def __init__(self, number: int, caption: str, font_name: str):
        super().__init__()
        self.width = CONTENT_WIDTH
        self.height = 34 * mm
        self.number = number
        self.caption = caption
        self.font_name = font_name

    def draw(self) -> None:
        self.canv.saveState()
        self.canv.setFillColor(PALE_ORANGE)
        self.canv.setStrokeColor(colors.HexColor("#F3B562"))
        self.canv.roundRect(0, 0, self.width, self.height, 6, fill=1, stroke=1)
        self.canv.setFillColor(ORANGE)
        self.canv.setFont(self.font_name, 12)
        self.canv.drawCentredString(self.width / 2, self.height / 2 + 7, f"缺失图片 {self.number}")
        self.canv.setFont(self.font_name, 9)
        self.canv.drawCentredString(self.width / 2, self.height / 2 - 8, "原图未提供，无法归档")
        if self.caption:
            caption = self.caption[:70]
            self.canv.setFont(self.font_name, 7)
            self.canv.setFillColor(MUTED)
            self.canv.drawCentredString(self.width / 2, 7, caption)
        self.canv.restoreState()


def scaled_image(path: str, max_width: float, max_height: float) -> Image:
    img = Image(path)
    scale = min(max_width / img.imageWidth, max_height / img.imageHeight, 1.0)
    img.drawWidth = img.imageWidth * scale
    img.drawHeight = img.imageHeight * scale
    img.hAlign = "CENTER"
    return img


def generic_table(
    columns: list[Any],
    rows: list[list[Any]],
    styles: dict[str, ParagraphStyle],
    col_widths: list[float] | None = None,
) -> Table:
    ratios = col_widths or [1.0] * len(columns)
    total = float(sum(ratios))
    widths = [CONTENT_WIDTH * float(ratio) / total for ratio in ratios]
    data = [[paragraph(value, styles["table_header"]) for value in columns]]
    data.extend([[paragraph(value, styles["table"]) for value in row] for row in rows])
    table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, PAPER]),
                ("GRID", (0, 0), (-1, -1), 0.35, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def archive_block_story(block: dict[str, Any], styles: dict[str, ParagraphStyle], font_name: str) -> list[Flowable]:
    block_id = block["id"]
    block_type = block["type"]
    prefix = f'<font color="#98A2B3" size="6.5">[{escape(block_id)}]</font> '
    if block_type == "heading":
        level = int(block.get("level", 2))
        key = "h1" if level <= 1 else "h2" if level == 2 else "h3"
        return [Paragraph(prefix + escape(block["text"]), styles[key])]
    if block_type in {"paragraph", "footer"}:
        key = "small" if block_type == "footer" else "body"
        return [Paragraph(prefix + linkify(block["text"]).replace("\n", "<br/>"), styles[key])]
    if block_type == "quote":
        quote = Table([[Paragraph(prefix + linkify(block["text"]).replace("\n", "<br/>"), styles["quote"])]], colWidths=[CONTENT_WIDTH])
        quote.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), PALE_BLUE), ("BOX", (0, 0), (-1, -1), 0.6, BLUE), ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        return [quote, Spacer(1, 6)]
    if block_type == "list":
        result: list[Flowable] = [Paragraph(prefix + "列表", styles["small"])]
        result.extend(Paragraph("• " + escape(item), styles["body"]) for item in block["items"])
        return result
    if block_type == "table":
        return [Paragraph(prefix + "表格", styles["small"]), generic_table(block["columns"], block["rows"], styles), Spacer(1, 7)]
    if block_type == "image_missing":
        return [
            KeepTogether(
                [
                    Paragraph(prefix + "图片占位", styles["small"]),
                    MissingImageBox(block["image_number"], block.get("caption", ""), font_name),
                    Spacer(1, 8),
                ]
            )
        ]
    if block_type == "image":
        result: list[Flowable] = [Paragraph(prefix + "图片", styles["small"]), scaled_image(block["path"], CONTENT_WIDTH, 180 * mm)]
        if block.get("caption"):
            result.append(paragraph(block["caption"], styles["small"]))
        if block.get("ocr_text"):
            result.append(paragraph("图片文字：" + block["ocr_text"], styles["small"]))
        result.append(Spacer(1, 8))
        return [KeepTogether(result)]
    return []


def render_archive(record: dict[str, Any], path: Path, font_name: str, styles: dict[str, ParagraphStyle]) -> None:
    metadata = record["metadata"]
    doc = make_doc(path, metadata["competition_name"], font_name, "原文归档")
    story: list[Flowable] = [
        Spacer(1, 28 * mm),
        paragraph("SOURCE ARCHIVE · CONTENT-PRESERVING EDITION", styles["cover_kicker"]),
        paragraph(metadata["competition_name"], styles["cover_title"]),
        paragraph("原文归档", styles["cover_subtitle"]),
        HRFlowable(width="34%", thickness=2, color=BLUE, spaceBefore=2, spaceAfter=18, hAlign="CENTER"),
        metadata_table(metadata, styles),
        Spacer(1, 14),
        paragraph("本文件按用户提供材料重排，保留内容与顺序，不代表公众号原始视觉版式。", styles["cover_note"]),
        PageBreak(),
        paragraph("原文内容", styles["h1"]),
    ]
    for block in record["source_blocks"]:
        story.extend(archive_block_story(block, styles, font_name))
    doc.build(story, onFirstPage=draw_first_page, onLaterPages=draw_later_page)


def status_color(status: str) -> colors.Color:
    return {
        "正文明确": PALE_BLUE,
        "官网补充": PALE_CYAN,
        "上下文推断": PALE_ORANGE,
        "未明确": PALE_ORANGE,
        "来源冲突": PALE_RED,
    }[status]


def facts_table(facts: list[dict[str, Any]], refs: dict[str, dict[str, Any]], styles: dict[str, ParagraphStyle]) -> Table:
    rows: list[list[Flowable]] = []
    row_backgrounds: list[colors.Color] = []
    for fact in facts:
        value = fact["value"]
        if fact.get("note"):
            value += "\n说明：" + fact["note"]
        rows.append(
            [
                paragraph(fact["label"], styles["fact_label"]),
                paragraph(value, styles["fact_value"]),
                paragraph(fact_source_text(fact, refs), styles["fact_source"]),
            ]
        )
        row_backgrounds.append(status_color(fact["status"]))
    table = Table(rows, colWidths=[35 * mm, 91 * mm, CONTENT_WIDTH - 126 * mm], hAlign="LEFT")
    style_commands: list[tuple[Any, ...]] = [
        ("GRID", (0, 0), (-1, -1), 0.35, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    for row_index, background in enumerate(row_backgrounds):
        style_commands.append(("BACKGROUND", (2, row_index), (2, row_index), background))
    table.setStyle(TableStyle(style_commands))
    return table


def bullet_story(items: list[dict[str, Any]], refs: dict[str, dict[str, Any]], styles: dict[str, ParagraphStyle]) -> list[Flowable]:
    result: list[Flowable] = []
    for item in items:
        source = fact_source_text(item, refs)
        text = f"• {item['value']}  [{source}]"
        if item.get("note"):
            text += f"\n  {item['note']}"
        result.append(paragraph(text, styles["body"]))
    return result


def callout(title: str, facts: list[dict[str, Any]], refs: dict[str, dict[str, Any]], styles: dict[str, ParagraphStyle], background: colors.Color, border: colors.Color) -> Table:
    cells: list[Flowable] = [paragraph(title, styles["h3"])]
    for fact in facts:
        label = fact.get("label", "事项")
        text = f"{label}：{fact['value']}\n{fact_source_text(fact, refs)}"
        if fact.get("note"):
            text += "\n" + fact["note"]
        cells.append(paragraph(text, styles["body"]))
    table = Table([[cells]], colWidths=[CONTENT_WIDTH])
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), background), ("BOX", (0, 0), (-1, -1), 0.7, border), ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    return table


def render_brief(record: dict[str, Any], path: Path, font_name: str, styles: dict[str, ParagraphStyle]) -> None:
    metadata = record["metadata"]
    refs = reference_map(record)
    brief = record["brief"]
    audit = record["audit"]
    story: list[Flowable] = [
        Spacer(1, 24 * mm),
        paragraph("VERIFIED COMPETITION BRIEF", styles["cover_kicker"]),
        paragraph(metadata["competition_name"], styles["cover_title"]),
        paragraph("赛事信息卡", styles["cover_subtitle"]),
        HRFlowable(width="34%", thickness=2, color=CYAN, spaceBefore=2, spaceAfter=18, hAlign="CENTER"),
        paragraph(brief["summary"], styles["quote"]),
        Spacer(1, 12),
        paragraph(f"核验时间：{metadata['captured_at']}", styles["cover_note"]),
        paragraph("来源状态：正文明确 / 官网补充 / 上下文推断 / 未明确 / 来源冲突", styles["cover_note"]),
        PageBreak(),
        paragraph("快速结论", styles["h1"]),
        facts_table(brief["quick_facts"], refs, styles),
        Spacer(1, 10),
    ]

    if audit.get("unresolved_fields"):
        story.extend([callout("待确认事项", audit["unresolved_fields"], refs, styles, PALE_ORANGE, ORANGE), Spacer(1, 9)])
    if audit.get("conflicts"):
        story.extend([callout("来源冲突", audit["conflicts"], refs, styles, PALE_RED, RED), Spacer(1, 9)])

    for section in brief["sections"]:
        story.append(paragraph(section["title"], styles["h1"]))
        if section["kind"] == "facts":
            story.append(facts_table(section["items"], refs, styles))
        elif section["kind"] == "bullets":
            story.extend(bullet_story(section["items"], refs, styles))
        else:
            story.append(generic_table(section["columns"], section["rows"], styles, section.get("col_widths")))
        story.append(Spacer(1, 8))

    story.append(Spacer(1, 8))
    story.append(paragraph("完整性审计", styles["h1"]))
    coverage = audit["coverage"]
    audit_rows = [
        ["原文块总数", str(len(record["source_blocks"]))],
        ["已映射赛事相关块", str(len(set(coverage["mapped_source_blocks"])))],
        ["未解决赛事相关块", str(len(set(coverage["unresolved_source_blocks"])))],
        ["缺失图片", str(len(audit.get("missing_images", [])))],
        ["待确认字段", str(len(audit.get("unresolved_fields", [])))],
        ["来源冲突", str(len(audit.get("conflicts", [])))],
    ]
    story.append(generic_table(["检查项", "结果"], audit_rows, styles, [0.55, 0.45]))
    story.append(Spacer(1, 8))
    if audit.get("missing_images"):
        story.append(paragraph("缺失图片块：" + "、".join(audit["missing_images"]), styles["body"]))
    if coverage.get("unresolved_source_blocks"):
        story.append(paragraph("未解决原文块：" + "、".join(coverage["unresolved_source_blocks"]), styles["body"]))

    story.append(paragraph("来源附录", styles["h1"]))
    for ref in record["references"]:
        label = f"{ref['label']}｜{ref['type']}｜核验 {ref['checked_at']}"
        story.append(link_paragraph(label, ref.get("url", ""), styles["h3"]))
        if ref.get("url"):
            story.append(link_paragraph(ref["url"], ref["url"], styles["link"]))
        story.append(Spacer(1, 4))

    doc = make_doc(path, metadata["competition_name"], font_name, "赛事信息卡")
    doc.build(story, onFirstPage=draw_first_page, onLaterPages=draw_later_page)


def safe_stem(stem: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "-", stem).strip().strip(".")
    cleaned = re.sub(r"\s+", "", cleaned)
    if not cleaned:
        fail("metadata.filename_stem 清理后为空")
    return cleaned


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成赛事原文归档和赛事信息卡 PDF")
    parser.add_argument("--record", required=True, help="规范化 JSON 记录路径")
    parser.add_argument("--out-dir", required=True, help="最终 PDF 输出目录")
    parser.add_argument("--validate-only", action="store_true", help="只验证记录，不生成 PDF")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    record_path = Path(args.record).expanduser().resolve()
    if not record_path.is_file():
        print(f"记录文件不存在: {record_path}", file=sys.stderr)
        return 2
    try:
        with record_path.open("r", encoding="utf-8") as handle:
            record = validate_record(json.load(handle))
        print("记录验证通过")
        if args.validate_only:
            return 0
        out_dir = Path(args.out_dir).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        font_name, font_source = find_font()
        styles = build_styles(font_name)
        stem = safe_stem(record["metadata"]["filename_stem"])
        archive_path = out_dir / f"{stem}-原文归档.pdf"
        brief_path = out_dir / f"{stem}-赛事信息卡.pdf"
        render_archive(record, archive_path, font_name, styles)
        render_brief(record, brief_path, font_name, styles)
        print(f"字体: {font_source}")
        print(f"已生成: {archive_path}")
        print(f"已生成: {brief_path}")
        return 0
    except (ValueError, json.JSONDecodeError, OSError) as exc:
        print(f"失败: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
