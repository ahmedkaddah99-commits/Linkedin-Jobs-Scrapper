"""Check exact stored application/vacancy destinations without deleting job records."""
from __future__ import annotations
import argparse,collections,hashlib,json,sqlite3,sys,time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime,timezone
from pathlib import Path

from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.acquisition.job_availability import assess_response,next_state,title_matches,RULES_VERSION
from scripts import workbook_employer_dry_run as m



def main():
    p=argparse.ArgumentParser();p.add_argument('--db',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--workers',type=int,default=3);p.add_argument('--apply',action='store_true');p.add_argument('--passes',type=int,default=2)
    p.add_argument('--fresh',action='store_true',help='Require uncached transport; retain only the latest aggregate receipt')
    p.add_argument('--discard-response-cache',action='store_true',help='Keep checks, quotations and response hashes after completion; discard transient HTML cache')
    a=p.parse_args()
    if not 1<=a.workers<=12 or not 1<=a.passes<=4:p.error('Invalid workers or passes')
    if a.discard_response_cache and not a.fresh:p.error('Cache disposal requires a fresh, isolated check directory')
    if a.apply and not a.fresh:p.error('Live reconciliation requires fresh responses')
    a.output.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(a.db,timeout=30);db.row_factory=sqlite3.Row
    head=db.execute('SELECT publication_id FROM acquisition_publication_head WHERE head_id=1').fetchone()[0]
    membership='SELECT canonical_job_id FROM acquisition_publication_jobs WHERE publication_id=?'
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='job_availability'").fetchone():
        membership+=" UNION SELECT canonical_job_id FROM job_availability WHERE state='deleted' AND was_published=1"
    rows=[dict(r) for r in db.execute('''SELECT j.canonical_job_id,j.title,j.canonical_url,j.current_version_id,
      json_object('application_destination',json_extract(v.payload_json,'$.application_destination'),
        'apply_url',json_extract(v.payload_json,'$.apply_url'),'application_url',json_extract(v.payload_json,'$.application_url'),
        'job_detail_url',json_extract(v.payload_json,'$.job_detail_url')) AS payload_json
      FROM canonical_jobs j JOIN job_posting_versions v ON v.version_id=j.current_version_id
      WHERE j.canonical_job_id IN ('''+membership+""")
      ORDER BY CASE WHEN j.lifecycle_state='active' AND EXISTS(
          SELECT 1 FROM job_availability a WHERE a.canonical_job_id=j.canonical_job_id AND a.state='deleted'
          AND coalesce(json_extract(a.evidence_json,'$.rules_version'),'')!='exact_url_availability_v6') THEN 0 ELSE 1 END,
        COALESCE((SELECT checked_at FROM job_availability a
        WHERE a.canonical_job_id=j.canonical_job_id),''),j.canonical_job_id LIMIT 120""",(head,))]
    transport=m.Transport(a.output,webshare=True,max_attempts=500,seconds=600,cache_responses=False)
    versions={r['canonical_job_id']:r['current_version_id'] for r in rows}
    previous={}
    if rows:
        sql='SELECT * FROM job_availability WHERE canonical_job_id IN ('+','.join('?' for _ in rows)+')'
        previous={r['canonical_job_id']:{**json.loads(r['evidence_json']),**dict(r)} for r in db.execute(sql,tuple(versions))}
    stale=0
    start=time.monotonic()
    for pass_id in range(a.passes):

        def check(row):
            observed_at=datetime.now(timezone.utc).isoformat()
            payload=json.loads(row['payload_json']);dest=payload.get('application_destination') or {}
            url=dest.get('resolved_url') or payload.get('apply_url') or payload.get('application_url') or dest.get('user_facing_url') or payload.get('job_detail_url') or row['canonical_url']
            old=previous.get(row['canonical_job_id'],{})
            if old.get('url')!=url:old={}
            observation={'state':'unverified','reason':'missing_url','http_status':0,'extractor':'html_v1','final_url':url}
            try:
                host=urlsplit(url).hostname or ''
                if host=='linkedin.com' or host.endswith('.linkedin.com'):raise ValueError('paused_source')
                response=transport.request(url,allow_redirects=False)
                if len(response.content)>2_000_000:raise ValueError('response_too_large')
                observation=assess_response(url,response.url,response.status_code,response.text,row['title'],calibrated=bool(old.get('last_success_at')))
                observation['response_sha256']=hashlib.sha256(response.content).hexdigest()
                # Workday's exact vacancy page is a JS shell: read its own job-detail endpoint.
                parsed=urlsplit(response.url);parts=parsed.path.strip('/').split('/')
                if observation['state'] in ('unverified','missing') and (parsed.hostname or '').endswith('.myworkdayjobs.com') and 'job' in parts:
                    job_index=parts.index('job');site=parts[job_index-1];tenant=parsed.hostname.split('.')[0]
                    api=f'{parsed.scheme}://{parsed.netloc}/wday/cxs/{tenant}/{site}/'+ '/'.join(parts[job_index:])
                    if api.endswith('/apply'):api=api[:-6]
                    raw=transport.request(api,allow_redirects=False).json().get('jobPostingInfo') or {}
                    if title_matches(row['title'],raw.get('title')) and len(m.plain(raw.get('jobDescription','')))>=80:
                        observation.update(state='active',reason='matching_workday_job_content',extractor='workday_cxs_v1',evidence=raw['title'])
                    else:observation.update(state='unverified',reason='job_api_identity_or_schema_unverified')
                elif observation['state'] in ('unverified','missing') and parsed.hostname=='jobs.smartrecruiters.com' and len(parts)>=2:
                    posting_id=parts[1].split('-')[0]
                    if posting_id.isdigit():
                        api=f'https://api.smartrecruiters.com/v1/companies/{parts[0]}/postings/{posting_id}'
                        raw=transport.request(api,allow_redirects=False).json()
                        description=' '.join(s.get('text','') for s in (raw.get('jobAd') or {}).get('sections',{}).values() if isinstance(s,dict))
                        if title_matches(row['title'],raw.get('name')) and len(m.plain(description))>=80:
                            observation.update(state='active',reason='matching_smartrecruiters_job_content',extractor='smartrecruiters_v1',evidence=raw['name'])
                        else:observation.update(state='unverified',reason='job_api_identity_or_schema_unverified')
            except Exception as exc:
                status=getattr(getattr(exc,'response',None),'status_code',0)
                # An auxiliary API failure is not proof that the original URL is gone.
                cause=str(exc) if str(exc) in ('response_too_large','paused_source') else type(exc).__name__
                observation={'state':'unverified','reason':cause,'http_status':status,'extractor':old.get('extractor','html_v1'),'final_url':url}
                if status in (404,410) and 'api' not in locals():
                    response=exc.response
                    observation=assess_response(url,response.url,status,response.text,row['title'],
                                                calibrated=bool(old.get('last_success_at')))
            observation.update(checked_at=observed_at,url=url,rules_version=RULES_VERSION)
            result=next_state(old,observation)
            result['canonical_job_id']=row['canonical_job_id']
            return result
        with ThreadPoolExecutor(max_workers=a.workers) as executor:
            pending=[executor.submit(check,row) for row in rows]
            for future in as_completed(pending):
                result=future.result()
                key=result['canonical_job_id']
                previous[key]=result
                if a.apply:
                    from backend.repositories.catalog_publication_recovery import apply_availability
                    with db:
                        db.execute('BEGIN IMMEDIATE')
                        if not apply_availability(db,result,expected_version=versions[key],observed_at=result['checked_at']):
                            stale+=1
    checked=[previous[row['canonical_job_id']] for row in rows]
    receipt={'checked_jobs':len(rows),'passes':a.passes,'seconds':round(time.monotonic()-start,2),
             'states':dict(collections.Counter(r['state'] for r in checked)),
             'reasons':dict(collections.Counter(r['reason'] for r in checked)),'finished_at':m.now(),'rules_version':RULES_VERSION}
    receipt.update(stale=stale,requests=len(transport.logs),
                   retries=sum(1 for entry in transport.logs if entry['retry']),
                   response_bytes=sum(entry['bytes'] for entry in transport.logs),
                   throttles=sum(entry['status']==429 for entry in transport.logs),
                   proxy=transport.client.pool.summary())
    m.atomic_json(a.output/'receipt.json',receipt)
    print(json.dumps(receipt),flush=True)

if __name__=='__main__':main()
