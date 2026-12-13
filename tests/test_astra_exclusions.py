import sqlite3

import pytest

from deploy.astra_restore_exclusions import restore


def test_rehearse_restore_replay_and_both_guards():
    db = sqlite3.connect(':memory:')
    db.executescript("""
        CREATE TABLE employer_acquisition_exclusions(company_id PRIMARY KEY, reason, approved_by, created_at);
        CREATE TABLE canonical_jobs(company_id,canonical_job_id);
        CREATE TABLE acquisition_publication_jobs(canonical_job_id);
        CREATE TABLE acquisition_targets(source_token,config_json,enabled,publication_enabled,
            quarantined,quarantine_reason,quarantined_at);
        INSERT INTO canonical_jobs VALUES ('blocked','old');
        INSERT INTO acquisition_targets VALUES ('blocked','{}',1,1,0,'',''),
            ('allowed','{}',1,1,0,'',''),('id','{"canonical_company_id":"blocked"}',1,1,0,'','');
    """)
    policy = dict(company_ids=['blocked'], reason='owner', approved_by='owner', approved_at='2026-10-09')
    assert restore(db, policy) == 2
    assert not db.execute('SELECT * FROM employer_acquisition_exclusions').fetchall()
    assert restore(db, policy, True) == 2
    assert restore(db, policy, True) == 0
    assert db.execute('SELECT source_token FROM acquisition_targets WHERE enabled').fetchall() == [('allowed',)]
    for sql in ["INSERT INTO canonical_jobs VALUES ('blocked','new')",
                "INSERT INTO acquisition_publication_jobs VALUES ('old')"]:
        with pytest.raises(sqlite3.IntegrityError, match='excluded'):
            db.execute(sql)
        db.rollback()
    db.execute("INSERT INTO canonical_jobs VALUES ('allowed','new')")
    db.execute("INSERT INTO acquisition_publication_jobs VALUES ('new')")
