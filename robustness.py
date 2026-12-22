"""Retrospective checks of recorded HTTP data, without live policies or new workloads."""
import csv
import json
import sys
import zipfile
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from diagnostics import C, R, U, D, K, L, MS, POLICIES, render, require

GROUPS = ('A10', 'A15', 'B10', 'B15')
DEADLINES = (2000, 2500, 3000, 3500, 4000, 5000)
LEADS = (750, 1000, 1250, 1500, 1750, 2000)


def raw(root, study):
    """Read only the plans and original journals. The main replay also verifies the wave logs."""
    plan_name = 'plan' if study == 'action' else 'program'
    id_key = 'ep' if study == 'action' else 'episode'
    for host in 'AB':
        path = root / 'evidence' / (study+'-http') / f'{study}-evidence-{host}.zip'
        with zipfile.ZipFile(path) as z:
            plan = json.loads(z.read('raw/'+plan_name+'.json'))
            events = defaultdict(list)
            for line in z.read('raw/events.jsonl').splitlines():
                e = json.loads(line)
                if study == 'action':
                    ep, kind, event = e
                else:
                    ep, kind, event = e['episode'], e['kind'], e
                events[ep].append((kind, event))
        require(len(plan) == len(events) == (60 if study == 'action' else 120),
                'unexpected enrollment in '+path.name)
        for case in plan:
            rows = events.pop(case[id_key])
            yield host, case, rows
        require(not events, 'unmatched events')


def count_misses(triplets, deadline_ns):
    """Preserve the schedule and pairing when varying the elapsed-time threshold."""
    result = {a: 0 for a in POLICIES}
    result.update(r_only=0, u_only=0, both=0, neither=0)
    for responses in triplets:
        require(set(responses) == set(POLICIES), 'missing arm')
        late = {arm: elapsed >= deadline_ns for arm, elapsed in responses.items()}
        for a in POLICIES:
            result[a] += late[a]
        cell = ('both' if late[U] else 'r_only') if late[R] else ('u_only' if late[U] else 'neither')
        result[cell] += 1
    result['u_minus_r'] = result[U] - result[R]
    require(result['u_minus_r'] == result['u_only'] - result['r_only'], 'paired differences')
    return result


def action_records(root):
    for host, case, entries in raw(root, 'action'):
        log = defaultdict(list)
        for kind, entry in entries:
            log[kind].append(entry)
        (_, starts), = log['end']
        roster = {}
        elapsed = defaultdict(dict)
        sends = defaultdict(list)
        for r in log['receipt']:
            slot, a = r['slot'], r['arm']
            identity = (r['due'], r['n'])
            require(roster.setdefault(slot, identity) == identity, 'mismatched schedule')
            require(a in POLICIES and a not in elapsed[slot], 'duplicate or misplaced receipt')
            require(r['due'] <= r['sent'] <= r['received'], 'invalid receipt clock')
            elapsed[slot][a] = r['received'] - r['due']
            if r['w'] != case['base'][a]:
                require(a in starts and r['w'] == case['spare'][a], 'unknown destination')
                sends[a].append(r['sent'])
        counts = count_misses(elapsed.values(), D)
        onset = min((roster[j][0] for j, e in elapsed.items() if e[C] >= D), default=None)
        insertion = min((t for kind, _, t, _ in log['queue'] if kind == 'put'), default=None)
        decision = starts.get(U, {}).get('decision')
        first_send = min(sends[U], default=None)
        if decision is not None:
            require(insertion is not None and decision >= insertion, 'premature decision')
        preparation = {arm: t['ready']-t['decision'] for arm, t in starts.items()}
        require(all(t >= 0 for t in preparation.values()), 'negative preparation')
        yield dict(group=host+str(case['q']), ep=case['ep'], pattern=case['pattern'],
                   jobs=list(elapsed.values()), counts=counts, onset=onset, preparation=preparation,
                   visible=insertion, decision=decision, first_send=first_send, r_routes=len(sends[R]))


def reaches(onset, instant, lead):
    return onset is not None and instant is not None and onset - instant >= lead


def leads(records, lead_ms):
    affected = [e for e in records if e['onset'] is not None]
    clear = len(records) - len(affected)
    needed = (4 * len(affected) + 4) // 5
    eligible = sum(reaches(e['onset'], e['visible'], lead_ms*MS) for e in affected)
    timely = [e for e in affected if reaches(e['onset'], e['decision'], lead_ms*MS)]
    joint = sum(reaches(e['onset'], e['first_send'], K) for e in timely)
    false = sum(e['onset'] is None and e['decision'] is not None for e in records)
    require(eligible >= len(timely) >= joint, 'timing nesting')
    require(min(clear, len(affected)) >= 5, 'insufficient group')
    return dict(lead_ms=lead_ms, affected=len(affected), clear=clear, needed=needed,
                visible=eligible, timely=len(timely), joint=joint, false_starts=false,
                coverage_pass=int(len(timely) >= needed),
                warning_pass=int(len(timely) >= needed and false*10 <= clear))


def reference(records):
    starts = [e for e in records if e['decision'] is not None]
    def clear(e, a):
        return e['counts'][a] == 0
    old = sum(clear(e, C) for e in starts)
    new = sum(clear(e, U) for e in starts)
    gained = sum(not clear(e, C) and clear(e, U) for e in starts)
    lost = sum(clear(e, C) and not clear(e, U) for e in starts)
    require(new-old == gained-lost, 'clear reference decomposition')
    return dict(episodes=len(records), starts=len(starts),
                control_clear=sum(clear(e, C) for e in records),
                upstream_clear=sum(clear(e, U) for e in records),
                starts_control_clear=old, starts_upstream_clear=new,
                starts_on_affected_now_clear=gained, starts_on_clear_now_affected=lost)


def no_route(records):
    sample = [e['counts'] for e in records if e['onset'] is not None and e['r_routes'] == 0]
    diff = [e[R]-e[C] for e in sample]
    require(bool(diff), 'empty no-route diagnostic')
    return dict(n=len(diff), control=sum(e[C] for e in sample), reactive=sum(e[R] for e in sample),
                r_minus_c=sum(diff), min_delta=min(diff), max_delta=max(diff),
                fewer=sum(x < 0 for x in diff), ties=diff.count(0), more=sum(x > 0 for x in diff))


def readiness(records, quota):
    pooled = [t for e in records for t in e['preparation'].values()]
    require(len(pooled) % 2 == 1 and quota in (10, 15), 'unrecognized group')
    med = median(pooled)
    product = Decimal(med) * quota / Decimal(100_000_000_000)
    return dict(quota_fraction=f'0.{quota}', reactive_starts=sum(R in e['preparation'] for e in records),
                upstream_starts=sum(U in e['preparation'] for e in records), pooled_starts=len(pooled),
                median_prepare_ns=med, quota_times_median_s=format(product, 'f'))


def shadow_warning(rows):
    """Zero-delay pending-work decision plus either of two extra-arrival tests."""
    count, hybrid = [], []
    for kind, x in rows:
        if kind == 'decision' and x['observed_ms'] == x['cut_ms'] and x['flags'][0][1]:
            count.append(x['decision_ns'])
            hybrid.append(x['decision_ns'])
        if kind == 'arrival' and len(x['costs']) >= 3:
            count.append(x['decision_ns'])
            if sum(x['costs']) >= 900 * MS:
                hybrid.append(x['decision_ns'])
    return min(count, default=None), min(hybrid, default=None)


def shadow_records(root):
    for host, case, events in raw(root, 'hybrid'):
        last, = [rec for k, rec in events if k == 'finish']
        due = [job['at_ms'] * MS for job in last['rows']
               if job['received_ns'] - job['at_ms']*MS >= D]
        onset = min(due, default=None)
        require(onset is None or onset >= 0, 'unexpected historical exclusion')
        count, hybrid = shadow_warning(events)
        yield dict(ep=case['episode'], group=host+str(case['quota']), pattern=case['pattern'],
                   onset=onset, count=count, hybrid=hybrid)


def shadow_summary(records):
    fail = [e for e in records if e['onset'] is not None]
    clear = [e for e in records if e['onset'] is None]
    row = dict(affected=len(fail), clear=len(clear))
    for k in ('count', 'hybrid'):
        row[k+'_timely'] = sum(reaches(e['onset'], e[k], L) for e in fail)
        row[k+'_false'] = sum(e[k] is not None for e in clear)
    row['false_removed'] = sum(e['count'] is not None and e['hybrid'] is None for e in clear)
    row['false_added'] = sum(e['count'] is None and e['hybrid'] is not None for e in clear)
    row['changed_warning_time_affected'] = sum(e['count'] != e['hybrid'] for e in fail)
    return row


def cross_check(root, active, shadow):
    # Only after reconstructing the metrics, compare with the archived scores.
    def read(name):
        with (root/'evidence'/name).open(newline='') as f:
            return list(csv.DictReader(f))
    idx = {e['ep']: e for e in active}
    checked = set()
    for rec in read('Action-Episodes.csv'):
        ep, a = rec['ep'], rec['arm']
        e = idx[ep]
        require(str(e['counts'][a]) == rec['crossings'], 'miss discrepancy')
        require(str(e['preparation'].get(a, '')) == rec['prepare_ns'], 'preparation discrepancy')
        if a == R:
            require(e['r_routes'] == int(rec['routed']), 'route discrepancy')
        checked.add((ep, a))
    require(len(checked) == 360, 'incomplete arm comparison')
    idx = {e['ep']: e for e in shadow}
    checked = set()
    for rec in read('Hybrid-Episodes.csv'):
        key, ep = rec['rule'], rec['episode']
        if key in ('count', 'hybrid') and rec['delay_ms'] == '0':
            t = idx[ep][key]
            require(rec['alert_ns'] == (str(t) if t is not None else ''), 'warning discrepancy')
            require(rec['state'] == ('onset' if idx[ep]['onset'] is not None else 'clear'), 'state discrepancy')
            checked.add((ep, key))
    require(len(checked) == 480, 'incomplete shadow comparison')


def compute(root):
    action = list(action_records(root))
    shadow = list(shadow_records(root))
    cross_check(root, action, shadow)
    ref, no, scale, sensitivity, deadlines = [], [], [], [], []
    for group in ('all', *GROUPS):
        data = [x for x in action if group in ('all', x['group'])]
        triplets = [t for e in data for t in e['jobs']]
        require(len(triplets) == (5400 if group == 'all' else 1350), 'request count')
        ref.append(dict(group=group, **reference(data)))
        no.append(dict(group=group, **no_route(data)))
        if group != 'all':
            scale.append(dict(group=group, **readiness(data, int(group[1:]))))
        for ms in LEADS:
            sensitivity.append(dict(group=group, **leads(data, ms)))
        for ms in DEADLINES:
            deadlines.append(dict(group=group, deadline_ms=ms, matched_jobs=len(triplets),
                                  **count_misses(triplets, ms*MS)))
    limits = []
    for ms in LEADS:
        groups = [r for r in sensitivity if r['group'] != 'all' and r['lead_ms'] == ms]
        require(len(groups) == 4, 'missing lead group')
        limits.append(dict(lead_ms=ms, groups=len(groups), visible=sum(e['visible'] for e in groups),
                           timely=sum(e['timely'] for e in groups), joint=sum(e['joint'] for e in groups),
                           groups_coverage=sum(e['coverage_pass'] for e in groups),
                           groups_warning=sum(e['warning_pass'] for e in groups)))
    cost = [dict(axis='all', level='all', **shadow_summary(shadow))]
    for axis in ('group', 'pattern'):
        for level in sorted({e[axis] for e in shadow}):
            sample = [e for e in shadow if e[axis] == level]
            cost.append(dict(axis=axis, level=level, **shadow_summary(sample)))
    return {'start-reference': ref, 'reactive-no-route': no, 'quota-readiness': scale,
            'lead-sensitivity': sensitivity, 'lead-group-counts': limits,
            'deadline-sensitivity': deadlines, 'shadow-cost': cost}


def check():
    for name, data in compute(ROOT).items():
        require(render(data) == (ROOT/'analysis'/(name+'.csv')).read_bytes(), 'mismatch in '+name)
        print('Verified', name, len(data), 'rows')


if __name__ == '__main__':
    check()
