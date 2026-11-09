"""Native trial adapter sampling/commands with a fake SDK and virtual host time."""
import math
import sys
import unittest
from unittest.mock import Mock, call, patch

# Import the existing scoped bootstrap before modules that load SQLite on 3.8.
if sys.version_info[:2] == (3, 8):
    import autms_runtime.executor_server

from autms_runtime.flight_adapter import AirSimAdapter
from test_vertical_preflight_http import SettingsClient


class HostClock:
    def __init__(self):
        self.now = 100.

    def __call__(self):
        return self.now


class SamplingClient(SettingsClient):
    """Only the actual adapter's read calls advance the fake host clock."""
    def __init__(self, clock):
        super().__init__()
        self.clock = clock
        self.pause = False
        self.reference = dict(x=.12, y=-.03, z=1.61)
        self.costs = dict(state=.011, collision=.007, api=.003,
                          reference=.024, pause=.013)

    def getMultirotorState(self, vehicle_name=''):
        self.clock.now += self.costs['state']
        return super().getMultirotorState(vehicle_name=vehicle_name)

    def simGetCollisionInfo(self):
        self.clock.now += self.costs['collision']
        return super().simGetCollisionInfo()

    def isApiControlEnabled(self, vehicle_name=''):
        self.clock.now += self.costs['api']
        return super().isApiControlEnabled(vehicle_name=vehicle_name)

    def simGetVehiclePose(self, vehicle_name=''):
        self.clock.now += self.costs['reference']
        value = super().simGetVehiclePose(vehicle_name=vehicle_name)
        for key, position in self.reference.items():
            setattr(value.position, key + '_val', position)
        return value

    def simIsPause(self):
        self.calls.append('simIsPause')
        self.clock.now += self.costs['pause']
        return self.pause


class TrialSamplingTests(unittest.TestCase):
    def adapter(self):
        clock = HostClock()
        # Avoid __init__, which would construct a real SDK client.
        adapter = AirSimAdapter.__new__(AirSimAdapter)
        adapter.client = SamplingClient(clock)
        return adapter, clock

    def test_reads_estimate_then_actor_reference_and_pause_with_complete_host_skew(self):
        adapter, clock = self.adapter()
        with patch('autms_runtime.flight_adapter.time.monotonic', side_effect=clock) as timer:
            result = adapter.trial_sample()
        self.assertEqual(adapter.client.calls, ['getMultirotorState', 'simGetCollisionInfo',
            'isApiControlEnabled', 'simGetVehiclePose:', 'simIsPause'])
        self.assertEqual(timer.call_count, 2)
        self.assertEqual(result['position'], dict(x=0., y=0., z=1.6))
        self.assertEqual(result['referencePosition'], adapter.client.reference)
        self.assertEqual(result['sensorTimestampNs'], '101')
        self.assertEqual(result['collisionTimestampNs'], '0')
        self.assertIs(result['simulatorPaused'], False)
        self.assertIn('simulation_only_not_hardware', result['referenceSource'])
        self.assertAlmostEqual(result['positionSampleSkewSeconds'], sum(adapter.client.costs.values()))

    def test_slow_reference_and_pause_are_measured_instead_of_reported_as_fresh(self):
        adapter, clock = self.adapter()
        adapter.client.costs.update(reference=.2, pause=.05)
        with patch('autms_runtime.flight_adapter.time.monotonic', side_effect=clock):
            result = adapter.trial_sample()
        self.assertGreater(result['positionSampleSkewSeconds'], .25)
        self.assertAlmostEqual(result['positionSampleSkewSeconds'], sum(adapter.client.costs.values()))
        # The adapter reports elapsed time; the trial monitor applies its .1s
        # limit. No motion command accompanies a slow or paused observation.
        self.assertEqual(len(adapter.client.calls), 5)

    def test_every_sample_reads_a_new_reference_and_preserves_true_pause_state(self):
        adapter, clock = self.adapter()
        with patch('autms_runtime.flight_adapter.time.monotonic', side_effect=clock):
            first = adapter.trial_sample()
            adapter.client.reference.update(x=.18, z=1.62)
            adapter.client.pause = True
            second = adapter.trial_sample()
        self.assertEqual(first['referencePosition']['x'], .12)
        self.assertEqual(second['referencePosition'], dict(x=.18, y=-.03, z=1.62))
        self.assertIs(second['simulatorPaused'], True)
        self.assertEqual(second['sensorTimestampNs'], '102')
        self.assertEqual(adapter.client.calls.count('simGetVehiclePose:'), 2)
        self.assertEqual(adapter.client.calls.count('simIsPause'), 2)

    def test_nonfinite_or_out_of_range_reference_is_rejected(self):
        for axis in ('x', 'y', 'z'):
            for value in (math.nan, math.inf, -math.inf, 1000001.):
                adapter, clock = self.adapter()
                adapter.client.reference[axis] = value
                with self.subTest(axis=axis, value=value), \
                        patch('autms_runtime.flight_adapter.time.monotonic', side_effect=clock):
                    with self.assertRaisesRegex(ValueError, 'reference position'):
                        adapter.trial_sample()
                self.assertEqual(adapter.client.calls[-2:], ['simGetVehiclePose:', 'simIsPause'])
                self.assertEqual(len(adapter.client.calls), 5)

    def test_pause_requires_native_bool_including_rejection_of_integer_lookalikes(self):
        for value in (None, 0, 1, 'false', 'true', [], {}):
            adapter, clock = self.adapter()
            adapter.client.pause = value
            with self.subTest(value=value), \
                    patch('autms_runtime.flight_adapter.time.monotonic', side_effect=clock):
                with self.assertRaisesRegex(ValueError, 'pause state'):
                    adapter.trial_sample()
            self.assertEqual(len(adapter.client.calls), 5)

    def test_failed_estimate_or_reference_cannot_fall_back_to_an_old_pose(self):
        adapter, clock = self.adapter()
        adapter.client.speed = math.nan
        with patch('autms_runtime.flight_adapter.time.monotonic', side_effect=clock):
            with self.assertRaisesRegex(ValueError, 'Non-finite AirSim telemetry'):
                adapter.trial_sample()
        self.assertEqual(adapter.client.calls, ['getMultirotorState', 'simGetCollisionInfo'])

        adapter, clock = self.adapter()
        with patch.object(adapter.client, 'simGetVehiclePose', side_effect=TimeoutError('reference timeout')), \
                patch('autms_runtime.flight_adapter.time.monotonic', side_effect=clock):
            with self.assertRaisesRegex(TimeoutError, 'reference timeout'):
                adapter.trial_sample()
        self.assertEqual(adapter.client.calls, ['getMultirotorState', 'simGetCollisionInfo',
                                               'isApiControlEnabled'])

    def test_nudge_is_fixed_zero_horizontal_velocity_and_end_only_cancels(self):
        adapter = AirSimAdapter.__new__(AirSimAdapter)
        adapter.client = Mock(spec=['moveByVelocityAsync', 'cancelLastTask'])
        receipt = adapter.nudge_vertical()
        self.assertEqual(adapter.client.mock_calls, [call.moveByVelocityAsync(0., 0., -.2, .2)])
        self.assertEqual(receipt, dict(rpcReturned=True, velocityNed=[0., 0., -.2], durationSeconds=.2))
        with self.assertRaises(TypeError):
            adapter.nudge_vertical(.5)
        with self.assertRaises(TypeError):
            adapter.nudge_vertical(vx=1.)
        stopped = adapter.end_position_control()
        self.assertEqual(adapter.client.mock_calls, [call.moveByVelocityAsync(0., 0., -.2, .2),
                                                    call.cancelLastTask()])
        self.assertEqual(stopped, dict(rpcReturned=True, stopConfirmationRequired=True))


if __name__ == '__main__':
    unittest.main()
