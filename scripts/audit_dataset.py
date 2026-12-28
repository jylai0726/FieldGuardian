"""Offline, read-only scan of dataset images; properties go into a separate index."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fieldguardian.app.image_audit import build_image_audit

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, default=ROOT/'datasets'/'original')
    parser.add_argument('--catalog', type=Path, default=ROOT/'datasets'/'metadata'/'catalog.sqlite3')
    args = parser.parse_args()
    print(json.dumps(build_image_audit(args.source, args.catalog), ensure_ascii=True, indent=2))
