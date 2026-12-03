"""Inspect an Amazon XLSM template without changing it."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import urllib.parse
import zipfile
from pathlib import Path

import openpyxl


def read_settings(sheet):
    raw = ''.join(str(cell.value).split('=', 1)[1] for cell in sheet[1]
                  if cell.value and str(cell.value).startswith('settings'))
    parsed = urllib.parse.parse_qs(raw)
    output = {key: values[0] if len(values) == 1 else values for key, values in parsed.items()
              if key != 'attributeSettings'}
    encoded = parsed.get('attributeSettings', [''])[0]
    if encoded:
        try:
            attributes = json.loads(base64.b64decode(encoded))
            output['attribute_count'] = len(attributes)
            output['attribute_mappings'] = attributes
        except (ValueError, json.JSONDecodeError):
            output['attributeSettings_invalid'] = True
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('template', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    source = args.template.resolve(strict=True)
    book = openpyxl.load_workbook(source, read_only=False, data_only=False, keep_links=True)
    sheet = book['Template']
    headers = {cell.column_letter: cell.value for cell in sheet[5] if cell.value}
    validations = []
    for validation in sheet.data_validations.dataValidation:
        validations.append({'type': validation.type, 'formula1': validation.formula1,
                            'show_error': bool(validation.showErrorMessage), 'sqref': str(validation.sqref)})
    with zipfile.ZipFile(source) as archive:
        package_ok = archive.testzip() is None
        parts = archive.namelist()
    result = {
        'template': str(source),
        'sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
        'workbook_sheets': book.sheetnames,
        'hidden_sheets': [name for name in book.sheetnames if book[name].sheet_state != 'visible'],
        'template_dimensions': [sheet.max_row, sheet.max_column],
        'headers': headers,
        'settings': read_settings(sheet),
        'validations': validations,
        'validation_count': len(validations),
        'zip_parts': len(parts),
        'zip_valid': package_ok,
    }
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(payload, encoding='utf-8')
    else:
        print(payload)


if __name__ == '__main__':
    main()
