import hashlib,json,zipfile
from pathlib import Path
root=Path(__file__).resolve().parent
paths=[p for p in sorted(root.rglob('*')) if p.is_file() and not any(x in ('__pycache__','.test_tmp') for x in p.relative_to(root).parts) and p.name!='artifact_manifest.json']
checks=[{'path':str(p.relative_to(root)),'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths]
(root/'artifact_manifest.json').write_text(json.dumps({'files':checks},ensure_ascii=False,indent=2),encoding='utf-8')
paths.append(root/'artifact_manifest.json')
zip_path=root.parent/'MemRevoke_frozen_validation_20261027.zip'
with zipfile.ZipFile(zip_path,'x',zipfile.ZIP_DEFLATED) as z:
    for p in paths:z.write(p,Path(root.name)/p.relative_to(root))
with zipfile.ZipFile(zip_path) as z:assert z.testzip() is None
print(json.dumps({'path':str(zip_path),'files':len(paths),'bytes':zip_path.stat().st_size,'sha256':hashlib.sha256(zip_path.read_bytes()).hexdigest()},ensure_ascii=False))
