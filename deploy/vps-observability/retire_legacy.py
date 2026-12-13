"""Preserve bookmarks and Grafana revisions, retire pre-lifecycle queries."""
from pathlib import Path
import requests

session=requests.Session()
token=Path('user_config/grafana-dashboard-editor-token.txt').read_text().strip()
session.headers.update({'Authorization':'Bearer '+token,'X-Disable-Provenance':'true'})
def api(method,path,**kwargs):
    r=session.request(method,'https://pluckyhovercraft81.grafana.net/api/'+path,timeout=20,**kwargs)
    r.raise_for_status()
    return r.json() if r.content else None

rules='v1/provisioning/alert-rules'
current={r['uid']:r for r in api('GET',rules)}
assert all(not current['runr-astra-'+name]['isPaused'] for name in
           ['observer','stall','growth','sections','failures','sweep','history'])
target=api('GET','dashboards/uid/runr-e2e-jobs')
assert target['dashboard']['version']>=10
for uid,version in [('runr-vps-acquisition',2),('runr-data-pipeline',11)]:
    path='dashboards/uid/'+uid
    d=api('GET',path)
    dash=d['dashboard']
    if dash['title'].startswith('Moved '):continue
    assert dash['version']==version
    title='Moved to Runr acquisition lifecycle ('+uid+')'
    dash.update(title=title,refresh='',templating={'list':[]},links=[],panels=[{
        'id':1,'type':'text','title':'Acquisition monitoring moved','gridPos':{'x':0,'y':0,'w':24,'h':6},
        'options':{'mode':'markdown','content':'[Open acquisition lifecycle]('+target['meta']['url']+
        ') for current counts and retention. [Open Software Health](/d/runr-software-health) for host and API diagnostics.'}}])
    api('POST','dashboards/db',json={'dashboard':dash,'folderUid':d['meta']['folderUid'],
        'overwrite':False,'message':'Replace retired aggregate exporter with lifecycle dashboard'})
    assert api('GET',path)['dashboard']['title']==title
    print(uid,'redirect panel verified',flush=True)
for name in 'observer timer receipt failed partial catalog publication runtime backlog'.split():
    uid='runr-vps-'+name
    r=current[uid]
    if r['isPaused']:continue
    r['isPaused']=True
    api('PUT',rules+'/'+uid,json=r)
    assert api('GET',rules+'/'+uid)['isPaused']
    print(uid,'paused',flush=True)
