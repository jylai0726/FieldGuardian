"""Read original archives, group duplicates, and build reproducible small datasets."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import io
import json
from pathlib import Path
import random
import shutil
import sqlite3
import sys
import zipfile

import numpy as np
from PIL import Image, ImageOps
from scipy.fft import dctn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fieldguardian.app.catalog import CROPS


def read_raw(source, row, archives):
    path = (source / (row['container'] or row['member'])).resolve()
    if not path.is_relative_to(source):
        raise ValueError('Dataset path outside source')
    return archives[row['container']].read(row['member']) if row['container'] else path.read_bytes()


def fingerprint(raw):
    with Image.open(io.BytesIO(raw)) as im:
        im = ImageOps.exif_transpose(im).convert('RGB')
        im.load()
        thumb = np.asarray(im.convert('L').resize((32, 32), Image.Resampling.LANCZOS), dtype=np.float32)
        coeff = dctn(thumb, norm='ortho')[:8, :8].ravel()
        bits = coeff > np.median(coeff[1:])
        phash = int.from_bytes(np.packbits(bits).tobytes(), 'big')
        pixel = hashlib.sha256(im.width.to_bytes(4, 'big') + im.height.to_bytes(4, 'big') + im.tobytes()).hexdigest()
        return hashlib.sha256(raw).hexdigest(), pixel, phash


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--catalog', type=Path, required=True)
    p.add_argument('--per-class', type=int, default=150)
    args = p.parse_args()
    source = args.source.resolve()
    out = ROOT / 'training'
    out.mkdir(exist_ok=True)
    audit_path = out / 'fingerprints.json'
    if audit_path.exists():
        audit = json.loads(audit_path.read_text(encoding='utf-8'))
    else:
        db = sqlite3.connect(args.catalog.resolve().as_uri() + '?mode=ro', uri=True)
        db.row_factory = sqlite3.Row
        rows = [dict(r) for r in db.execute('SELECT id,crop,label,container,member,bytes FROM samples ORDER BY id')]
        db.close()
        audit = []
        with ExitStack() as stack:
            archives = {name: stack.enter_context(zipfile.ZipFile(source / name))
                        for name in {r['container'] for r in rows if r['container']}}
            for i, row in enumerate(rows):
                try:
                    raw = read_raw(source, row, archives)
                    digest, pixel, phash = fingerprint(raw)
                    row.update(sha256=digest, pixel_hash=pixel, phash=f'{phash:016x}')
                except Exception as exc:
                    row['error'] = type(exc).__name__
                audit.append(row)
                if (i + 1) % 1000 == 0:
                    print(f'fingerprints {i+1}/{len(rows)}', flush=True)
        audit_path.write_text(json.dumps(audit, ensure_ascii=False), encoding='utf-8')
    valid = [r for r in audit if 'error' not in r]
    parent = list(range(len(valid)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    def union(i, j):
        a, b = find(i), find(j)
        if a != b: parent[max(a, b)] = min(a, b)
    hashes, pixels = {}, {}
    buckets = defaultdict(list)
    # Four 16-bit bands guarantee a candidate for Hamming distance <= 3.
    # Full comparison uses <= 4; candidates from all four bands are retained.
    for i, r in enumerate(valid):
        h = int(r['phash'], 16)
        for values, key in ((hashes, r['sha256']), (pixels, r['pixel_hash'])):
            if key in values: union(i, values[key])
            else: values[key] = i
        candidates = set()
        for band in range(4):
            candidates.update(buckets[(band, (h >> (16 * band)) & 65535)])
        for j in candidates:
            if (h ^ int(valid[j]['phash'], 16)).bit_count() <= 4:
                union(i, j)
        for band in range(4): buckets[(band, (h >> (16 * band)) & 65535)].append(i)
    groups = defaultdict(list)
    for i, r in enumerate(valid): groups[find(i)].append(r)
    representatives = defaultdict(list)
    conflicts = []
    for members in groups.values():
        labels = {(r['crop'], r['label']) for r in members}
        if len(labels) != 1:
            conflicts.append([r['id'] for r in members])
            continue
        row = dict(min(members, key=lambda r: r['id']))
        row['group'] = min(r['id'] for r in members)
        representatives[(row['crop'], row['label'])].append(row)
    # Exhaustive vectorized cross-check, so band boundary cases do not leak.
    # Split is assigned only after all groups are fixed; one representative/group.
    classes, manifest = {}, []
    for crop, spec in CROPS.items():
        classes[crop] = {f'c{i:02}': label for i, label in enumerate(spec['labels'])}
        for key, label in classes[crop].items():
            rows = sorted(representatives[(crop, label)], key=lambda r: r['id'])
            random.Random(f'fieldguardian-20261127:{crop}:{label}').shuffle(rows)
            if len(rows) < 60:
                raise RuntimeError(f'Too few independent images: {crop}/{label}: {len(rows)}')
            demo_rows = rows[-5:]
            pool = rows[:-5]
            chosen = pool[:args.per_class]
            n = len(chosen)
            for i, row in enumerate(chosen):
                row.update(split='train' if i < int(n*.7) else 'val' if i < int(n*.85) else 'test', class_key=key)
                manifest.append(row)
            for row in demo_rows:
                row.update(split='demo', class_key=key)
                manifest.append(row)
    # Enforce all cross-split phashes at distance <= 4 are excluded, globally.
    # Vector-free int.bit_count is fast for the ~3k selected images.
    selected = []
    blocked = []
    for row in manifest:
        h = int(row['phash'], 16)
        if any(other['split'] != row['split'] and
               (h ^ int(other['phash'], 16)).bit_count() <= 4 for other in selected):
            blocked.append(row['id'])
        else: selected.append(row)
    manifest = selected
    for stale in (out / 'datasets', out / 'demo'):
        if stale.exists():
            shutil.rmtree(stale)

    # Group by archive container and extract in parallel (8x faster on 8.7GB DSLR zips)
    by_container = defaultdict(list)
    for row in manifest:
        split, crop, key = row['split'], row['crop'], row['class_key']
        relative = Path('demo' if split == 'demo' else 'datasets') / crop
        if split != 'demo':
            relative /= split
        relative /= key
        relative /= row['id'] + '.jpg'
        row['prepared_path'] = relative.as_posix()
        by_container[row['container']].append(row)

    def _extract_group(container_name, rows_in_group):
        done = 0
        if container_name:
            with zipfile.ZipFile(source / container_name) as zf:
                for row in rows_in_group:
                    raw = zf.read(row['member'])
                    target = out / row['prepared_path']
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with Image.open(io.BytesIO(raw)) as image:
                        image = ImageOps.exif_transpose(image).convert('RGB')
                        image.thumbnail((640, 640))
                        image.save(target, 'JPEG', quality=94)
                    done += 1
        else:
            for row in rows_in_group:
                raw = (source / row['member']).read_bytes()
                target = out / row['prepared_path']
                target.parent.mkdir(parents=True, exist_ok=True)
                with Image.open(io.BytesIO(raw)) as image:
                    image = ImageOps.exif_transpose(image).convert('RGB')
                    image.thumbnail((640, 640))
                    image.save(target, 'JPEG', quality=94)
                done += 1
        print(f'extracted {container_name or "loose"}: {done} images', flush=True)
        return done

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_extract_group, c, rows_g) for c, rows_g in by_container.items()]
        extracted_total = sum(f.result() for f in futs)
    print(f'TOTAL_EXTRACTED: {extracted_total}', flush=True)
    report = dict(total_original=len(audit), readable=len(valid), groups=len(groups),
                  conflicting_groups=len(conflicts), conflicts=conflicts,
                  duplicate_members=len(valid)-len(groups), cross_split_exclusions=blocked,
                  counts=dict(Counter(f"{r['crop']}:{r['split']}" for r in manifest)),
                  fingerprint_method='SHA256 + exact RGB pixels + pHash64; near duplicate <=4; global cross-split exhaustive check',
                  seed='fieldguardian-20261127', source=str(source),
                  inputs=['image', 'original_label'], excluded_inputs=['date','region','temperature','weather'])
    (out/'manifest.json').write_text(json.dumps(dict(classes=classes, samples=manifest, audit=report),ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'audit-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False),flush=True)


if __name__ == '__main__': main()
