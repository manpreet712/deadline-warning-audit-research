"""Replay fixed measurements from the released synthetic HTTP records using Python 3.12.
Standard library only. No experiment, network access, or Docker is required.
"""
from collections import Counter, defaultdict
from pathlib import Path
import csv, hashlib, io, json, statistics, subprocess, sys, zipfile

HERE=Path(__file__).resolve().parent
MS=1_000_000
C,R,U='control','reactive','upstream'
POL=[C,R,U]
GROUPS=['A10','A15','B10','B15']
PATS=['early','later','brief','direct','gradual','dense','cancel','thin','cheap','single']
def require(x,why):
    if not x: raise ValueError(why)
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path):
    with path.open(newline='') as f:return list(csv.DictReader(f))
def render(rows):
    buf=io.StringIO()
    w=csv.DictWriter(buf,fieldnames=list(rows[0]),lineterminator='\n')
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode()
def number(r,k):return int(r[k]) if r[k] else -10**15
def match(rows,**where):return [r for r in rows if all(r[k]==v for k,v in where.items())]
def group(r):return r['host']+r['quota']
def total(rows,k):return sum(int(r[k] or 0) for r in rows)
def quantile(vals,q):return sorted(vals)[(len(vals)*q+99)//100-1]
def stats(src):
    out={}
    obs=read(src/'Hybrid-Episodes.csv')
    report=[]
    for family in ['all','stable','changes','streams']:
        for rule,delay in [('book',0),('pending',0),('hybrid',0),('first_extra',0),('unchecked',300),('hybrid',300),('hybrid',600)]:
            rows=[r for r in obs if r['rule']==rule and int(r['delay_ms'])==delay and family in ('all',r['panel'])]
            fail=match(rows,state='onset')
            clear=match(rows,state='clear')
            require(len(rows)==len(fail)+len(clear),'unexpected historical exclusion')
            report.append(dict(family=family,rule=rule,delay_ms=delay,affected=len(fail),clear=len(clear),
                timely=sum(number(x,'lead_ns')>=2000*MS for x in fail),
                false_starts=sum(bool(x['alert_ns']) for x in clear),
                false_commits=sum(bool(x['commit_ns']) for x in clear),
                short=sum(bool(x['alert_ns']) and number(x,'lead_ns')<2000*MS for x in fail),
                silent=sum(not x['alert_ns'] for x in fail)))
    # Recompute the shadow two-stage sensitivity and the separate per-group decisions.
    groups=[]
    for panel in ['stable','changes','streams']:
        for hq in GROUPS:
            rows=[r for r in obs if group(r)==hq and r['rule']=='hybrid' and r['panel']==panel and int(r['delay_ms'])==0]
            fail=match(rows,state='onset')
            clear=match(rows,state='clear')
            require(min(len(clear),len(fail))>=5,'ineligible shadow group')
            early=sum(number(x,'lead_ns')>=2000*MS for x in fail)
            false=sum(bool(x['alert_ns']) for x in clear)
            fc=sum(bool(x['commit_ns']) for x in clear)
            rec=dict(family=panel,group=hq,affected=len(fail),clear=len(clear),timely=early,false_starts=false,
                     first_pass=int(early*5>=len(fail)*4 and false*10<=len(clear)),false_commit=fc)
            for l in [2000,750]:
                n=sum(number(x,'lead_ns')>=l*MS and number(x,'final_lead_ns')>=500*MS for x in fail)
                rec['joint_'+str(l)]=n
                rec['pass_'+str(l)]=int(5*n>=4*len(fail) and 10*fc<=len(clear))
            groups.append(rec)
    require([total(groups,k) for k in ['first_pass','joint_750','pass_750','false_commit']]==[4,116,11,1],'shadow sensitivity')
    out['shadow-groups.csv']=groups
    out['shadow.csv']=report
    sudden=[int(r['immediate_lead_ns']) for r in read(src/'Hybrid-Lead.csv') if r['pattern'] in ('surprise','late_surge')]
    require(len(sudden)==32 and max(sudden)<1400*MS,'dispatch bound')
    arm=read(src/'Action-Episodes.csv')
    life=read(src/'Action-Lifecycle.csv')
    require(len(arm)==360 and len(life)==180,'cohort sizes')
    # Read the independent event journal. Recalculate the request outcomes without trusting score flags.
    ref=defaultdict(dict)
    for h in 'AB':
        with zipfile.ZipFile(src/'action-http'/f'action-evidence-{h}.zip') as z:
            for line in z.read('raw/events.jsonl').splitlines():
                ep,kind,v=json.loads(line)
                if kind!='receipt':continue
                key=(ep,v['slot'])
                require(v['arm'] not in ref[key],'repeated receipt')
                ref[key][v['arm']]=v
    require(len(ref)==5400,'missing request')
    counts=Counter()
    joins=Counter()
    lags=[]
    for (ep,job),d in ref.items():
        require(set(d)==set(POL) and len({(v['due'],v['n']) for v in d.values()})==1,'schedule mismatch')
        hit={}
        for a,v in d.items():
            lags.append(v['sent']-v['due'])
            hit[a]=v['received']-v['due']>=3000*MS
            counts[ep,a,'planned']+=hit[a]
            counts[ep,a,'sent']+=v['received']-v['sent']>=3000*MS
        joins[ep,hit[R],hit[U]]+=1
    require(0<=min(lags) and max(lags)<100*MS,'dispatch lag')
    for r in arm:
        require(counts[r['ep'],r['arm'],'planned']==int(r['crossings']),'receipt mismatch')
    pairs=[]
    for ep in sorted({r['ep'] for r in arm}):
        t=match(arm,ep=ep)
        require(len(t)==3 and len({r['pattern'] for r in t})==1,'triplet')
        rec=dict(ep=ep,group=group(t[0]),block=int(t[0]['wave'])//10+1,pattern=t[0]['pattern'])
        for a in POL:
            rec[a]=counts[ep,a,'planned']
            rec[a+'_sent']=counts[ep,a,'sent']
        rec.update(reactive_only=joins[ep,True,False],upstream_only=joins[ep,False,True],
                   both_miss=joins[ep,True,True],neither_miss=joins[ep,False,False],delta=rec[U]-rec[R])
        require(rec['delta']==rec['upstream_only']-rec['reactive_only'],'slot accounting')
        pairs.append(rec)
    cu=match(read(src/'Action-Pairs.csv'),baseline=C,alternative=U)
    require((total(cu,'avoided'),total(cu,'new'))==(528,37),'control contrast')
    require(len(match(life,arm=U,source='queue'))==84,'queue trigger count')
    require(not any(int(x['routed']) for x in arm if x['pattern']=='direct'),'direct workload routing')
    require(sum(int(x['routed'])>0 and x['control_crossings']=='0' and x['pattern']=='thin' and group(x)=='A15' for x in arm)==3,'false route group')
    out['workload-pairs.csv']=pairs
    compare=[]
    for axis,levels in [('all',['all']),('group',GROUPS),('pattern',PATS),('block',[1,2,3]),('omit',PATS)]:
        for level in levels:
            rs=pairs if axis=='all' else [r for r in pairs if r['pattern']!=level] if axis=='omit' else match(pairs,**{axis:level})
            item=dict(axis=axis,level=level,n=len(rs))
            for key in [*POL,'control_sent','reactive_sent','upstream_sent','delta','reactive_only','upstream_only','both_miss','neither_miss']:
                item[key]=total(rs,key)
            item.update(fewer=sum(r['delta']<0 for r in rs),equal=sum(r['delta']==0 for r in rs),
                        more=sum(r['delta']>0 for r in rs),control_fail=sum(r[C]>0 for r in rs))
            for a in [R,U]:
                item[a+'_cleared']=sum(r[C]>0 and not r[a] for r in rs)
                item[a+'_harm']=sum(r[C]==0 and r[a]>0 for r in rs)
            compare.append(item)
    out['outcomes.csv']=compare
    # The alternate expiry anchor and all cross-tabs below are retrospective, not new trials.
    metrics=[]
    block=[]
    for g in ['all']+GROUPS:
        for a in (R,U):
            rs=[r for r in arm if r['arm']==a and g in ('all',group(r))]
            fail=[r for r in rs if int(r['control_crossings'])>0]
            clear=match(rs,control_crossings='0')
            acts=[r for r in life if r['arm']==a and g in ('all',group(r))]
            times=[int(r['preparation_ns']) for r in acts]
            ready=quantile(times,95)
            block.append(dict(group=g,arm=a,starts=len(times),within_750=sum(t<=750*MS for t in times),
                min_ns=min(times),p50_ns=quantile(times,50),p95_ns=ready,max_ns=max(times),
                occupied_ns=total(acts,'span_ns'),health_fraction=round(total(acts,'health_ns')/sum(times),6),
                starts_used=sum(int(x['routed'])>0 for x in acts),jobs_routed=total(acts,'routed'),
                unused_span_ns=total(match(acts,routed='0'),'span_ns'),stopped=sum(x['state']=='exited false 0 0' for x in acts),
                canceled=total(acts,'canceled'),cancel_routed=total(match(acts,canceled='1'),'routed'),
                cancel_span_ns=total(match(acts,canceled='1'),'span_ns'),cancel_median_ns=statistics.median(int(r['stop_ns']) for r in match(acts,canceled='1')) if a==U else '',
                early=sum(number(x,'ready_before_release_ns')>0 for x in acts)))
            for offset,anchor in [(0,'scheduled'),(3000,'expiry')]:
                for budget in [2000,750]:
                    pos=[x for x in fail if number(x,'decision_lead_ns')>=(budget-offset)*MS]
                    both=[x for x in pos if number(x,'commit_lead_ns')>=(500-offset)*MS]
                    fa=sum(bool(x['prepare_ns']) for x in clear)
                    fr=sum(int(x['routed'])>0 for x in clear)
                    require(min(len(fail),len(clear))>=5,'insufficient sample')
                    metrics.append(dict(group=g,arm=a,reference=anchor,lead_ms=budget,affected=len(fail),clear=len(clear),
                        timely=len(pos),both=len(both),false_start=fa,false_route=fr,
                        ready_before=sum(number(x,'ready_lead_ns')>=-offset*MS for x in fail),
                        routed_before=sum(number(x,'commit_lead_ns')>=-offset*MS for x in fail),
                        ever_routed=sum(int(x['routed'])>0 for x in fail),
                        cleared_both=sum(x['crossings']=='0' for x in both),
                        cleared_other=sum(x['crossings']=='0' and x not in both for x in fail),
                        warning_pass=int(5*len(pos)>=4*len(fail) and 10*fa<=len(clear)),
                        joint_pass=int(5*len(both)>=4*len(fail) and 10*fr<=len(clear))))
    out['lifecycle.csv']=block
    out['timing.csv']=metrics
    out['examples.csv']=[r for r in arm if r['ep'] in ('A-00-10','A-01-15')]
    return out

def check_provenance():
    expected={(c,h) for c in ('action','hybrid') for h in 'AB'}
    for rec in read(HERE/'provenance.csv'):
        c,h=rec['collection'],rec['group']
        require((c,h) in expected,'unexpected or duplicate host')
        expected.remove((c,h))
        p=HERE/'evidence'/(c+'-http')/f'{c}-evidence-{h}.zip'
        require(rec['released_zip_sha256']==sha(p),'released archive hash')
        with zipfile.ZipFile(p) as archive:
            for stem in ('events','lock','complete'):
                name='raw/'+stem+('.jsonl' if stem=='events' else '.json')
                require(rec['original_'+stem+'_sha256']==hashlib.sha256(archive.read(name)).hexdigest(),
                        'changed scientific record '+name)
    require(not expected,'missing host')
    print('Verified all four event journals, locks and completion records.',flush=True)

def main():
    """Verify all released inputs and compare the reconstructed tables."""
    if not (HERE/'evidence').is_dir() and (HERE/'evidence-bundle.zip').is_file():
        sys.exit('Expand the evidence first with python3 -m zipfile -e evidence-bundle.zip .')
    manifest=HERE/'SHA256SUMS'
    entries=manifest.read_text(encoding='utf-8').splitlines()
    for line in entries:
        expected,name=line.split('  ',1)
        p=(HERE/name).resolve()
        require(p.is_relative_to(HERE) and sha(p)==expected,'checksum mismatch '+name)
    print('Package checksums verified:',len(entries),flush=True)
    check_provenance()
    src=HERE/'evidence'
    for script in ('hybrid-http/test_hybrid.py','action-http/test_action.py',
                   'check_hybrid.py','check_action.py'):
        subprocess.run([sys.executable,'-I','-B',script],cwd=src,check=True)
    for name,rows in stats(src).items():
        require(render(rows)==(HERE/'analysis'/name).read_bytes(),'paper summary mismatch '+name)
        print('Verified',name,len(rows),'rows')
    for script in ('test_diagnostics.py','diagnostics.py','test_robustness.py','robustness.py'):
        subprocess.run([sys.executable,'-I','-B',script],cwd=HERE,check=True)
    subprocess.run([sys.executable, '-I', '-B', 'test_benchmark.py'], cwd=HERE, check=True)
    subprocess.run([sys.executable, '-I', '-B', 'benchmark.py', 'verify', 'results'],
                   cwd=HERE, check=True)
    print('PASS. Two HTTP studies, 20 analysis tables and 120 isolated starts verified offline.')

if __name__=='__main__':
    main()
