"""Use the installed workbench's shared implementation; no duplicate business logic."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--workspace', type=Path, default=Path('D:/ChatGPT/AMZ'))
    args, remaining = parser.parse_known_args()
    workspace = args.workspace.resolve()
    if not (workspace / 'spapi_app' / 'listing_copy_cli.py').is_file():
        print('找不到工作台文案服务，请用 --workspace 指定 AMZ 目录。', file=sys.stderr)
        return 1
    sys.path.insert(0, str(workspace))
    from spapi_app.listing_copy_cli import main as run
    return run(remaining)


if __name__ == '__main__':
    raise SystemExit(main())
