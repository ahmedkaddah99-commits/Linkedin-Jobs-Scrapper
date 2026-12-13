"""Check exact stored application/vacancy destinations without deleting job records."""
from __future__ import annotations
import argparse,collections,hashlib,json,sqlite3,sys,time,gc,shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.acquisition.job_availability import assess_response,next_state,title_matches,RULES_VERSION
from scripts import workbook_employer_dry_run as m
from scripts.master_linkedin_jobs_catalog import load_webshare_proxies


def main():
    p=argparse.ArgumentParser();p.add_argument('--db',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--workers',type=int,default=3);p.add_argument('--apply',action='store_true');p.add_argument('--passes',type=int,default=2)
    p.add_argument('--fresh',action='store_true',help='Create a new evidence directory; recurring checks never reuse an earlier response')
    p.add_argument('--discard-response-cache',action='store_true',help='Keep checks, quotations and response hashes after completion; discard transient HTML cache')
    a=p.parse_args()
    if not 1<=a.workers<=12 or not 1<=a.passes<=4:p.error('Invalid workers or passes')
    if a.discard_response_cache and not a.fresh:p.error('Cache disposal requires a fresh, isolated check directory')
    if a.fresh:a.output=a.output/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:8])
    a.output.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(a.db,timeout=30);db.row_factory=sqlite3.Row
    head=db.execute('SELECT publication_id FROM acquisition_publication_head WHERE head_id=1').fetchone()[0]
    membership='SELECT canonical_job_id FROM acquisition_publication_jobs WHERE publication_id=?'
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='job_availability'").fetchone():
        membership+=" UNION SELECT canonical_job_id FROM job_availability WHERE state='deleted' AND was_published=1"
    rows=[dict(r) for r in db.execute('''SELECT j.canonical_job_id,j.title,j.canonical_url,
      json_object('application_destination',json_extract(v.payload_json,'$.application_destination'),
        'apply_url',json_extract(v.payload_json,'$.apply_url'),'application_url',json_extract(v.payload_json,'$.application_url'),
        'job_detail_url',json_extract(v.payload_json,'$.job_detail_url')) AS payload_json
      FROM canonical_jobs j JOIN job_posting_versions v ON v.version_id=j.current_version_id
      WHERE j.canonical_job_id IN ('''+membership+')',(head,))]
    pool=load_webshare_proxies()
    class Transport(m.Transport):
        def request(self,url,**kw):
            proxy=pool[int(hashlib.sha256(url.encode()).hexdigest()[:8],16)%len(pool)].url
            try:return super().request(url,proxies={'http':proxy,'https':proxy},**kw)
            finally:
                # Rotating proxies otherwise retain one connection pool per URL.
                session=getattr(self.local,'session',None)
                if session:session.close();self.local.session=None
    previous={}
    if a.apply:
        previous={r['canonical_job_id']:{**json.loads(r['evidence_json']),**dict(r)} for r in db.execute('SELECT * FROM job_availability')}
    start=time.monotonic()
    for pass_id in range(a.passes):
        folder=a.output/f'pass-{pass_id+1}';folder.mkdir(exist_ok=True);transport=Transport(folder)
        def check(row):
            cache_path=folder/(row['canonical_job_id']+'.json')
            payload=json.loads(row['payload_json']);dest=payload.get('application_destination') or {}
            url=dest.get('resolved_url') or payload.get('apply_url') or payload.get('application_url') or dest.get('user_facing_url') or payload.get('job_detail_url') or row['canonical_url']
            if cache_path.exists():
                saved=json.loads(cache_path.read_text())
                if saved.get('url')==url and saved.get('rules_version')==RULES_VERSION:return saved
            old=previous.get(row['canonical_job_id'],{})
            if old.get('url')!=url:old={}
            observation={'state':'unverified','reason':'missing_url','http_status':0,'extractor':'html_v1','final_url':url}
            try:
                host=urlsplit(url).hostname or ''
                if host=='linkedin.com' or host.endswith('.linkedin.com'):raise ValueError('paused_source')
                response=transport.request(url)
                if len(response.content)>2_000_000:raise ValueError('response_too_large')
                observation=assess_response(url,response.url,response.status_code,response.text,row['title'],calibrated=bool(old.get('last_success_at')))
                observation['response_sha256']=hashlib.sha256(response.content).hexdigest()
                # Workday's exact vacancy page is a JS shell: read its own job-detail endpoint.
                parsed=urlsplit(response.url);parts=parsed.path.strip('/').split('/')
                if observation['state'] in ('unverified','missing') and '.myworkdayjobs.com' in (parsed.hostname or '') and 'job' in parts:
                    job_index=parts.index('job');site=parts[job_index-1];tenant=parsed.hostname.split('.')[0]
                    api=f'{parsed.scheme}://{parsed.netloc}/wday/cxs/{tenant}/{site}/'+ '/'.join(parts[job_index:])
                    if api.endswith('/apply'):api=api[:-6]
                    raw=transport.request(api).json().get('jobPostingInfo') or {}
                    if title_matches(row['title'],raw.get('title')) and len(m.plain(raw.get('jobDescription','')))>=80:
                        observation.update(state='active',reason='matching_workday_job_content',extractor='workday_cxs_v1',evidence=raw['title'])
                    else:observation.update(state='unverified',reason='job_api_identity_or_schema_unverified')
                elif observation['state'] in ('unverified','missing') and parsed.hostname=='jobs.smartrecruiters.com' and len(parts)>=2:
                    posting_id=parts[1].split('-')[0]
                    if posting_id.isdigit():
                        api=f'https://api.smartrecruiters.com/v1/companies/{parts[0]}/postings/{posting_id}'
                        raw=transport.request(api).json()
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
                    observation.update(state='missing' if old.get('last_success_at') else 'unverified',reason='http_gone' if old.get('last_success_at') else 'uncalibrated_url_missing')
                elif status in (404,410) and old.get('last_success_at') and old.get('extractor') in ('workday_cxs_v1','smartrecruiters_v1'):
                    observation.update(state='missing',reason='verified_job_api_gone')
            observed_at=next((r['at'] for r in reversed(transport.logs) if r['requested_url']==url),m.now())
            observation.update(checked_at=observed_at,url=url,rules_version=RULES_VERSION)
            result=next_state(old,observation)
            result['canonical_job_id']=row['canonical_job_id']
            m.atomic_json(cache_path,result)
            gc.collect()
            return result
        with ThreadPoolExecutor(max_workers=a.workers) as executor:
            for i,result in enumerate(executor.map(check,rows),1):
                previous[result['canonical_job_id']]=result
                if a.apply:
                    db.execute('''INSERT INTO job_availability(canonical_job_id,url,state,reason,checked_at,last_success_at,missing_checks,evidence_json,was_published)
                      VALUES(?,?,?,?,?,?,?,?,1) ON CONFLICT(canonical_job_id) DO UPDATE SET url=excluded.url,state=excluded.state,
                      reason=excluded.reason,checked_at=excluded.checked_at,last_success_at=excluded.last_success_at,
                      missing_checks=excluded.missing_checks,evidence_json=excluded.evidence_json,was_published=1''',
                      (result['canonical_job_id'],result['url'],result['state'],result['reason'],result['checked_at'],result.get('last_success_at'),result['missing_checks'],json.dumps(result)))
                    db.commit()
                if i%50==0:print(json.dumps({'pass':pass_id+1,'checked':i,'total':len(rows)}),flush=True)
        m.write_csv(folder/'requests.csv',transport.logs)
    checked=[previous[row['canonical_job_id']] for row in rows]
    receipt={'checked_jobs':len(rows),'passes':a.passes,'seconds':round(time.monotonic()-start,2),
             'states':dict(collections.Counter(r['state'] for r in checked)),
             'reasons':dict(collections.Counter(r['reason'] for r in checked)),'finished_at':m.now(),'rules_version':RULES_VERSION}
    m.atomic_json(a.output/'receipt.json',receipt)
    if a.discard_response_cache:
        for folder in a.output.glob('pass-*'):
            cache=(folder/'cache').resolve()
            assert cache.is_relative_to(a.output.resolve()) and cache.name=='cache'
            if cache.exists():shutil.rmtree(cache)
    print(json.dumps(receipt),flush=True)

if __name__=='__main__':main()
