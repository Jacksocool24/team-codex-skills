"""Validate local Amazon listing image folders before URL upload.

This script only inspects local files. It does not upload images or write an
XLSM file; the caller must pass its validated manifest to the workbench image
uploader and verify the returned public HTTPS URLs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import warnings
from pathlib import Path


NUMBER_RE = re.compile(r'^(?P<number>\d{1,2})(?:[-_. ]|$)')
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png'}
MIN_LONGEST_SIDE = 500
MAX_SIDE = 10_000
MAX_PIXELS = 40_000_000
MAX_FILE_BYTES = 10 * 1024 * 1024


def _sequence(path: Path):
    match = NUMBER_RE.match(path.stem)
    return int(match.group('number')) if match else None


def _inspect(path: Path):
    result = {
        'file': str(path),
        'name': path.name,
        'sequence': _sequence(path),
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'errors': [],
        'warnings': [],
    }
    if path.suffix.casefold() not in IMAGE_EXTENSIONS:
        result['errors'].append('unsupported_extension')
        return result
    if path.stat().st_size > MAX_FILE_BYTES:
        result['errors'].append('file_over_10_mb')
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        raise SystemExit('Local image validation requires Pillow.') from exc
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(path) as image:
                if image.format not in {'JPEG', 'PNG'}:
                    result['errors'].append('unsupported_image_format')
                if getattr(image, 'n_frames', 1) != 1:
                    result['errors'].append('animated_image')
                width, height = image.size
                result.update({'format': image.format, 'width': width, 'height': height,
                               'pixels': width * height})
                if max(width, height) < MIN_LONGEST_SIDE:
                    result['errors'].append('longest_side_under_500_pixels')
                if max(width, height) > MAX_SIDE:
                    result['errors'].append('side_over_10000_pixels')
                if width * height > MAX_PIXELS:
                    result['errors'].append('over_40_million_pixels')
                image.verify()
            with Image.open(path) as image:
                image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError,
            Image.DecompressionBombWarning):
        result['errors'].append('unreadable_or_corrupt')
    return result


def _groups(folder: Path):
    subfolders = sorted(path for path in folder.iterdir() if path.is_dir())
    image_files = [path for path in folder.iterdir() if path.is_file() and path.suffix.casefold() in IMAGE_EXTENSIONS]
    if subfolders and image_files:
        return {'__root__': image_files, **{
            path.name: [item for item in path.iterdir() if item.is_file()]
            for path in subfolders
        }}
    if subfolders:
        return {
            path.name: [item for item in path.iterdir() if item.is_file()]
            for path in subfolders
        }
    return {'__root__': [path for path in folder.iterdir() if path.is_file()]}


def inspect_folder(folder: Path, expected: int, mapping_path: Path | None = None):
    if not folder.is_dir():
        raise ValueError(f'Image folder does not exist: {folder}')
    mapping = {}
    if mapping_path:
        mapping = json.loads(mapping_path.read_text(encoding='utf-8'))
        if not isinstance(mapping, dict):
            raise ValueError('The mapping file must contain a JSON object: {"folder": "SKU"}.')

    groups = _groups(folder)
    manifest = []
    for group_name, paths in groups.items():
        records = [_inspect(path) for path in sorted(paths, key=lambda item: (_sequence(item) is None, _sequence(item) or 999, item.name.casefold()))]
        records = [record for record in records if Path(record['file']).suffix.casefold() in IMAGE_EXTENSIONS]
        sequence_values = [record['sequence'] for record in records]
        errors = []
        if len(records) != expected:
            errors.append(f'expected_{expected}_images_found_{len(records)}')
        if any(value is None for value in sequence_values):
            errors.append('every_image_needs_numeric_prefix')
        expected_numbers = list(range(1, expected + 1))
        if sorted(value for value in sequence_values if value is not None) != expected_numbers:
            errors.append(f'expected_sequence_01_to_{expected:02d}')
        seen_hashes = set()
        for record in records:
            if record['sha256'] in seen_hashes:
                errors.append('duplicate_file_content_in_group')
            seen_hashes.add(record['sha256'])
            errors.extend(record['errors'])
        sku = mapping.get(group_name)
        if sku is None and group_name != '__root__':
            sku = group_name
        manifest.append({
            'group': group_name,
            'sku': sku,
            'valid': not errors,
            'errors': sorted(set(errors)),
            'warnings': sorted({warning for record in records for warning in record['warnings']}),
            'images': records,
        })

    assigned = [item['sku'] for item in manifest if item.get('sku')]
    duplicate_skus = sorted({sku for sku in assigned if assigned.count(sku) > 1})
    if duplicate_skus:
        for item in manifest:
            if item.get('sku') in duplicate_skus:
                item['valid'] = False
                item['errors'].append('duplicate_sku_mapping')
                item['errors'] = sorted(set(item['errors']))
    return {
        'folder': str(folder.resolve()),
        'expected_images_per_group': expected,
        'group_count': len(manifest),
        'valid': all(item['valid'] for item in manifest),
        'duplicate_skus': duplicate_skus,
        'groups': manifest,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('--expected', type=int, default=8)
    parser.add_argument('--mapping', type=Path, help='JSON object mapping subfolder names to SKUs')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.expected < 1:
        parser.error('--expected must be positive')
    result = inspect_folder(args.folder, args.expected, args.mapping)
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(payload, encoding='utf-8')
    else:
        print(payload)
    raise SystemExit(0 if result['valid'] else 2)


if __name__ == '__main__':
    main()
