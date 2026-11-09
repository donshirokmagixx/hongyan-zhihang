import unittest

import numpy as np

from fpv_lab.engine import (DEFAULT_CONFIG, DT, ExperimentCancelled,
                            PositionObservation, estimate_measurements, evaluate,
                            find_failure_windows, generate_scenario, validate_config)


class EngineTests(unittest.TestCase):
    def config(self, **changes):
        return dict(DEFAULT_CONFIG, durationS=10, **changes)

    def test_ideal_sensor_exactness(self):
        base = self.config(delayMs=0, dropoutRate=0, positionNoiseM=0,
                           accelNoiseMps2=0, accelBiasMps2=0)
        for algorithm in ("naive", "timestamp_replay"):
            result = evaluate(dict(base, algorithm=algorithm))
            self.assertLess(result["metrics"]["maxErrorM"], 1e-9)
            self.assertEqual(result["metrics"]["failureDurationS"], 0)

    def test_same_sensor_stream_and_repeatability(self):
        first = evaluate(self.config())
        repeat = evaluate(self.config())
        other = evaluate(self.config(algorithm="timestamp_replay"))
        self.assertEqual(first["observationDigest"], other["observationDigest"])
        self.assertEqual(first["samples"], repeat["samples"])
        self.assertEqual(first["failureWindows"], repeat["failureWindows"])
        self.assertNotEqual(first["observationDigest"], evaluate(self.config(seed=43))["observationDigest"])

    def test_delayed_stream_not_visible_before_arrival(self):
        acceleration = np.zeros((20, 3))
        initial = np.zeros(6)
        value = np.array([5.0, 0.0, 0.0])
        observation = PositionObservation(0, 10, value)
        for algorithm in ("naive", "timestamp_replay"):
            output, ages, observed, _ = estimate_measurements(
                acceleration, [observation], initial, algorithm=algorithm,
                position_noise_m=.01, acceleration_noise_mps2=.1)
            np.testing.assert_array_equal(output[:10], np.zeros((10, 3)))
            self.assertTrue(all(age is None for age in ages[:10]))
            self.assertFalse(any(observed[:10]))
            self.assertTrue(observed[10])
            self.assertGreater(output[10, 0], 0)
            self.assertAlmostEqual(ages[10], 200)

    def test_timestamp_replay_does_not_rewrite_past_output(self):
        acceleration = np.zeros((25, 3))
        observation = PositionObservation(0, 10, np.array([2., 0, 0]))
        result, _, _, _ = estimate_measurements(
            acceleration, [observation], np.zeros(6), algorithm="timestamp_replay",
            position_noise_m=.01, acceleration_noise_mps2=.1)
        np.testing.assert_array_equal(result[:10], np.zeros((10, 3)))

    def test_zero_delay_algorithms_are_equivalent(self):
        first = evaluate(self.config(delayMs=0))
        other = evaluate(self.config(delayMs=0, algorithm="timestamp_replay"))
        self.assertEqual(first["samples"], other["samples"])

    def test_delayed_timestamp_correction_improves_controlled_case(self):
        base = self.config(delayMs=400, dropoutRate=0, positionNoiseM=.01,
                           accelNoiseMps2=.02, accelBiasMps2=0)
        first = evaluate(base)
        other = evaluate(dict(base, algorithm="timestamp_replay"))
        self.assertEqual(first["observationDigest"], other["observationDigest"])
        self.assertLess(other["metrics"]["rmseM"], first["metrics"]["rmseM"])

    def test_failure_intervals_cover_duration(self):
        times = np.arange(7) * DT
        errors = np.array([0., 2, 2, 0, 3, 3, 4])
        windows = find_failure_windows(times, errors, 1)
        self.assertEqual(len(windows), 2)
        self.assertAlmostEqual(windows[0]["startS"], DT)
        self.assertAlmostEqual(windows[0]["endS"], 3*DT)
        self.assertAlmostEqual(windows[1]["endS"], times[-1])
        duration = sum(w["endS"] - w["startS"] for w in windows)
        self.assertAlmostEqual(duration, np.sum(errors[:-1] > 1) * DT)

    def test_blackout_excludes_position_observations(self):
        scenario = generate_scenario(self.config(blackout=True, dropoutRate=0))
        self.assertTrue(all(not (4 <= obs.capture_index*DT < 6) for obs in scenario.observations))
        self.assertGreaterEqual(scenario.dropped_count, 20)

    def test_cancel_and_progress(self):
        with self.assertRaises(ExperimentCancelled):
            evaluate(self.config(), cancel_check=lambda: True)
        progress = []
        evaluate(self.config(), progress_callback=progress.append)
        self.assertEqual(progress[-1], 1)
        self.assertEqual(progress, sorted(progress))

    def test_reject_invalid_config(self):
        for changes in ({"seed": True}, {"seed": 1.0}, {"seed": -1},
                        {"delayMs": float("nan")}, {"delayMs": float("inf")},
                        {"durationS": 1000}, {"seed": 10**1000}, {"dropoutRate": .9},
                        {"accelBiasMps2": False}, {"algorithm": "oracle"},
                        {"templateId": "unknown"}, {"blackout": 1},
                        {"newField": 123}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_config(dict(DEFAULT_CONFIG, **changes))
        with self.assertRaises(ValueError):
            validate_config([])


if __name__ == "__main__":
    unittest.main()
