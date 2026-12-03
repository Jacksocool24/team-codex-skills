"""Map validated Listing Copy results into the current Amazon XLSM template.

The workbook is treated as a package. Only the Template worksheet data cells are
changed; all other XLSM parts, including macros and hidden lookup sheets, are
copied byte-for-byte.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import openpyxl


START_ROW = 8
HEADER_ROW = 5
MAX_TITLE_CHARS = 200
MAX_BULLET_CHARS = 500
MAX_DESCRIPTION_CHARS = 2000
MAX_SEARCH_TERMS_BYTES = 249
XML_NAMESPACE = "http://www.w3.org/XML/1998/namespace"


class MappingError(ValueError):
    """A blocking validation error that must be shown to the operator."""


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _is_non_empty(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    return bool(value)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_copy_items(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MappingError(f"无法读取文案 JSON：{exc}") from exc

    raw_items = payload.get("items") if isinstance(payload, dict) else None
    if raw_items is None:
        raw_items = [payload]
    if not isinstance(raw_items, list) or not raw_items:
        raise MappingError("文案 JSON 必须包含非空 items 数组，或是一个单 SKU 结果对象。")

    items: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_items, 1):
        if not isinstance(raw, dict):
            raise MappingError(f"第 {index} 个文案结果不是对象。")
        target = raw.get("target") if isinstance(raw.get("target"), dict) else {}
        sku = _text(raw.get("sku") or target.get("sku") or target.get("contribution_sku"))
        content = raw.get("content")
        if content is None and isinstance(raw.get("copy"), dict):
            content = raw["copy"]
        if content is None:
            content = raw
        if not isinstance(content, dict):
            raise MappingError(f"SKU {sku or index} 缺少 content 文案对象。")
        if not sku:
            raise MappingError(f"第 {index} 个文案结果缺少 SKU。")
        items.append({
            "sku": sku,
            "content": content,
            "evidence": raw.get("evidence", []),
            "keyword_plan": raw.get("keyword_plan", []),
            "missing_facts": raw.get("missing_facts", []),
            "advisories": raw.get("advisories", []),
            "notes_zh": raw.get("notes_zh", ""),
        })
    return items


def _headers(sheet) -> dict[str, str]:
    return {
        cell.column_letter: _text(cell.value)
        for cell in sheet[HEADER_ROW]
        if _text(cell.value)
    }


def _find_column(headers: dict[str, str], predicate, label: str) -> str:
    matches = [column for column, header in headers.items() if predicate(header)]
    if len(matches) != 1:
        raise MappingError(
            f"当前模板无法唯一定位 {label} 字段：匹配到 {matches or '0 个'}。"
        )
    return matches[0]


def _locate_copy_columns(headers: dict[str, str]) -> dict[str, str | dict[int, str]]:
    columns: dict[str, str | dict[int, str]] = {}
    columns["sku"] = _find_column(
        headers, lambda value: value.startswith("contribution_sku") and value.endswith(".value"), "SKU"
    )
    columns["title"] = _find_column(
        headers, lambda value: value.startswith("item_name[") and value.endswith(".value"), "标题 item_name"
    )
    columns["description"] = _find_column(
        headers, lambda value: value.startswith("product_description[") and value.endswith(".value"), "描述 product_description"
    )
    columns["search_terms"] = _find_column(
        headers, lambda value: value.startswith("generic_keyword[") and value.endswith(".value"), "后台搜索词 generic_keyword"
    )
    bullets: dict[int, str] = {}
    pattern = re.compile(r"^bullet_point\[.*\]#(\d+)\.value$")
    for column, header in headers.items():
        match = pattern.match(header)
        if match:
            bullets[int(match.group(1))] = column
    if set(bullets) != {1, 2, 3, 4, 5}:
        raise MappingError(f"当前模板必须提供 bullet_point #1 至 #5，实际为 {sorted(bullets)}。")
    columns["bullets"] = bullets
    return columns


def _template_rows(sheet, sku_column: str) -> dict[str, int]:
    rows: dict[str, int] = {}
    for row_number in range(START_ROW, sheet.max_row + 1):
        sku = _text(sheet[f"{sku_column}{row_number}"].value)
        if not sku:
            continue
        if sku in rows:
            raise MappingError(f"模板中 SKU 重复：{sku}（第 {rows[sku]} 行和第 {row_number} 行）。")
        rows[sku] = row_number
    if not rows:
        raise MappingError(f"模板从第 {START_ROW} 行开始没有可定位的 SKU 数据行。请先生成批量商品行。")
    return rows


def _validate_content(item: dict[str, Any]) -> tuple[dict[str, str], dict[str, Any], list[str]]:
    sku = item["sku"]
    content = item["content"]
    blocking: list[str] = []
    missing_facts = item.get("missing_facts")
    if _is_non_empty(missing_facts):
        blocking.append(f"{sku}: missing_facts 非空，不能把未确认事实写入上传表格。")

    title = _text(content.get("title"))
    description = _text(content.get("description"))
    search_terms = _text(content.get("search_terms"))
    bullets_raw = content.get("bullets")
    bullets = [_text(value) for value in bullets_raw] if isinstance(bullets_raw, list) else []
    if not title:
        blocking.append(f"{sku}: title 为空。")
    elif len(title) > MAX_TITLE_CHARS:
        blocking.append(f"{sku}: title 超过 {MAX_TITLE_CHARS} 个字符。")
    if len(bullets) != 5 or any(not value for value in bullets):
        blocking.append(f"{sku}: bullets 必须恰好包含 5 条非空内容。")
    for number, bullet in enumerate(bullets, 1):
        if len(bullet) > MAX_BULLET_CHARS:
            blocking.append(f"{sku}: bullet #{number} 超过 {MAX_BULLET_CHARS} 个字符。")
    if not description:
        blocking.append(f"{sku}: description 为空。")
    elif len(description) > MAX_DESCRIPTION_CHARS:
        blocking.append(f"{sku}: description 超过 {MAX_DESCRIPTION_CHARS} 个字符。")
    if len(search_terms.encode("utf-8")) > MAX_SEARCH_TERMS_BYTES:
        blocking.append(f"{sku}: search_terms 超过 {MAX_SEARCH_TERMS_BYTES} 个 UTF-8 字节。")
    if any("\x00" in value for value in [title, description, search_terms, *bullets]):
        blocking.append(f"{sku}: 文案包含不可写入 XML 的空字符。")

    normalized = {
        "title": title,
        "description": description,
        "search_terms": search_terms,
        "bullets": bullets,
    }
    metrics = {
        "title": {"characters": len(title), "utf8_bytes": len(title.encode("utf-8"))},
        "bullets": [
            {"characters": len(value), "utf8_bytes": len(value.encode("utf-8"))}
            for value in bullets
        ],
        "description": {"characters": len(description), "utf8_bytes": len(description.encode("utf-8"))},
        "search_terms": {
            "characters": len(search_terms),
            "utf8_bytes": len(search_terms.encode("utf-8")),
            "max_utf8_bytes": MAX_SEARCH_TERMS_BYTES,
        },
    }
    return normalized, metrics, blocking


def _column_number(reference: str) -> int:
    return sum((ord(character) - 64) * (26 ** index)
               for index, character in enumerate(reference[::-1]))


def _find_template_part(archive: zipfile.ZipFile) -> str:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    sheets = workbook.find("{*}sheets")
    template = next((sheet for sheet in sheets if sheet.attrib.get("name") == "Template"), None)
    if template is None:
        raise MappingError("XLSM 中没有名为 Template 的工作表。")
    rel_id = template.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
    relations = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    relation = next((item for item in relations if item.attrib.get("Id") == rel_id), None)
    if relation is None:
        raise MappingError("Template 工作表缺少关系定义。")
    target = relation.attrib["Target"].lstrip("/")
    if not target.startswith("xl/"):
        target = "xl/" + target
    return target


def _set_cell_text(row, column: str, value: str) -> None:
    cell = next((child for child in row if child.tag.rsplit("}", 1)[-1] == "c"
                 and re.sub(r"\d+", "", child.attrib.get("r", "")) == column), None)
    if cell is None:
        cell = ET.Element("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c",
                          {"r": f"{column}{row.attrib['r']}"})
        row.append(cell)
    cell.attrib["t"] = "inlineStr"
    for child in list(cell):
        cell.remove(child)
    namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    inline = ET.SubElement(cell, f"{{{namespace}}}is")
    text = ET.SubElement(inline, f"{{{namespace}}}t")
    if value[:1].isspace() or value[-1:].isspace():
        text.set(f"{{{XML_NAMESPACE}}}space", "preserve")
    text.text = value
    cells = [child for child in row if child.tag.rsplit("}", 1)[-1] == "c"]
    others = [child for child in row if child.tag.rsplit("}", 1)[-1] != "c"]
    row[:] = others + sorted(cells, key=lambda child: _column_number(re.sub(r"\d+", "", child.attrib["r"])))


def _replace_template_cells(source: Path, target: Path, updates: dict[int, dict[str, str]]) -> str:
    if source.resolve() == target.resolve():
        raise MappingError("输出 XLSM 必须使用新文件名，不能覆盖原始店铺模板。")
    with zipfile.ZipFile(source) as original:
        if original.testzip() is not None:
            raise MappingError("原始 XLSM ZIP 包已损坏。")
        part = _find_template_part(original)
        raw = original.read(part)
        root = ET.fromstring(raw)
        sheet_data = root.find("{*}sheetData")
        if sheet_data is None:
            raise MappingError("Template 工作表缺少 sheetData。")
        rows = {int(row.attrib["r"]): row for row in sheet_data.findall("{*}row") if "r" in row.attrib}
        for row_number, values in updates.items():
            if row_number not in rows:
                raise MappingError(f"Template 工作表不存在第 {row_number} 行。")
            for column, value in values.items():
                _set_cell_text(rows[row_number], column, value)
        updated = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as output:
            for entry in original.infolist():
                output.writestr(entry, updated if entry.filename == part else original.read(entry.filename))
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(target) as output:
        if output.testzip() is not None:
            raise MappingError("输出 XLSM ZIP 包校验失败。")
        if original.namelist() != output.namelist():
            raise MappingError("输出 XLSM 的 ZIP 部件列表发生变化。")
        changed = [name for name in original.namelist() if original.read(name) != output.read(name)]
        if changed != [part]:
            raise MappingError(f"输出 XLSM 修改了非 Template 部件：{changed}")
    return part


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def build_mapping(source: Path, copy_json: Path) -> tuple[dict[str, Any], dict[int, dict[str, str]]]:
    book = openpyxl.load_workbook(source, read_only=False, data_only=False, keep_links=True)
    if "Template" not in book.sheetnames:
        raise MappingError("XLSM 中没有名为 Template 的工作表。")
    sheet = book["Template"]
    headers = _headers(sheet)
    columns = _locate_copy_columns(headers)
    sku_rows = _template_rows(sheet, columns["sku"])
    items = _load_copy_items(copy_json)
    by_sku: dict[str, dict[str, Any]] = {}
    for item in items:
        if item["sku"] in by_sku:
            raise MappingError(f"文案 JSON 中 SKU 重复：{item['sku']}。")
        by_sku[item["sku"]] = item
    missing_in_template = sorted(set(by_sku) - set(sku_rows))
    missing_copy = sorted(set(sku_rows) - set(by_sku))
    if missing_in_template:
        raise MappingError(f"以下文案 SKU 不存在于当前 XLSM 模板：{', '.join(missing_in_template)}")
    if missing_copy:
        raise MappingError(f"以下模板 SKU 没有对应文案结果：{', '.join(missing_copy)}")

    updates: dict[int, dict[str, str]] = {}
    records: list[dict[str, Any]] = []
    blocking: list[str] = []
    for sku in sku_rows:
        item = by_sku[sku]
        content, metrics, errors = _validate_content(item)
        blocking.extend(errors)
        row_number = sku_rows[sku]
        bullets = columns["bullets"]
        updates[row_number] = {
            columns["title"]: content["title"],
            columns["description"]: content["description"],
            columns["search_terms"]: content["search_terms"],
            **{
                bullets[index]: content["bullets"][index - 1]
                for index in range(1, min(len(content["bullets"]), 5) + 1)
            },
        }
        records.append({
            "sku": sku,
            "row": row_number,
            "metrics": metrics,
            "advisories": item.get("advisories", []),
            "evidence": item.get("evidence", []),
            "keyword_plan": item.get("keyword_plan", []),
            "missing_facts": item.get("missing_facts", []),
            "notes_zh": item.get("notes_zh", ""),
            "mapped_columns": {
                "title": columns["title"],
                "bullets": bullets,
                "description": columns["description"],
                "search_terms": columns["search_terms"],
            },
        })
    report = {
        "schema_version": 1,
        "source_template": str(source),
        "source_template_sha256": _sha256(source),
        "template_sheet": "Template",
        "template_headers": headers,
        "mapping": {
            "sku": columns["sku"],
            "title": columns["title"],
            "bullets": columns["bullets"],
            "description": columns["description"],
            "search_terms": columns["search_terms"],
        },
        "sku_count": len(records),
        "records": records,
        "blocking_errors": blocking,
        "status": "blocked" if blocking else "ready",
        "limits": {
            "title_characters": MAX_TITLE_CHARS,
            "bullet_characters": MAX_BULLET_CHARS,
            "description_characters": MAX_DESCRIPTION_CHARS,
            "search_terms_utf8_bytes": MAX_SEARCH_TERMS_BYTES,
        },
    }
    return report, updates


def main() -> int:
    parser = argparse.ArgumentParser(description="将 Listing 文案结果映射到当前 Amazon XLSM 模板。")
    parser.add_argument("template", type=Path)
    parser.add_argument("copy_json", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--audit-out", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        source = args.template.resolve(strict=True)
        copy_json = args.copy_json.resolve(strict=True)
        report, updates = build_mapping(source, copy_json)
        audit = args.audit_out or args.output.with_name(args.output.stem + "-copy-audit.json")
        report["output_template"] = str(args.output.resolve())
        report["output_written"] = False
        _write_json(audit, report)
        if report["blocking_errors"]:
            print(json.dumps({"status": "blocked", "audit": str(audit), "errors": report["blocking_errors"]}, ensure_ascii=False))
            return 2
        if not args.dry_run:
            part = _replace_template_cells(source, args.output, updates)
            report["output_written"] = True
            report["changed_zip_part"] = part
            _write_json(audit, report)
        print(json.dumps({
            "status": "dry_run" if args.dry_run else "ready",
            "output": str(args.output.resolve()),
            "audit": str(audit.resolve()),
            "sku_count": report["sku_count"],
            "mapped_fields_per_sku": 8,
        }, ensure_ascii=False))
        return 0
    except (MappingError, OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
