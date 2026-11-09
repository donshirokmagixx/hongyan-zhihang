import unittest

from fpv_lab.trajectory import evaluate_trajectories, parse_trajectory


class TrajectoryTests(unittest.TestCase):
    def test_parse_formats_and_reject_invalid_times(self):
        self.assertEqual(parse_trajectory('timestamp_ns,x,y,z\n1000000000,0,0,0\n2000000000,1,2,3')[0]['t'], 1.)
        for invalid in ('0 0 0 0\n0 1 2 3', '0 0 0 0\n1 nan 0 0'):
            with self.assertRaises(ValueError):
                parse_trajectory(invalid)

    def test_known_translation_error(self):
        reference = parse_trajectory('0 0 0 0\n0.1 1 0 0\n0.2 1 1 0\n0.3 0 1 0')
        estimate = [{'t': row['t'], 'position': [row['position'][0] + 3, row['position'][1] + 4, 0]} for row in reference]
        result = evaluate_trajectories(reference, estimate)
        self.assertAlmostEqual(result['metrics']['rmseM'], 5.)
        self.assertAlmostEqual(result['metrics']['failureDurationS'], .3)
        self.assertAlmostEqual(evaluate_trajectories(reference, estimate, alignment='se3')['metrics']['rmseM'], 0., places=10)

    def test_association_excludes_gaps_and_reports_coverage(self):
        reference = parse_trajectory('0 0 0 0\n0.1 1 0 0\n2 1 1 0\n2.1 0 1 0')
        estimate = reference + [{'t': 3., 'position': [0, 0, 0]}]
        result = evaluate_trajectories(reference, estimate)
        self.assertEqual(result['association']['matchedCount'], 4)
        self.assertEqual(result['association']['gapCount'], 1)
        self.assertAlmostEqual(result['association']['evaluatedDurationS'], .2)
        self.assertAlmostEqual(result['association']['estimateCoverage'], .8)
        self.assertIsNone(result['metrics']['meanComputeMs'])

    def test_se3_does_not_correct_scale(self):
        reference = parse_trajectory('0 0 0 0\n0.1 1 0 0\n0.2 1 1 0\n0.3 0 1 0')
        estimate = [{'t': row['t'], 'position': [value * 2 for value in row['position']]} for row in reference]
        result = evaluate_trajectories(reference, estimate, alignment='se3')
        self.assertGreater(result['metrics']['rmseM'], .5)
        self.assertEqual(result['association']['transform']['scale'], 1.)

    def test_reference_timestamps_define_reference_speed(self):
        reference = parse_trajectory('100 0 0 0\n100.1 1 0 0\n100.2 2 0 0')
        estimate = parse_trajectory('100.01 0 0 0\n100.09 1 0 0\n100.21 2 0 0')
        result = evaluate_trajectories(reference, estimate)
        self.assertAlmostEqual(result['samples'][1]['speedMps'], 10.)
        self.assertAlmostEqual(result['samples'][2]['speedMps'], 10.)
        self.assertEqual(result['association']['referenceStartTimestampS'], 100.)
        self.assertEqual(result['association']['estimateStartTimestampS'], 100.01)
        self.assertEqual(result['association']['matchedReferenceEndTimestampS'], 100.2)
        self.assertEqual(result['association']['matchedEstimateEndTimestampS'], 100.21)

    def test_recovered_windows_use_mean_not_median(self):
        # Three recovered failures lasting .1, .2, .4 seconds; a right-censored
        # final failure does not enter the average recovery statistic.
        errors = [0, 2, 0, 2, 2, 0, 2, 2, 2, 2, 0, 2]
        reference = [{'t': i / 10., 'position': [i / 10., 0, 0]} for i in range(len(errors))]
        estimate = [{'t': row['t'], 'position': [row['position'][0], errors[i], 0]}
                    for i, row in enumerate(reference)]
        result = evaluate_trajectories(reference, estimate)
        self.assertAlmostEqual(result['metrics']['recoveryTimeS'], .7 / 3.)
        self.assertFalse(result['failureWindows'][-1]['recovered'])

    def test_no_evaluated_intervals_remain_unknown(self):
        reference = parse_trajectory('0 0 0 0\n1 1 0 0\n2 2 0 0')
        result = evaluate_trajectories(reference, reference)
        self.assertAlmostEqual(result['metrics']['rmseM'], 0.)
        self.assertIsNone(result['metrics']['failureDurationS'])
        self.assertIsNone(result['metrics']['failureRate'])
        self.assertIsNone(result['metrics']['recoveryTimeS'])
        self.assertEqual(result['association']['evaluatedDurationS'], 0.)
        self.assertEqual([row['gapBefore'] for row in result['samples']], [False, True, True])

    def test_reference_gaps_are_not_counted_as_continuous(self):
        reference = parse_trajectory('0 0 0 0\n0.3 1 0 0\n0.4 2 0 0')
        estimate = parse_trajectory('0.09 0 0 0\n0.21 1 0 0\n0.39 2 0 0')
        result = evaluate_trajectories(reference, estimate, max_diff_s=.1)
        self.assertTrue(result['samples'][1]['gapBefore'])
        self.assertFalse(result['samples'][2]['gapBefore'])
        self.assertAlmostEqual(result['association']['evaluatedDurationS'], .18)


if __name__ == '__main__':
    unittest.main()
