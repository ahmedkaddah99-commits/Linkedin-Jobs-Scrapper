"""Withdraw student contracts from the owner's employer-focus publication only."""
import json
from backend.application.job_metadata_rules import student_type
from backend.domain.models import utc_now_iso


def enforce(store,*,apply=False):
    def transaction(conn):
        if apply:conn.execute('BEGIN IMMEDIATE')
        head=conn.execute('SELECT publication_id FROM acquisition_publication_head WHERE head_id=1').fetchone()
        if not head:return {'removed':0,'candidates':[]}
        publication_id=head['publication_id']
        rows=[dict(r) for r in conn.execute('''SELECT j.canonical_job_id,j.title FROM acquisition_publication_jobs p
          JOIN canonical_jobs j USING(canonical_job_id) WHERE p.publication_id=?''',(publication_id,)).fetchall() if student_type(r['title'])]
        result={'removed':len(rows) if apply else 0,'candidates':rows}
        if not apply or not rows:return result
        ids=json.dumps([r['canonical_job_id'] for r in rows]);now=utc_now_iso()
        conn.execute('DELETE FROM acquisition_publication_jobs WHERE publication_id=? AND canonical_job_id IN (SELECT value FROM json_each(?))',(publication_id,ids))
        conn.execute('''UPDATE acquisition_publications SET snapshot_json=(SELECT json_group_array(json(value))
          FROM json_each(acquisition_publications.snapshot_json) WHERE json_extract(value,'$.canonical_job_id') NOT IN (SELECT value FROM json_each(?))),published_at=? WHERE publication_id=?''',(ids,now,publication_id))
        conn.execute('UPDATE acquisition_publication_head SET updated_at=? WHERE head_id=1 AND publication_id=?',(now,publication_id))
        conn.execute("UPDATE acquisition_publication_queue SET status='rejected',reason_codes_json=?,evaluated_at=?,revision=revision+1 WHERE canonical_job_id IN (SELECT value FROM json_each(?))",(json.dumps(['owner_student_contract_excluded']),now,ids))
        conn.execute('''UPDATE acquisition_cycles SET jobs_published=(SELECT count(*) FROM acquisition_publication_jobs WHERE publication_id=?),updated_at=?
          WHERE cycle_id=(SELECT cycle_id FROM acquisition_publications WHERE publication_id=?)''',(publication_id,now,publication_id))
        store._record_publication_audit(conn,publication_id=publication_id,event_type='student_contract_scope_enforced',actor_user_id='owner_policy',previous_publication_id=publication_id,payload={'removed':rows,'canonical_data_deleted':False},created_at=now)
        return result
    return store._run_transaction(transaction)
