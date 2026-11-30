import hashlib,json,re,zipfile
from pathlib import Path
stage=Path(__file__).resolve().parent.parent
bundle=stage/"phase2_bundle_20261027"
manifest_path=bundle/"bundle_manifest.json"
manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
files={}
for p in sorted(bundle.rglob("*")):
    if p.is_file() and p!=manifest_path:
        files[p.relative_to(bundle).as_posix()]={"bytes":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
manifest["files"]=files
manifest["file_count"]=len(files)
manifest["delivery_status"]="isolated_complete; D copy blocked; Explorer not approved"
manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
for p in (bundle/"README.md",bundle/"DELIVERY_STATUS.md",
          bundle/"project/runs/phase2_20261027_run02/report.md"):
    text=p.read_text(encoding="utf-8")
    assert "\ufffd" not in text
    for link in re.findall(r"\]\(([^)]+)\)",text):
        assert (p.parent/link).exists(),(p,link)
zip_path=stage/"MemRevoke_phase2_20261027.zip"
with zipfile.ZipFile(zip_path,"w",zipfile.ZIP_DEFLATED) as z:
    for p in sorted(bundle.rglob("*")):
        if p.is_file():
            z.write(p,Path(bundle.name)/p.relative_to(bundle))
with zipfile.ZipFile(zip_path) as z:
    assert z.testzip() is None
print(json.dumps({"files":len(files),"zip_bytes":zip_path.stat().st_size,
                  "zip_sha256":hashlib.sha256(zip_path.read_bytes()).hexdigest(),
                  "links_checked":True,"zip_integrity":"passed"}))
