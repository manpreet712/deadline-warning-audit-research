"""Boundary, pairing and end-to-end tests for the retrospective checks."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import robustness as r


class Boundaries(unittest.TestCase):
    def test_clock_equality_and_absence(self):
        self.assertTrue(r.reaches(r.L, 0, r.L))
        self.assertFalse(r.reaches(r.L, 1, r.L))
        self.assertFalse(r.reaches(None, 0, r.L))
        self.assertFalse(r.reaches(r.L, None, r.L))

    def test_paired_miss_cutoff(self):
        slots = [{r.R: t1, r.U: t2, r.C: 0} for t1, t2 in [(5, 4), (4, 5), (5, 5), (4, 4), (4, 5)]]
        result = r.count_misses(slots, 5)
        self.assertEqual([result[k] for k in ('r_only', 'u_only', 'both', 'neither')], [1, 2, 1, 1])
        self.assertEqual(result['u_minus_r'], 1)
        with self.assertRaises(ValueError):
            r.count_misses([{r.R: 0, r.U: 1}], 1)

    def test_reference_switch_both_directions(self):
        def item(control, upstream, start):
            return dict(decision=start, counts={r.C: control, r.U: upstream})
        result = r.reference([item(1, 0, 0), item(0, 1, 1), item(0, 0, 2), item(0, 0, None)])
        self.assertEqual(result['starts'], 3)
        self.assertEqual(result['starts_control_clear'], 2)
        self.assertEqual(result['starts_upstream_clear'], 2)
        self.assertEqual(result['starts_on_affected_now_clear'], 1)
        self.assertEqual(result['starts_on_clear_now_affected'], 1)

    def test_forbid_excluding_ties(self):
        def item(c, a, routed):
            return dict(counts={r.C: c, r.R: a}, onset=0 if c else None, r_routes=routed)
        result = r.no_route([item(2, 2, 0), item(2, 3, 0), item(2, 0, 0), item(1, 10, 1), item(0, 2, 0)])
        self.assertEqual([result[k] for k in ('n', 'ties', 'r_minus_c')], [3, 1, -1])

    def test_weighted_quota_uses_individual_starts(self):
        records = [{'preparation': {r.R: 3*r.MS, r.U: 8*r.MS}}, {'preparation': {r.U: 9*r.MS}}]
        result = r.readiness(records, 15)
        self.assertEqual(result['median_prepare_ns'], 8*r.MS)
        self.assertEqual(result['quota_times_median_s'], '0.0012')

    def test_lead_group_cutoffs(self):
        def item(t, start):
            return dict(onset=t, visible=0, decision=start, first_send=start)
        base = [item(r.L, 0)]*4 + [item(r.L, 1)] + [item(None, None)]*9 + [item(None, 0)]
        result = r.leads(base, 2000)
        self.assertEqual([result[k] for k in ('coverage_pass', 'warning_pass')], [1, 1])
        base[-2] = item(None, 0)
        result = r.leads(base, 2000)
        self.assertEqual([result[k] for k in ('coverage_pass', 'warning_pass')], [1, 0])

    def test_count_and_cost_boundaries(self):
        def test(costs):
            return r.shadow_warning([('arrival', dict(costs=costs, decision_ns=20))])
        self.assertEqual(test([450*r.MS]*2), (None, None))
        self.assertEqual(test([300*r.MS]*3), (20, 20))
        self.assertEqual(test([300*r.MS]*2 + [300*r.MS-1]), (20, None))

    def test_shared_booking_signal(self):
        decision = {'observed_ms': 0, 'cut_ms': 0, 'flags': [[0, 1, 0]], 'decision_ns': 10}
        late = dict(decision, observed_ms=300)
        arrival = {'costs': [1, 1, 1], 'decision_ns': 20}
        self.assertEqual(r.shadow_warning([('decision', late), ('arrival', arrival)]), (20, None))
        self.assertEqual(r.shadow_warning([('decision', decision), ('arrival', arrival)]), (10, 10))


class JournalComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = r.compute(r.ROOT)

    def test_deadline_grid(self):
        rows = self.tables['deadline-sensitivity']
        self.assertEqual(len(rows), 30)
        for t in rows:
            self.assertLess(t['u_minus_r'], 0)
            self.assertEqual(t['matched_jobs'], t['neither'] + t['both'] + t['r_only'] + t['u_only'])
        for d in r.DEADLINES:
            subset = [t for t in rows if t['deadline_ms'] == d]
            self.assertEqual(subset[0]['u_minus_r'], sum(t['u_minus_r'] for t in subset[1:]))

    def test_cost_filter_pairing(self):
        rows = self.tables['shadow-cost']
        self.assertEqual(rows[0]['changed_warning_time_affected'], 0)
        improved = [row['level'] for row in rows if row['axis'] == 'pattern' and row['false_removed']]
        self.assertEqual(improved, ['cheap'])
        self.assertEqual(rows[0]['false_removed'], 16)


if __name__ == '__main__':
    unittest.main()
