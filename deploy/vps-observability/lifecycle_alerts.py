"""Publish bounded lifecycle alerts into the existing owner folder and receiver."""
from pathlib import Path
import copy
import requests
import argparse

ORIGIN='https://pluckyhovercraft81.grafana.net'
API=ORIGIN+'/api/v1/provisioning/alert-rules'
PROM='https://prometheus-prod-65-prod-eu-west-2.grafana.net/api/prom/api/v1/query'
FRESH='(time()-runr_e2e_observer_timestamp_seconds < 300)'
# Short spikes do not page the owner. Missing exporter data has one dedicated rule.
RULES={
 'sections':('Lifecycle stage instrumentation unavailable','10m',
             '(min(runr_e2e_section_up) == bool 0) + (count(runr_e2e_section_up)< bool 22) or absent(runr_e2e_section_up)',
             'Inspect the failed observer section before interpreting lifecycle totals or publishing.'),

 'enrichment':('Enrichment credit check failed or payment required','15m',
               '(runr_e2e_enrichment_held == bool 1) or absent(runr_e2e_enrichment_held)',
               'Check OpenRouter credit balance, worker binding and service logs. Pending versions remain queued.'),
 'observer':('Lifecycle telemetry older than five minutes','5m',
             '(time()-runr_e2e_observer_timestamp_seconds > bool 300) or absent(runr_e2e_observer_timestamp_seconds)',
             'Check runr-e2e-observer.timer, Alloy and remote write. Ignore old stage samples.'),
 'stall':('Priority acquisition or publication stalled','20m',
          '(min(runr_e2e_timer_active{component=~"priority-employer|acquisition-publisher|job-availability"}) == bool 0) + (time()-max(runr_e2e_last_useful_seconds) > bool 14400)',
          'Check the priority flock, current employer round and service exits. Legacy employer and LinkedIn pauses are excluded.'),
 'delivery':('Unacknowledged employer batch over one hour','5m',
             '(time()-runr_e2e_outbox_since_seconds > bool 3600) or (runr_e2e_outbox_batches * 0)',
             'Inspect the importer and disk reserve before replay. Never clear a pending batch manually.'),
 'growth':('Publication backlog growing for one hour','20m',
           'delta(runr_e2e_publication_queue_jobs{state="pending"}[1h]) > bool 500',
           'More than five publication batches accumulated. Inspect enrichment eligibility and publisher progress.'),
 'failures':('At least one fifth of attempted employers failed','20m',
             'sum(runr_e2e_employer_round_employers{state="failed"}) / clamp_min(sum(runr_e2e_employer_round_employers{state=~"failed|completed"}),50) >= bool 0.2',
             'At least ten failures. Check source outcomes and throttle counts before retrying.'),
 'repeat':('Recurring employer failures across two attempts','20m',
           'max(runr_e2e_repeat_employers{measure="failed_twice"}) / clamp_min(max(runr_e2e_repeat_employers{measure="paired"}),100) >= bool 0.1',
           'At least 10 employers and 10% of pairs failed twice in 24 hours. Check unproven zero counts, blocked boards and collector errors. Do not infer removal.'),
 'backup':('Off-host catalog recovery proof missing or older than 36 hours','30m',
           '(time()-min(runr_e2e_recovery_seconds) > bool 129600) + (count(runr_e2e_recovery_seconds) < bool 2) or absent(runr_e2e_recovery_seconds)',
           'Check the VPS backup and Runr Verified Offsite Backups task. Require restored database and evidence verification before advancing retention.'),
 'proxy':('Less than 70 percent of listed routes eligible','15m',
          '(max(runr_e2e_collector_pool{measure="eligible"}) / clamp_min(max(runr_e2e_collector_pool{measure="listed"}),1) < bool 0.7) and on() (time()-max(runr_e2e_collector_seconds)<1800)',
          'Check pool refresh, proxy authentication and quarantine. Target throttles are separate.'),
 'sweep':('Retention missing or overdue','15m',
          '(time()-min(runr_e2e_sweep_seconds) > bool 10800) + (count(runr_e2e_sweep_seconds)< bool 3) or absent(runr_e2e_sweep_seconds)',
          'Check files, database and objects timers and current recovery proof. Three hours allows two hourly attempts.'),
 'capacity':('Collection near its disk or storage limit','10m',
             '(min(runr_e2e_collection_margin_bytes{store=~"catalog|objects|exports"}) < bool 1073741824) + (min(runr_e2e_collection_margin_bytes{store="collections"}) < bool 134217728) + (min(runr_e2e_collection_margin_bytes{store="reserve"}) < bool 8589934592) or absent(runr_e2e_collection_margin_bytes)',
             'Inspect the limiting store, active locks and backup acknowledgments. Collection stops at zero remaining margin.'),
 'reserve':('Critical customer disk reserve below 16 GiB','2m',
            'runr_e2e_disk_bytes{measure="free"} < bool 17179869184',
            'Review growth, WAL and backup headroom. Collection requires 48 GiB or two catalog copies plus 10 GiB, whichever is larger. Check for unrelated disk growth.'),
 'history':('Application vacancy snapshot missing','2m',
            '(runr_e2e_history_records{measure="missing"} > bool 0) or absent(runr_e2e_history_records{measure="missing"})',
            'Stop retention and verify owned references and the latest off-host restore.'),
}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--publish',action='store_true')
    parser.add_argument('--add-only',action='store_true',help='Install missing rules without rewriting existing ones')
    args=parser.parse_args()
    config=Path('user_config')
    headers={'Authorization':'Bearer '+(config/'grafana-dashboard-editor-token.txt').read_text().strip(),
             'X-Disable-Provenance':'true'}
    auth=('3614732',(config/'grafana-cloud-observer-read-token.txt').read_text().strip())
    session=requests.Session()
    def read():
        result=session.get(API,headers=headers,timeout=20)
        result.raise_for_status()
        return {r['uid']:r for r in result.json()}
    existing=read()
    template=existing['runr-vps-observer']
    pending=[]
    for key,(title,delay,expr,message) in RULES.items():
        uid='runr-astra-'+key
        rule={k:copy.deepcopy(template[k]) for k in ('folderUID','condition','data','notification_settings')}
        if key!='observer':expr=f'({expr}) and on() {FRESH}'
        r=session.get(PROM,params={'query':expr},auth=auth,timeout=20)
        r.raise_for_status()
        rule['data'][0]['model']['expr']=expr
        rule.update(uid=uid,ruleGroup='Runr lifecycle',title=title,noDataState='Alerting' if key=='observer' else 'OK',
                    execErrState='Alerting',labels={'runr_scope':'lifecycle','severity':'critical' if key in ('history','observer','reserve') else 'warning'},
                    annotations={'summary':title,'description':message+' '+ORIGIN+'/d/runr-e2e-jobs'})
        rule['for']=delay
        pending.append(rule)
    if args.publish:
        for rule in pending:
            uid=rule['uid']
            if uid in existing:
                if args.add_only:
                    continue
                r=session.put(API+'/'+uid,json=rule,headers=headers,timeout=20)
            else:r=session.post(API,json=rule,headers=headers,timeout=20)
            print(uid,r.status_code,flush=True)
            r.raise_for_status()
        existing=read()
        for rule in pending:
            actual=existing[rule['uid']]
            assert not actual.get('isPaused') and actual['data'][0]['model']['expr']==rule['data'][0]['model']['expr']
    print('validated',len(pending))


if __name__=='__main__':main()
