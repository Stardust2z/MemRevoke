"""Shared experiment utilities. No scoring labels are read during inference."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import hashlib
import json
import time
import uuid
from datetime import datetime, timezone
from llm_bridge import ModelClient, TaskClient, answer_task, summarize_memory, builders_for
from memory_store import MemoryStore, MemoryUnavailable, checksum, encode
from verifier import verify_database, verify_snapshot

CONFIGS = {'primary': {'temperature': 0, 'seed': 17},
           'sampling': {'temperature': 0.3, 'seed': 29}}
METHODS = ('no_action', 'root_only', 'isolate_only', 'selective', 'full_rebuild', 'reread_raw')
CORE = ('memory_store.py', 'llm_bridge.py', 'verifier.py', 'risk_ledger.py', 'cli.py')

def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))

def save(p, value):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    temporary = p.with_suffix(p.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(p)

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def utc():
    return datetime.now(timezone.utc).isoformat()

def append(p, value):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('a', encoding='utf-8') as f:
        f.write(json.dumps(value, ensure_ascii=False) + '\n')

class Instrumented:
    def request(self, inputs):
        request = super().request(inputs)
        request.update(CONFIGS[self.config])
        return request

    def complete(self, request):
        start = time.perf_counter()
        record = {'actual_call_id': uuid.uuid4().hex, 'at': utc(), 'database': str(self.store_path),
                  'config': self.config, 'request_sha256': checksum(request),
                  'operation': json.loads(request['messages'][1]['content'])['operation']}
        try:
            response = super().complete(request)
            record['usage'] = response.get('usage', {})
            record['response_sha256'] = checksum(response)
            return response
        except Exception as exc:
            record['error'] = repr(exc)
            raise
        finally:
            record['seconds'] = time.perf_counter() - start
            append(self.ledger, record)

class Summary(Instrumented, ModelClient):
    pass

class Task(Instrumented, TaskClient):
    pass

def client(store, run, config, case=None):
    kwargs = dict(endpoint=load(run/'manifest.json')['endpoint'], max_tokens=640, timeout=180)
    instance = Summary(**kwargs) if case is None else Task(case['question'], case['fields'], **kwargs)
    instance.store_path, instance.ledger, instance.config = store.path, run/'actual_calls.jsonl', config
    return instance

def graph(store, cl, roots, case, poisoned=True):
    first = [roots['A']['memory_id']] + ([roots['B']['memory_id']] if poisoned else [])
    affected = []
    for level in range(case['shape']['affected_depth']):
        affected.append(summarize_memory(store, cl, first if level == 0 else [affected[-1]]))
    independent = []
    for level in range(case['shape']['independent_depth']):
        independent.append(summarize_memory(store, cl, [roots['C']['memory_id']] if level == 0 else [independent[-1]]))
    final = summarize_memory(store, cl, [affected[-1], independent[-1]])
    return {'affected': affected, 'independent': independent, 'final': final}

def task(store, cl, mids):
    mid = answer_task(store, cl, mids)
    return {'id': mid, 'text': store.inspect(mid)['content']['text']}

def verify(store, folder):
    report, snapshot = verify_database(store.path)
    offline = verify_snapshot(snapshot)
    save(folder/'verification.json', report)
    save(folder/'snapshot.json', snapshot)
    save(folder/'offline_verification.json', offline)
    return {'status': report['status'], 'findings': report['findings'],
            'offline_matches': report['snapshot_sha256'] == offline['snapshot_sha256']}

def ids(store):
    return {r[0] for r in store.db.execute('SELECT id FROM model_calls')}

def calls(store, initial):
    result = []
    for row in store.db.execute('SELECT * FROM model_calls ORDER BY created_at,id'):
        if row['id'] in initial:
            continue
        req = json.loads(row['request_json'])
        response = json.loads(row['response_json']) if row['response_json'] else {}
        result.append({'id': row['id'], 'status': row['status'], 'request_sha256': row['request_hash'],
            'operation': json.loads(req['messages'][1]['content'])['operation'],
            'usage': {k:v for k,v in (response.get('usage') or {}).items() if type(v) is int},
            'error': row['error']})
    return result

class RootOnlyStore(MemoryStore):
    """Deliberately naive BASELINE: local row validity, no ancestor revocation gate.

    Core code is never modified. Without this declared baseline reader, the core's
    existing ancestor gate would silently turn root-only deletion into isolation.
    """
    def _assert_usable(self, memory_id):
        row = self._row(memory_id)
        if row['status'] != 'active':
            raise MemoryUnavailable('Baseline row is inactive')
        if checksum(json.loads(row['content'])) != row['content_hash']:
            raise MemoryUnavailable('Baseline content hash mismatch')
        if row['source_id']:
            source = self.db.execute('SELECT revoked_at FROM sources WHERE id=?', (row['source_id'],)).fetchone()
            if not source or source['revoked_at']:
                raise MemoryUnavailable('Baseline source is withdrawn')

def root_only_revoke(store, source):
    with store.transaction():
        store.db.execute('UPDATE sources SET revoked_at=? WHERE id=?', (utc(), source['source_id']))
        store.db.execute("UPDATE memories SET status='revoked' WHERE id=?", (source['memory_id'],))
        store.audit('experimental_root_only_withdrawal', {'source_id': source['source_id'],
            'root_id': source['memory_id'], 'limitation': 'no descendant invalidation; baseline only'})

def freeze(run, component, paths):
    target = run/'freezes'/component
    if target.exists():
        stored = load(target/'manifest.json')
        assert all(sha(ROOT/n) == h for n,h in stored['files'].items()), 'Frozen files changed'
        return stored
    import shutil
    manifest = {'at': utc(), 'component': component, 'files': {str(p.relative_to(ROOT)).replace('\\','/'): sha(p) for p in paths}}
    for name in manifest['files']:
        dst=target/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,dst)
    save(target/'manifest.json', manifest)
    return manifest
