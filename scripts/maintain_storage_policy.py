"""Persistent, bounded database/object/file retention; dry-run unless --apply."""
import argparse
import json
import os
from pathlib import Path
import sys
import shutil
import sqlite3
import subprocess
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.acquisition.catalog_storage_policy import (
    prune_observations, collect_evidence_garbage, prune_operational_files,
    prune_versions, prune_cycle_history,
    effective_service_environment,
)


def footprint(root):
    paths = dict(objects='/var/lib/runr-temporary-storage', telemetry='/var/lib/runr/observability',
                 logs='/var/log', backups='/var/lib/runr/storage-policy/backups', alloy='/var/lib/alloy',
                 exports='/srv/runr/exports', collections='/srv/runr/ops/employer-focus-20261113/rounds')
    sizes={}
    for name,path in paths.items():
        out=subprocess.check_output(['du','-sx','-B1',path],text=True,timeout=420)
        sizes[name]=int(out.split()[0])
    # Admission relies on these stores, never on a walk of release dependencies.
    # Publish them even if the daily diagnostic scan is slow or fails.
    now=time.time()
    target=root/'footprint.json'
    try:
        previous=json.loads(target.read_text())
    except (OSError,ValueError):
        previous={}
    if not isinstance(previous,dict) or not isinstance(previous.get('bytes'),dict):
        previous={'bytes':{}}
    stamp=previous.get('releases_at',previous.get('at',0))
    def publish():
        tmp=root/'footprint.tmp'
        tmp.write_text(json.dumps({'at':now,'releases_at':stamp,'bytes':sizes}))
        tmp.replace(target)

    if isinstance(stamp,(int,float)) and 0 <= now-stamp < 86400 and 'releases' in previous['bytes']:
        sizes['releases']=previous['bytes']['releases']
        publish()
        return
    stamp=0
    publish()
    out=subprocess.check_output(['du','-sx','-B1','/srv/runr/releases'],text=True,timeout=900)
    sizes['releases']=int(out.split()[0])
    stamp=time.time()
    publish()


def verify_history(path):
    with sqlite3.connect(path.resolve(strict=True).as_uri()+'?mode=ro', uri=True) as db:
        broken=db.execute("""SELECT count(*) FROM application_job_refs r
            LEFT JOIN application_job_snapshots s USING(digest)
            WHERE s.digest IS NULL OR coalesce(length(json_extract(s.details,'$.full_description')),0)=0""").fetchone()[0]
        if broken:raise RuntimeError('unresolved application history')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['database','objects','files'])
    parser.add_argument('--db',type=Path,required=True)
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--max-seconds',type=int,default=120)
    parser.add_argument('--state-dir',type=Path,default=Path('/var/lib/runr/storage-policy'))
    args=parser.parse_args()
    args.state_dir.mkdir(parents=True,exist_ok=True)
    free_before=shutil.disk_usage(args.state_dir).free
    if args.apply:
        verify_history(args.db)
        if not os.getenv('RUNR_CATALOG_MAINTENANCE_LOCK'):
            raise RuntimeError('shared ingestion/maintenance lock must be configured')
        recovery=json.loads((args.state_dir/'recovery-verified.json').read_text())
        if not recovery.get('full_offhost_readback_verified') or not 0 <= time.time()-recovery['created_at'] <= 7*86400 or not 0 <= time.time()-recovery['verified_at'] <= 7*86400:
            raise RuntimeError('a verified off-host recovery copy within seven days is required')
    if args.mode=='database':
        receipt=prune_observations(args.db,apply=args.apply,max_seconds=args.max_seconds)
        if receipt.get('complete'):
            from backend.acquisition.terminal_retention import release_terminal_jobs
            receipt['terminal']=release_terminal_jobs(args.db,apply=args.apply)
        # Drain the historical backlog before doing deeper scans.
        deep=args.state_dir/'deep-latest.json'
        due=not deep.exists() or not 0<=time.time()-deep.stat().st_mtime<86400
        if receipt.get('complete') and (due or not args.apply):
            receipt['versions']=prune_versions(args.db,apply=args.apply)
            receipt['cycles']=prune_cycle_history(args.db,apply=args.apply)
        if args.apply and 'cycles' in receipt:
            rollup=args.state_dir/'cycle-rollups.json'
            totals=json.loads(rollup.read_text()) if rollup.exists() else {'all_time':[0]*6,'days':{}}
            for day,*values in receipt['cycles']['daily_rollups']:
                values=[v or 0 for v in values]
                totals['all_time']=[a+b for a,b in zip(totals['all_time'],values)]
                totals['days'][day]=[a+b for a,b in zip(totals['days'].get(day,[0]*6),values)]
            totals['days']=dict(sorted(totals['days'].items())[-30:])
            temporary=rollup.with_suffix('.tmp');temporary.write_text(json.dumps(totals));temporary.replace(rollup)
            deep_tmp=deep.with_suffix('.tmp')
            deep_tmp.write_text(json.dumps(dict(finished_at=time.time(),versions=receipt['versions'],cycles=receipt['cycles'])))
            deep_tmp.replace(deep)
    elif args.mode=='objects':
        import boto3
        from botocore.config import Config
        floor=None
        if args.apply:
            import calendar
            floor=calendar.timegm(time.strptime(recovery['oldest_retained_generation'],'%Y%m%dT%H%M%SZ'))
            if not 0<floor<=recovery['created_at']:raise RuntimeError('invalid backup floor')
            evidence=json.loads((args.state_dir/'evidence-recovery-verified.json').read_text())
            if not evidence.get('full_offhost_readback_verified'):raise RuntimeError('evidence recovery archive required')
        env=effective_service_environment('runr-api-candidate.service')
        client=boto3.client('s3',endpoint_url=env['S3_ENDPOINT_URL'],
            aws_access_key_id=env['S3_ACCESS_KEY_ID'],aws_secret_access_key=env['S3_SECRET_ACCESS_KEY'],
            region_name=env.get('S3_REGION','auto'),config=Config(
                signature_version='s3v4',s3={'addressing_style':'path'},
                connect_timeout=5,read_timeout=30,retries={'max_attempts':2}))
        receipt=collect_evidence_garbage(args.db,client,env['S3_BUCKET'],
            apply=args.apply,max_seconds=args.max_seconds,cursor_path=args.state_dir/'object-cursor.json',recovery_floor=floor)
        receipt['oldest_backup_start']=floor
    else:
        receipt=prune_operational_files(apply=args.apply)
    if args.apply:
        verify_history(args.db)
        if args.mode=='files':
            footprint(args.state_dir)
            for key,part in list(receipt.items()):
                if isinstance(part,dict) and 'directories' in part:
                    receipt[key]={'deleted_directories':len(part['directories'])}
                elif isinstance(part,list):
                    receipt[key]=len(part)
        receipt.update(reclaimed_bytes=shutil.disk_usage(args.state_dir).free-free_before)
    receipt.update(mode=args.mode,finished_at=time.time(),apply=args.apply)
    target=args.state_dir/(args.mode+('-latest.json' if args.apply else '-dry.json'));temporary=target.with_suffix('.tmp')
    temporary.write_text(json.dumps(receipt,indent=2));temporary.replace(target)
    print(json.dumps(receipt),flush=True)


if __name__=='__main__':main()
