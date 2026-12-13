"""Publish eligible focus jobs with or without AI summaries through the existing gate."""
import argparse,os,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.repositories.sqlite_acquisition import SqliteAcquisitionStore
from backend.repositories.catalog_experience_ceiling import enforce
from backend.repositories.catalog_student_scope import enforce as enforce_students
def main():
    p=argparse.ArgumentParser();p.add_argument('--db',type=Path,required=True);p.add_argument('--max-batches',type=int,default=20);a=p.parse_args()
    os.environ['RUNR_EMPLOYER_FOCUS_ONLY']='1'
    os.environ['RUNR_SOURCE_PUBLICATION']='1'
    store=SqliteAcquisitionStore(a.db,initialize=False)
    students=enforce_students(store,apply=True)
    if students['removed']:print(json.dumps({'student_scope':students}),flush=True)
    ceiling=enforce(store,apply=True)
    if ceiling['removed']:print(json.dumps({'experience_ceiling':ceiling}),flush=True)
    with store._connect() as conn:
        row=conn.execute('SELECT policy_version FROM acquisition_publications WHERE publication_id=(SELECT publication_id FROM acquisition_publication_head WHERE head_id=1)').fetchone()
        policy=row['policy_version'] if row else 'publication_policy_v1'
    for _ in range(a.max_batches):
        result=store.publish_pending_catalog_jobs(batch_size=100,policy_version=policy)
        print(json.dumps(result),flush=True)
        if not result.get('processed'):break
    ceiling=enforce(store,apply=True)
    if ceiling['removed']:print(json.dumps({'experience_ceiling':ceiling}),flush=True)
    students=enforce_students(store,apply=True)
    if students['removed']:print(json.dumps({'student_scope':students}),flush=True)
if __name__=='__main__':main()
