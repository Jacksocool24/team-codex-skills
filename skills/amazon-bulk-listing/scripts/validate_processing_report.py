"""Summarize an Amazon flat-file processing report by SKU.

Amazon may return either a delimited text processing report or an XLSM
processing-summary workbook. The workbook keeps row-level results in the
Template sheet and the human-readable error table in Feed Processing Summary.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path


REVIEW_CODES = {
    '100521': 'Amazon accepted the listing and is reviewing it; allow up to 48 hours.',
}


def decode(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ('utf-8-sig', 'utf-16', 'cp1252'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', errors='replace')


def _clean(value) -> str:
    return str(value or '').strip()


def _classify(status, code, message, attribute_errors=0) -> str:
    """Classify a row without treating SUCCESS (OTHER ERROR) as rejection."""
    status_text = _clean(status)
    code_text = _clean(code)
    message_text = _clean(message)
    if code_text in REVIEW_CODES or 'allow up to 48 hours' in message_text.casefold():
        return 'review'
    if 'success' in status_text.casefold():
        if attribute_errors or 'other error' in status_text.casefold():
            return 'success_with_notes'
        return 'success'
    combined = (status_text + ' ' + message_text).casefold()
    if any(word in combined for word in ('error', 'fail', 'unsuccessful', '错误', '失败')):
        return 'error'
    if any(word in combined for word in ('warn', 'warning', '警告')):
        return 'warning'
    return 'unknown'


def _parse_delimited(path: Path):
    text = decode(path)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters='\t,;')
    except csv.Error:
        dialect = csv.excel_tab
    rows = list(csv.DictReader(io.StringIO(text, newline=''), dialect=dialect))
    normalized = []
    for row in rows:
        lower = {_clean(key).casefold(): _clean(value) for key, value in row.items()}
        sku = lower.get('sku') or lower.get('商户sku') or lower.get('merchant sku') or ''
        status = (lower.get('处理状态') or lower.get('processing status') or lower.get('processing_status')
                  or lower.get('status') or lower.get('result') or '')
        code = (lower.get('错误代码') or lower.get('error code') or lower.get('error_code')
                or lower.get('code') or '')
        message = (lower.get('错误描述') or lower.get('错误信息') or lower.get('error description')
                   or lower.get('error message') or lower.get('error_message') or lower.get('message') or '')
        normalized.append({
            'sku': sku,
            'status': status,
            'code': code,
            'message': message,
            'classification': _classify(status, code, message),
            'raw': row,
        })
    return normalized, {}


def _parse_xlsm(path: Path):
    try:
        import openpyxl
    except ImportError as exc:
        raise SystemExit('XLSM processing reports require openpyxl.') from exc

    book = openpyxl.load_workbook(path, read_only=True, data_only=False, keep_links=True)
    if 'Template' not in book.sheetnames:
        raise ValueError('The XLSM file does not contain a Template sheet.')

    summary = {}
    if 'Feed Processing Summary' in book.sheetnames:
        summary_sheet = book['Feed Processing Summary']
        for row in summary_sheet.iter_rows(min_row=1, max_row=8, values_only=True):
            values = list(row)
            label = _clean(values[1] if len(values) > 1 else '')
            if label and len(values) > 4 and values[4] not in (None, ''):
                summary[label] = values[4]

    sheet = book['Template']
    header = [_clean(cell.value).casefold() for cell in next(sheet.iter_rows(min_row=4, max_row=4))]
    attribute_header = [_clean(cell.value).casefold() for cell in next(sheet.iter_rows(min_row=5, max_row=5))]

    def find_column(name, fallback):
        name = name.casefold()
        for index, value in enumerate(header):
            if value == name:
                return index
        for index, value in enumerate(attribute_header):
            if value == name:
                return index
        return fallback

    status_col = find_column('submission status', 0)
    attr_error_col = find_column('number of attributes with errors', 1)
    sku_col = find_column('sku', 3)
    normalized = []
    for row in sheet.iter_rows(min_row=7, values_only=True):
        values = list(row)
        sku = _clean(values[sku_col] if sku_col < len(values) else '')
        status = _clean(values[status_col] if status_col < len(values) else '')
        raw_errors = values[attr_error_col] if attr_error_col < len(values) else 0
        try:
            attribute_errors = int(raw_errors or 0)
        except (TypeError, ValueError):
            attribute_errors = 0
        if not sku or sku == 'ABC123':
            continue
        normalized.append({
            'sku': sku,
            'status': status,
            'code': '',
            'message': '',
            'attribute_errors': attribute_errors,
            'classification': _classify(status, '', '', attribute_errors),
            'raw': {
                'submission_status': status,
                'number_of_attributes_with_errors': raw_errors,
            },
        })

    # Merge codes and messages from the summary table onto the Template rows.
    if 'Feed Processing Summary' in book.sheetnames:
        by_sku = {row['sku']: row for row in normalized if row['sku']}
        summary_sheet = book['Feed Processing Summary']
        for row in summary_sheet.iter_rows(min_row=18, values_only=True):
            values = list(row)
            code = _clean(values[2] if len(values) > 2 else '')
            category = _clean(values[3] if len(values) > 3 else '')
            message = _clean(values[5] if len(values) > 5 else '')
            impacted = _clean(values[6] if len(values) > 6 else '')
            sku = _clean(values[7] if len(values) > 7 else '')
            if not sku:
                continue
            item = by_sku.get(sku)
            if item is None:
                item = {'sku': sku, 'status': '', 'attribute_errors': 0, 'raw': {}}
                normalized.append(item)
                by_sku[sku] = item
            item.update({
                'code': code,
                'category': category,
                'message': message,
                'impacted_cell': impacted,
                'classification': _classify(item.get('status', ''), code, message,
                                            item.get('attribute_errors', 0)),
            })
    return normalized, summary


def parse_report(path: Path):
    if path.suffix.casefold() in {'.xlsm', '.xlsx', '.xltm', '.xltx'}:
        return _parse_xlsm(path), 'workbook'
    return _parse_delimited(path), 'delimited'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('report', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()

    (normalized, summary), report_format = parse_report(args.report)
    success = [row for row in normalized if row.get('classification') == 'success']
    notes = [row for row in normalized if row.get('classification') == 'success_with_notes']
    reviews = [row for row in normalized if row.get('classification') == 'review']
    errors = [row for row in normalized if row.get('classification') == 'error']
    warnings = [row for row in normalized if row.get('classification') == 'warning']
    result = {
        'report': str(args.report.resolve()),
        'format': report_format,
        'rows': len(normalized),
        'success_count': len(success),
        'success_with_notes_count': len(notes),
        'review_count': len(reviews),
        'warning_count': len(warnings),
        'error_count': len(errors),
        'summary': summary,
        'review_code_definitions': REVIEW_CODES,
        'errors': errors,
        'reviews': reviews,
        'warnings': warnings,
        'rows_by_sku': {row['sku']: row for row in normalized if row.get('sku')},
    }
    payload = json.dumps(result, ensure_ascii=False, indent=2, default=str)
    if args.output:
        args.output.write_text(payload, encoding='utf-8')
    else:
        print(payload)


if __name__ == '__main__':
    main()
