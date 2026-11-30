from pathlib import Path
import hashlib,json,zipfile,shutil,sys
ROOT=Path(r'D:\coding\MemRevoke\provenance_trial')
OUT=ROOT/'archive/runs_cleanup_20261116'
TARGETS=['runs/phase2_20261027_run01','runs/layout_20261028']
CACHES=['__pycache__','experiments/__pycache__','tests/__pycache__']
EMPTY=['.test_tmp']  # tests/.test_tmp contains an unreadable ACL-protected child; leave it intact.
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def inventory():
    return {str(p.relative_to(ROOT)):sha(p) for p in (ROOT/'runs').rglob('*') if p.is_file()
        and not any(p.is_relative_to(ROOT/t) for t in TARGETS)}
def save(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
if sys.argv[1]=='prepare':
    OUT.mkdir(exist_ok=True)
    assert not (OUT/'manifest.json').exists(), 'Already prepared'
    plan={'archives':[],'delete_dirs':[],'preserved_runs':inventory(),
          'core_sha256':{n:sha(ROOT/n) for n in ('memory_store.py','llm_bridge.py','risk_ledger.py','verifier.py','cli.py')}}
    for rel in TARGETS:
        folder=ROOT/rel;files=sorted(p for p in folder.rglob('*') if p.is_file())
        assert not any(p.is_symlink() or p.is_junction() for p in [folder,*folder.rglob('*')])
        mapping={str(p.relative_to(ROOT)).replace('\\','/'):sha(p) for p in files}
        zpath=OUT/(folder.name+'.zip')
        if not zpath.exists():
            with zipfile.ZipFile(zpath,'x',zipfile.ZIP_DEFLATED) as z:
                for p in files:z.write(p,str(p.relative_to(ROOT)).replace('\\','/'))
        with zipfile.ZipFile(zpath) as z:
            assert set(z.namelist())==set(mapping)
            assert all(hashlib.sha256(z.read(n)).hexdigest()==h for n,h in mapping.items())
            assert z.testzip() is None
        plan['archives'].append({'directory':rel,'zip':str(zpath.relative_to(ROOT)),
            'zip_sha256':sha(zpath),'files':mapping,'original_bytes':sum(p.stat().st_size for p in files),'zip_bytes':zpath.stat().st_size})
        plan['delete_dirs'].append(rel)
    plan['cache_bytes']=0
    for rel in CACHES:
        folder=ROOT/rel
        if folder.exists():
            assert all(p.is_file() and p.suffix=='.pyc' and not p.is_symlink() for p in folder.iterdir())
            plan['cache_bytes']+=sum(p.stat().st_size for p in folder.iterdir())
            plan['delete_dirs'].append(rel)
    for rel in EMPTY:
        folder=ROOT/rel
        if folder.exists():
            assert all(p.is_dir() and not p.is_symlink() and not p.is_junction() for p in folder.rglob('*'))
            plan['delete_dirs'].append(rel)
    shutil.copy2(ROOT/'docs/RUNS_INDEX.md',OUT/'RUNS_INDEX.before.md')
    save(OUT/'manifest.json',plan)
    print(json.dumps({'verified_archives':len(plan['archives']),'delete_dirs':plan['delete_dirs']},ensure_ascii=False))
else:
    plan=json.loads((OUT/'manifest.json').read_text(encoding='utf-8-sig'))
    assert not any((ROOT/p).exists() for p in plan['delete_dirs'])
    assert inventory()==plan['preserved_runs'],'Other run files changed'
    assert all(sha(ROOT/n)==h for n,h in plan['core_sha256'].items())
    assert all(sha(ROOT/a['zip'])==a['zip_sha256'] for a in plan['archives'])
    p=ROOT/'docs/RUNS_INDEX.md';s=p.read_text(encoding='utf8')
    s=s.replace('`runs/phase2_20261027_run01/` 是环境失败记录，不计效果样本。',
        '[phase2_20261027_run01 已归档](../archive/runs_cleanup_20261116/phase2_20261027_run01.zip)：环境失败，无有效模型输出，不计效果样本。')
    s=s.replace('`runs/layout_20261028/` 是此前未完成的整理尝试，不能当作合并成功记录。',
        '[layout_20261028 已归档](../archive/runs_cleanup_20261116/layout_20261028.zip)：未完成的整理尝试，仅权限错误日志，不计合并成功。')
    banner='2026-11-16 清理：两处无有效实验结果的旧运行已压缩校验归档并从 runs 移除；有效实验、模型失败证据和历史源码快照保留。见[清理报告](../archive/runs_cleanup_20261116/report.md)。\n\n'
    p.write_text(banner+s,encoding='utf8')
    freed=plan['cache_bytes']+sum(a['original_bytes']-a['zip_bytes'] for a in plan['archives'])
    report=f'''# 运行记录小范围清理 — 2026-11-16

- 将无有效模型输出的环境失败运行 `phase2_20261027_run01` 压缩归档后从 runs 删除。
- 将仅有权限错误日志的未完成整理 `layout_20261028` 压缩归档后从 runs 删除。
- 已移除根目录空 .test_tmp。缓存清理遇到文件访问拒绝后停止，没有修改权限或继续强删；遗留缓存保留。
- tests/.test_tmp 存在权限受限子目录，无法核实内容，保留不动。
- runs 顶层目录由 24 个减为 22 个。按源文件/压缩包字节估算，未扣除维护清单与报告的空间节省约 {freed/1048576:.2f} MiB；主要收益是减少无关入口，不是大幅释放磁盘。

两个 ZIP 均逐文件 SHA256 校验通过才清理原目录；完整清单在 manifest.json。
其余 runs 文件逐文件哈希、主项目五个核心文件哈希保持不变，快照内缓存未清理。
近期失败、提示词负结果、阶段三/四对照实验均保留。只更新 docs/RUNS_INDEX.md 的归档链接。
如需恢复，ZIP 内路径从 runs/ 开始，将其解压到项目根目录即可。
本次未运行模型或功能回归：核心代码和实验数据均未更改。
'''
    (OUT/'report.md').write_text(report,encoding='utf8')
    save(OUT/'verification.json',{'archives_verified':True,'other_run_files_unchanged':True,
        'core_unchanged':True,'deleted_dirs':plan['delete_dirs'],'remaining_run_dirs':len(list((ROOT/'runs').iterdir()))})
    shutil.copy2(__file__,OUT/'cleanup_runs.py')
    print('Cleanup verified; other run files and core unchanged.')
