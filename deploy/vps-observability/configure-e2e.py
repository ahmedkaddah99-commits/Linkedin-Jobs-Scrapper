"""Build, validate, and version-check the existing Grafana E2E dashboard."""
import argparse
import json
from pathlib import Path
import requests

ROOT = Path(__file__).parent
ORIGIN = 'https://pluckyhovercraft81.grafana.net'
UID = 'runr-e2e-jobs'
PROM = 'grafanacloud-prom'
QUERY = 'https://prometheus-prod-65-prod-eu-west-2.grafana.net/api/prom/api/v1/query'
FRESH = '(time()-runr_e2e_observer_timestamp_seconds < 300)'


def build():
    panels = []
    y = 0

    def row(title):
        nonlocal y
        panels.append(dict(type='row', title=title, id=len(panels)+1, collapsed=False,
                           gridPos=dict(x=0,y=y,w=24,h=1)))
        y += 1

    def pair(*items):
        nonlocal y
        for index,(title,stage,expr,unit,legend) in enumerate(items):
            if stage:
                expr = f'({expr}) and on(instance) {FRESH} and on(instance) (runr_e2e_section_up{{stage="{stage}"}} == 1)'
                if stage in ('collector','transport'):
                    name = 'collector' if stage == 'collector' else 'probe'
                    expr += f' and on(instance) (time()-runr_e2e_{name}_seconds < 1800)'
            ds=dict(type='prometheus',uid=PROM)
            panels.append(dict(id=len(panels)+1,type='stat',title=title,
                description=title+'. Latest sample per series, refreshed each minute. '
                    +('Requires a successful stage and observer under five minutes old. ' if stage else 'Check age before interpreting results. ')
                    +('Latest batch expires after 30 minutes. ' if stage in ('collector','transport') else '')
                    +'Missing groups have no reported data.',
                gridPos=dict(x=index*12,y=y,w=24//len(items),h=5),datasource=ds,
                targets=[dict(refId='A',expr=expr,legendFormat=legend,instant=True,range=False,datasource=ds)],
                fieldConfig=dict(defaults=dict(unit=unit,noValue='Missing or stale',decimals=3 if unit=='currencyUSD' else 1 if unit=='s' else 0),overrides=[]),
                options=dict(colorMode='none',graphMode='none',textMode='value_and_name',
                    reduceOptions=dict(calcs=['last'],fields='',values=False))))
        y += 5

    def metric(title,section,name,label='',unit='short'):
        return title,section,'runr_e2e_'+name,unit,('{{'+label+'}}' if label else title)

    def age(title,section,name,label=''):
        return title,section,'time()-runr_e2e_'+name,'s',('{{'+label+'}}' if label else title)

    row('01  Discovery and worker health')
    pair(age('Observer age · stale after 5 minutes','','observer_timestamp_seconds'),
         ('Latest checks · 1 OK / 0 failed','',f'runr_e2e_section_up and on(instance) {FRESH}','short','{{stage}}'))
    pair(metric('Owner pause · 1 paused','operations','owner_pause','source'),
         metric('Timer running · 1 active','operations','timer_active','component'))
    pair(metric('Enabled priority employers','employer_rounds','priority_employers'),
         age('Last employer yielding usable jobs','operations','last_useful_seconds'))
    pair(metric('Current round employers by state','employer_rounds','employer_round_employers','state'),
         metric('Current round outcomes by employer','employer_rounds','employer_round_outcomes','state'))
    pair(metric('Last finished round duration','employer_rounds','employer_round_last_duration_seconds','','s'),
         metric('Current round elapsed','employer_rounds','employer_round_elapsed_seconds','','s'))
    pair(metric('Last two settled attempts per enabled employer in 24h - unproven zeros included in failures',
                'employer_rounds','repeat_employers','measure'))
    row('02  Collection and detail requests')
    pair(metric('Latest employer batch · actual HTTP attempts','collector','collector_attempts','measure'),
         metric('Latest batch · eligible routes are untested or healthy','collector','collector_pool','measure'))
    pair(metric('Latest batch · wire payload','collector','collector_bytes','','bytes'),
         metric('Latest batch · maximum wait before settlement','collector','ready_lag_seconds','','s'))
    row('03  Deduplication and admission')
    pair(metric('Round yield · repeated observations possible','employer_rounds','employer_round_yield','measure'),
         metric('Current rejection reasons · may overlap','gate','gate_reasons','reason'))
    row('04  Enrichment')
    pair(metric('Published current versions by processing state','enrichment','enrichment_jobs','state'),
         metric('AI calls today · UTC','budget','ai_calls_today','state'))
    pair(metric('Provider hold - 1 blocked / 0 available','provider','enrichment_held','reason'),
         metric('Recorded today - USD, UTC','budget','ai_recorded_cost_dollars_today','state','currencyUSD'))
    pair(metric('Active current versions in enrichment','operations','active_enrichment_jobs','state'),
         age('Oldest unfinished active version since creation','operations','waiting_version_seconds','state'))
    pair(metric('Settled employers with focused jobs in the last hour','operations','delivery_last_hour','measure'),
         metric('Published jobs by current version summary storage','enrichment','published_summary_coverage','state'))
    pair(metric('Enrichment USD this UTC month - remaining includes outstanding holds','budget','ai_month_dollars','measure','currencyUSD'))
    row('05  Durable handoff and publication queue')
    pair(metric('Unacknowledged employer batches','outbox','outbox_batches'),
         metric('Pending delivery body size','outbox','outbox_bytes','','bytes'))
    pair(age('Oldest unacknowledged batch · absent if empty','outbox','outbox_since_seconds'),
         metric('Current publication decisions','catalog','publication_queue_jobs','state'))
    pair(age('Oldest pending evaluation · absent if empty','operations','oldest_pending_seconds'),
         metric('Last service result · 1 failed','resources','service_failed','component'))
    row('06  Publication and customer visibility')
    pair(metric('Current publication members','catalog','published_jobs'),
         metric('Discoverable through serving query','visibility','customer_query_jobs'))
    row('07  Employer removal and reopening')
    pair(metric('Current members plus retained closures','availability','job_availability_jobs','state'),
         metric('Canonical identities by lifecycle','catalog','catalog_jobs','state'))
    pair(metric('Last vacancy checks · actual requests','transport','probe_attempts','measure'),
         metric('Last vacancy checks · route pool','transport','proxy_members','measure'))
    row('08  Application history')
    pair(metric('Owned references, unique versions and broken links','history','history_records','measure'),
         age('Last vacancy check batch','transport','probe_seconds'))
    row('09  Retention and recovery')
    pair(age('Age of successful applied sweep','operations','sweep_seconds','store'),
         metric('Last applied sweep · net space reclaimed','operations','sweep_bytes','store','bytes'))
    pair(metric('Database allocation','storage','database_allocated_bytes','store','bytes'),
         metric('SQLite WAL','storage','database_wal_bytes','store','bytes'))
    pair(metric('Volume capacity','storage','disk_bytes','measure','bytes'),
         age('Restored backup · creation and verification age','recovery','recovery_seconds','measure'))
    pair(metric('Measured local storage','footprint','footprint_bytes','store','bytes'),
         ('Root disk growth over 1 hour','storage','delta(runr_e2e_disk_bytes{measure="used"}[1h])','bytes','Net change'))
    pair(metric('Collection headroom by limit (bytes, zero holds collection)','footprint','collection_margin_bytes','store','bytes'),
         metric('Service condition skipped (1 means held)','resources','service_condition_skip','component'))
    pair(age('Storage measurement age - hourly operations and daily releases','footprint','inventory_seconds','store'))
    pair(metric('Terminal jobs released in last completed DB pass','operations','terminal_released'),
         metric('Last object sweep window (object counts)','operations','object_sweep','measure'))
    return dict(uid=UID,title='Runr · Acquisition lifecycle',schemaVersion=39,timezone='browser',
                refresh='1m',time={'from':'now-1h','to':'now'},tags=['runr','e2e','vps'],panels=panels)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--publish-version',type=int)
    parser.add_argument('--verify',action='store_true')
    args=parser.parse_args()
    dashboard=build()
    (ROOT/'e2e-dashboard.json').write_text(json.dumps(dashboard,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    if not (args.verify or args.publish_version):return
    config=Path('user_config')
    auth=('3614732',(config/'grafana-cloud-observer-read-token.txt').read_text().strip())
    headers={'Authorization':'Bearer '+(config/'grafana-dashboard-editor-token.txt').read_text().strip()}
    session=requests.Session()
    def read():
        r=session.get(ORIGIN+'/api/dashboards/uid/'+UID,headers=headers,timeout=20)
        r.raise_for_status()
        return r.json()
    live=read()
    checks=[]
    for panel in dashboard['panels']:
        if not panel.get('targets'):continue
        r=session.get(QUERY,params={'query':panel['targets'][0]['expr']},auth=auth,timeout=20)
        r.raise_for_status()
        checks.append((panel['title'],len(r.json()['data']['result'])))
    print(json.dumps(checks),flush=True)
    if args.publish_version:
        if live['dashboard']['version']!=args.publish_version:raise RuntimeError('Grafana changed')
        dashboard.update(id=live['dashboard']['id'],version=args.publish_version)
        r=session.post(ORIGIN+'/api/dashboards/db',headers=headers,timeout=20,
                       json=dict(dashboard=dashboard,folderUid=live['meta'].get('folderUid',''),
                                 overwrite=False,message='Bounded acquisition, closure, history and recovery'))
        r.raise_for_status()
        print(r.json()['url'])
        live=read()
        assert [p.get('targets') for p in dashboard['panels']]==[p.get('targets') for p in live['dashboard']['panels']]
    print(live['dashboard']['version'])


if __name__=='__main__':
    main()
