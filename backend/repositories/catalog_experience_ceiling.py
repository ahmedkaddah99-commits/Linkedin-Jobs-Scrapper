"""Withdraw confirmed mandatory experience above the owner's two-year ceiling.

Canonical records, enrichment, tracker data and document artifacts are retained.
Publication membership and its JSON snapshot change together, with an audit event.
"""
import json,math
from backend.domain.models import utc_now_iso

REASON='owner_required_experience_over_two'

def over_limit(filters):
    years=filters.get('required_experience_years') if isinstance(filters,dict) else None
    return type(years) in (int,float) and math.isfinite(years) and years>2

def enforce(store,*,apply=False):
    def transaction(conn):
        if apply:conn.execute('BEGIN IMMEDIATE')
        head=conn.execute('SELECT publication_id FROM acquisition_publication_head WHERE head_id=1').fetchone()
        if not head:return {'removed':0,'candidates':[],'apply':apply}
        publication_id=head['publication_id']
        rows=[dict(r) for r in conn.execute('''SELECT j.canonical_job_id,j.title,j.current_version_id,v.content_hash,
          json_extract(f.filters_json,'$.required_experience_years') AS required_experience_years
          FROM acquisition_publication_jobs p JOIN canonical_jobs j USING(canonical_job_id)
          JOIN job_posting_versions v ON v.version_id=j.current_version_id
          JOIN job_filter_intelligence f ON f.version_id=v.version_id AND f.content_hash=v.content_hash
          LEFT JOIN job_enrichment_queue q ON q.version_id=v.version_id
          WHERE p.publication_id=? AND json_valid(f.filters_json)
          AND (q.state IS NULL OR q.state='completed')
          AND json_type(f.filters_json,'$.required_experience_years') IN ('integer','real')
          AND json_extract(f.filters_json,'$.required_experience_years')>2''',(publication_id,)).fetchall()]
        result={'removed':len(rows) if apply else 0,'candidates':rows,'apply':apply,'publication_id':publication_id}
        if not apply or not rows:return result
        ids=json.dumps([r['canonical_job_id'] for r in rows]);now=utc_now_iso()
        conn.execute('DELETE FROM acquisition_publication_jobs WHERE publication_id=? AND canonical_job_id IN (SELECT value FROM json_each(?))',(publication_id,ids))
        conn.execute('''UPDATE acquisition_publications SET snapshot_json=(
            SELECT json_group_array(json(value)) FROM json_each(acquisition_publications.snapshot_json)
            WHERE json_extract(value,'$.canonical_job_id') NOT IN (SELECT value FROM json_each(?))),published_at=?
            WHERE publication_id=?''',(ids,now,publication_id))
        conn.execute('UPDATE acquisition_publication_head SET updated_at=? WHERE head_id=1 AND publication_id=?',(now,publication_id))
        conn.execute("UPDATE acquisition_publication_queue SET status='rejected',reason_codes_json=?,evaluated_at=?,revision=revision+1 WHERE canonical_job_id IN (SELECT value FROM json_each(?))",(json.dumps([REASON]),now,ids))
        conn.execute('''UPDATE acquisition_cycles SET jobs_published=(SELECT count(*) FROM acquisition_publication_jobs WHERE publication_id=?),updated_at=?
          WHERE cycle_id=(SELECT cycle_id FROM acquisition_publications WHERE publication_id=?)''',(publication_id,now,publication_id))
        store._record_publication_audit(conn,publication_id=publication_id,event_type='mandatory_experience_ceiling_enforced',actor_user_id='owner_policy',previous_publication_id=publication_id,payload={'reason':REASON,'removed':rows,'canonical_data_deleted':False},created_at=now)
        return result
    return store._run_transaction(transaction)
