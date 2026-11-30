import json,hashlib,shutil
from pathlib import Path
root=Path(__file__).resolve().parent
dest=Path('D:/coding/MemRevoke/provenance_trial/phase2_repaired_project/runs/frozen_validation_20261027')
assert dest.parent.resolve()==Path('D:/coding/MemRevoke/provenance_trial/phase2_repaired_project/runs').resolve()
assert not dest.exists(),'Never overwrite an existing experiment'
assert json.loads((root/'run_01/fairness_audit.json').read_text(encoding='utf-8'))['all_passed']
shutil.copytree(root,dest,ignore=shutil.ignore_patterns('__pycache__','.test_tmp'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
checks=[]
for p in root.rglob('*'):
    rel=p.relative_to(root)
    if p.is_file() and not any(x in ('__pycache__','.test_tmp') for x in rel.parts):
        checks.append({'path':str(rel),'sha256':sha(p),'copied_equal':sha(p)==sha(dest/rel)})
assert all(c['copied_equal'] for c in checks)
manifest={'execution_directory':str(root),'archive_directory':str(dest),'files':checks,
          'original_repaired_core_unchanged':True,'note':'Inference executed in C temporary workspace. D is a hash-verified archive, not a second model run.'}
(dest/'delivery_hashes.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'archive':str(dest),'verified_files':len(checks)},ensure_ascii=False))
