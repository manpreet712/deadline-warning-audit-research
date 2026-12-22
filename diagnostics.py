"""Retrospective, read-only analyses. Uses the recorded journal, not the paper's CSV scores."""
import csv
import io
import json
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

MS = 1_000_000
D, L, K = 3000 * MS, 2000 * MS, 500 * MS
C, R, U = 'control', 'reactive', 'upstream'
POLICIES = C, R, U
ROOT = Path(__file__).resolve().parent

def require(ok, message):
    if not ok:
        raise ValueError(message)

def stage(v, w, h, c, lead=L, margin=K):
    """All inputs are leads in ns. An absent milestone has no lead."""
    obs = [x for x in [v, w, h, c] if x is not None]
    require(obs == [v, w, h, c][:len(obs)] and obs == sorted(obs, reverse=True),
            'invalid event chain')
    for label, t, floor in [('visibility', v, lead), ('decision', w, lead),
                            ('probe', h, margin), ('send', c, margin)]:
        if t is None or t < floor:
            return label
    return 'joint'

def check_cancellations(plan):
    # Match the information available at publication within a host and quota.
    for q in (10,15):
        early = [c['edits'] for c in plan if c['q']==q and c['pattern']=='early']
        cancel = [c['edits'] for c in plan if c['q']==q and c['pattern']=='cancel']
        require(len(early) == len(cancel) == 3, 'cancellation design')
        first = early[0][0]
        require(first[:2] == [-1500, 'put'] and len(first[2]) == 10, 'initial batch')
        require(all(edits == [first] for edits in early), 'early batch differs')
        require(all(edits == [first, [-250, 'cancel', []]] for edits in cancel),
                'withdrawal differs')

def rows(root):
    for host in 'AB':
        with zipfile.ZipFile(root/'evidence'/'action-http'/f'action-evidence-{host}.zip') as f:
            plan = json.loads(f.read('raw/plan.json'))
            check_cancellations(plan)
            log = defaultdict(lambda: defaultdict(list))
            for line in f.read('raw/events.jsonl').splitlines():
                ep, kind, msg = json.loads(line)
                log[ep][kind].append(msg)
        require(len(plan) == len(log) == 60, 'incomplete host')
        for case in plan:
            ep = case['ep']
            events = log.pop(ep)
            origin, = events['begin']
            (_, starts), = events['end']
            jobs = defaultdict(dict)
            for row in events['receipt']:
                key, arm = row['slot'], row['arm']
                require(arm in POLICIES and arm not in jobs[key], 'duplicate or unknown arm')
                jobs[key][arm] = row
            miss = defaultdict(set)
            route = defaultdict(list)
            for j, peers in jobs.items():
                require(set(peers) == set(POLICIES) and len({(r['due'],r['n']) for r in peers.values()}) == 1,
                        'mismatched work')
                for a,r in peers.items():
                    if r['received'] - r['due'] >= D:
                        miss[a].add(j)
                    if r['w'] != case['base'][a]:
                        require(j >= 50 and a in (R,U) and r['w'] == case['spare'][a], 'invalid route')
                        route[a].append(r['sent'])
            ids = {j for j in jobs if j < 50}
            require(ids == set(range(35)), 'light roster')
            onset = min((jobs[j][C]['due'] for j in miss[C]), default=None)
            rec = dict(ep=ep, group=host+str(case['q']), wave=case['wave'], pattern=case['pattern'],
                       affected=int(onset is not None), jobs=len(jobs), onset_ns=None if onset is None else onset-origin)
            for tag, slots in [('light', ids), ('extra', set(jobs)-ids)]:
                rec[tag+'_n'] = len(slots)
                for a in POLICIES:
                    rec[tag+'_'+a] = len(miss[a] & slots)
                rec[tag+'_r_only'] = len((miss[R] - miss[U]) & slots)
                rec[tag+'_u_only'] = len((miss[U] - miss[R]) & slots)
            rec['delta'] = len(miss[U])-len(miss[R])
            for a, op in [(R,'release'), (U,'put')]:
                action = starts.get(a,{})
                visible = min((seen for kind,_,seen,_ in events['queue'] if kind == op),default=None)
                ts = [visible, action.get('decision'),action.get('ready'),min(route[a],default=None)]
                leads = [onset-t if t is not None and onset is not None else None for t in ts]
                for col, value in zip(('visible','warning','probe','send'), leads):
                    rec[a+'_'+col+'_lead_ns'] = value
                rec[a+'_stage'] = stage(*leads) if onset is not None else 'clear'
                rec[a+'_routed'] = len(route[a])
                rec[a+'_misses'] = len(miss[a])
            if onset is not None:
                # U can fall back to release. Check whether that input appeared first.
                require(rec['upstream_visible_lead_ns'] >= rec['reactive_visible_lead_ns'],
                        'release visible before queue')
            if case['pattern'] == 'cancel':
                require(onset is None and U in starts, 'cancel trigger')
            yield rec
        require(not log, 'extra episodes')

def compute(root):
    data = sorted(rows(root), key=lambda r:r['ep'])
    require(len(data)==len(set(r['ep'] for r in data))==120 and sum(r['jobs'] for r in data)==5400,'cohort')
    onsets = [r['onset_ns'] for r in data if r['pattern']=='early']
    require(len(onsets)==12 and (min(onsets), max(onsets)) == (1100*MS, 1500*MS),
            'early onset range')
    affected = [r for r in data if r['affected']]
    require(len(affected)==72,'affected cohort')
    stages = []
    for a in (R,U):
        for g in ('all','A10','A15','B10','B15'):
            grp = [r for r in affected if g in ('all',r['group'])]
            nums = Counter(r[a+'_stage'] for r in grp)
            ceiling = len(grp) - nums['visibility']
            stages.append(dict(arm=a, group=g, affected=len(grp), needed=(4*len(grp)+4)//5,
                visible_in_time=ceiling, warned_in_time=ceiling-nums['decision'],
                **{k:nums[k] for k in ['visibility','decision','probe','send','joint']}))
    visibility = []
    for p in sorted(set(r['pattern'] for r in affected)):
        subset = [r for r in affected if r['pattern']==p]
        for a in (R,U):
            lead = [r[a+'_visible_lead_ns'] for r in subset]
            visibility.append(dict(arm=a,pattern=p,n=len(subset),min_ns=min(lead),max_ns=max(lead),
                                   possible=sum(t>=L for t in lead)))
    strata = []
    for ru, rr in [(0,0),(1,0),(0,1),(1,1)]:
        group = [r for r in affected if bool(r['upstream_routed'])==ru and bool(r['reactive_routed'])==rr]
        vals = [r['delta'] for r in group]
        strata.append(dict(u_routes=ru,r_routes=rr,n=len(vals),fewer=sum(v<0 for v in vals),
             equal=vals.count(0),more=sum(v>0 for v in vals),delta=sum(vals),
             smallest=min(vals,default=None),largest=max(vals,default=None)))
    classes = []
    for tag in ('light','extra'):
        counts = {k:sum(r[tag+'_'+k] for r in data) for k in ('n',C,R,U,'r_only','u_only')}
        classes.append(dict(request_class=tag,**counts,delta=counts[U]-counts[R]))
    waves = defaultdict(list)
    for r in data:
        waves[(r['group'][0],r['wave'])].append(r)
    wave_out = []
    for (host,wave), members in sorted(waves.items()):
        require(sorted(r['group'] for r in members)==[host+'10',host+'15'],'missing lane')
        wave_out.append(dict(host=host,wave=wave,delta=sum(r['delta'] for r in members)))
    return {'episode-diagnostics':data,'timing-stages':stages,'visibility':visibility,
            'observed-routing':strata,'job-classes':classes,'paired-waves':wave_out}

def render(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, list(rows[0]), lineterminator='\n')
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode()

def check():
    for name, data in compute(ROOT).items():
        require(render(data)==(ROOT/'analysis'/(name+'.csv')).read_bytes(), 'mismatch in '+name)
        print('Verified', name, len(data), 'rows')

if __name__=='__main__':
    check()
