"""Small persisted source-correction example; no model or API is required."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from memory_store import MemoryStore, MemoryUnavailable
from verifier import verify_database, verify_snapshot


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path,
                        default=ROOT / 'runs' / ('source_correction_demo_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f')))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    path = args.out / 'memory.sqlite'
    store = MemoryStore(path)
    try:
        rule1 = store.add_source('game/rule1', {'facts': {'turn_order': 'clockwise'}})
        rule2 = store.add_source('game/rule2', {'facts': {'max_players': '9'}})
        rule3 = store.add_source('game/rule3', {'facts': {'rounds': '3'}})
        summary = store.derive_merge([rule1['memory_id'], rule2['memory_id']])
        plan = store.derive_merge([summary, rule3['memory_id']], kind='plan')
        independent = store.derive_merge([rule3['memory_id']])
        before = store.get(plan)
        independent_before = store.inspect(independent)
        save(args.out / 'before.json', store.export())
        correction = store.correct_source(rule2['memory_id'], {'facts': {'max_players': '4'}},
                                          reason='The user supplied the corrected player limit.')
        after = store.get(correction['rebuild']['replacements'][plan])
        blocked = []
        for mid in (rule2['memory_id'], summary, plan):
            try:
                store.get(mid)
            except MemoryUnavailable:
                blocked.append(mid)
        checks = {
            'revision_complete': correction['status'] == 'complete',
            'new_rule_used': after['content']['facts']['max_players'] == '4',
            'other_rules_kept': after['content']['facts']['turn_order'] == 'clockwise'
                                and after['content']['facts']['rounds'] == '3',
            'old_content_preserved_for_audit': store.inspect(rule2['memory_id'])['content']['facts']['max_players'] == '9',
            'old_versions_unreadable': len(blocked) == 3,
            'independent_memory_unchanged': store.inspect(independent) == independent_before,
            'new_rule_has_no_old_read_edge': store.get(correction['new_memory_id'])['parents'] == [],
        }
        save(args.out / 'after.json', store.export())
        (args.out / 'graph.mmd').write_text(store.mermaid(), encoding='utf-8')
    finally:
        store.close()
    before_hash = path.read_bytes()
    report, snapshot = verify_database(path)
    offline = verify_snapshot(snapshot)
    checks.update(structural_verifier_passed=report['status'] == 'passed',
                  verification_read_only=before_hash == path.read_bytes(),
                  offline_verifier_same={k: v for k, v in report.items() if k != 'verified_at'} ==
                                        {k: v for k, v in offline.items() if k != 'verified_at'})
    save(args.out / 'verification.json', report)
    save(args.out / 'snapshot.json', snapshot)
    save(args.out / 'correction.json', correction)
    result = {'kind': 'deterministic_functional_demo_not_model_efficacy', 'before': before,
              'after': after, 'checks': checks, 'old_rule': rule2, 'new_memory_id': correction['new_memory_id']}
    save(args.out / 'result.json', result)
    assert all(checks.values()), checks
    print(json.dumps({'out': str(args.out.resolve()), 'before': before['content'], 'after': after['content'],
                      'checks': checks}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
