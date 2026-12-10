"""Verify the release inventory; excludes runtime-created files."""
from pathlib import Path
import hashlib,json,sys
ROOT=Path(__file__).resolve().parents[1]
index=json.loads((ROOT/'delivery-manifest.json').read_text(encoding='utf-8'))
errors=[]
for item in index['files']:
    p=ROOT/item['path'];digest=hashlib.sha256()
    if not p.is_file():errors.append(item['path']+': missing');continue
    with p.open('rb') as stream:
        for chunk in iter(lambda:stream.read(4*1024*1024),b''):digest.update(chunk)
    if digest.hexdigest()!=item['sha256']:errors.append(item['path']+': changed')
print(json.dumps({'passed':not errors,'checked':len(index['files']),'errors':errors},ensure_ascii=False))
sys.exit(bool(errors))
