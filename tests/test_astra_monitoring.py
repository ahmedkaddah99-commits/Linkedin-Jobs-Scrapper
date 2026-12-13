import runpy
import sqlite3
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).parents[1]
observer = runpy.run_path(str(ROOT / "deploy/vps-observability/e2e.py"))


def test_repeated_failures_use_only_enabled_recent_pairs():
    db = sqlite3.connect(':memory:')
    db.executescript("""
        CREATE TABLE priority_employers(source_key,enabled);
        CREATE TABLE employer_collection_round_members(source_key,round_id,state,outcome,finished_at);
        INSERT INTO priority_employers VALUES ('blocked',1),('partial',1),('zero',1),('stale',1),
            ('recovered',1),('disabled',0);
    """)
    for key, state, outcome in [('blocked','failed','blocked'),('partial','completed','partial'),
                                ('zero','failed','zero_unproven'),('stale','failed','failed'),
                                ('recovered','failed','failed'),('disabled','failed','failed')]:
        for i in range(2):
            db.execute("INSERT INTO employer_collection_round_members VALUES (?,?,?,?,datetime('now',?))",
                       (key,i,state,outcome,'-25 hours' if key=='stale' and i==0 else '-1 hour'))
    db.execute("INSERT INTO employer_collection_round_members VALUES ('recovered',2,'completed','complete',datetime('now','-1 minute'))")
    db.execute("INSERT INTO employer_collection_round_members VALUES ('blocked',2,'running','','')")
    assert {p['labels']['measure']: p['value'] for p in observer['repeated_outcomes'](db)} == {
        'paired': 4, 'failed_twice': 2, 'partial_twice': 1, 'unproven_zero_twice': 1}
    db.execute('UPDATE priority_employers SET enabled=0')
    assert [p['labels']['measure'] for p in observer['repeated_outcomes'](db)] == ['paired']


def test_gate_labels_from_publisher_are_finite():
    with patch('subprocess.check_output', return_value=str(ROOT)) as command:
        label = observer['reason_label']
        assert label('{"code":"employer_focus_enrichment_pending"}') == 'employer_focus_enrichment_pending'
        assert label("missing_description") == "missing_description"
        assert label("owner_required_experience_over_two") == "owner_required_experience_over_two"
        assert label('{"code":["bad"]}') == label("untrusted") == "other"
        assert 'runr-acquisition-publisher.service' in command.call_args.args[0]
        command.assert_called_once()
