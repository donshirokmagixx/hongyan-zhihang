"""Read-only executor entry: validate files off the control thread, then inspect.

The refresh is performed by the sole idle worker. This endpoint never creates a
control lease, queues a movement, issues a token, or upgrades a shadow result.
"""
import copy
import json
from pathlib import Path
import uuid

from .environment_probe import scene_process
from .maintenance import active as maintenance_active
from .preflight_context import PreflightConflict,PreflightUnavailable,PreflightTimeout
from .store import Conflict
from .vehicle_envelope_probe import _json
from .vertical_preflight import load_liftoff_evidence,evaluate_loaded_vertical_preflight,validate_preflight_request


def inspect(executor,workspace,payload):
    workspace=Path(workspace).resolve()
    request=validate_preflight_request(payload)
    with executor.lock:
        if ((executor.store.root/'motion_capture_unresolved.json').exists() or
            (executor.store.root/'observation_task_dispatch_unresolved.json').exists() or
            executor.vertical_preflight_inflight or executor.stop_event.is_set() or
            executor.collision_prepare_pending or executor.collision_probe.status()['active'] or
            executor.trial_preparing or executor.vertical_trial.status()['active'] or
            executor.current or executor.store.active_diagnostic() or executor.store.active_camera_job() or
            executor.store.active() or executor.quarantined or executor.camera.status().get('cameraQuarantined') or
            not executor.connected or maintenance_active(workspace)):
            raise Conflict('Executor is busy, closing, unresolved, or not connected')
        executor.vertical_preflight_inflight=True
    try:
        # IO, digest reconstruction and OS process inspection never run in tick.
        evidence=load_liftoff_evidence(workspace,request['evidenceId'],request['artifactSha256'])
        with executor.lock:baseline_stamp=executor.maximum_sensor_stamp
        refreshed=executor.vertical_context.request(timeoutSeconds=4.)
        scene=scene_process(workspace)
        with executor.lock:
            snapshot=copy.deepcopy(refreshed['snapshot'])
            telemetry=snapshot['telemetry']
            stamp=int(telemetry['sensorTimestampNs'])
            if baseline_stamp is not None and stamp<baseline_stamp:
                raise Conflict('Preflight sample is older than the executor cache')
            received=refreshed['refreshedMonotonic']
            advanced=executor.telemetry_advanced_at
            if baseline_stamp is None or stamp>baseline_stamp:
                advanced=max(advanced or received,received)
            # OS inspection can take longer than a normal telemetry poll. Use
            # the freshest trusted worker sample available at evaluation time.
            if executor.telemetry and int(executor.telemetry['sensorTimestampNs'])>=stamp:
                telemetry=copy.deepcopy(executor.telemetry)
                received=executor.telemetry_received_at
            context=dict(executorInstance=executor.session,sceneProcessIdentity=scene,
                settingsSha256=snapshot['settingsSha256'],telemetry=telemetry,
                connected=executor.connected,quarantined=executor.quarantined,
                phase=executor.current['state'] if executor.current else 'idle',
                diagnosticId=executor.store.active_diagnostic(),activeCameraJobId=executor.store.active_camera_job(),
                maintenance=maintenance_active(workspace),telemetryReceivedMonotonic=received,
                telemetryTimestampAdvancedMonotonic=advanced,evaluatedMonotonic=executor.clock())
        result=evaluate_loaded_vertical_preflight(request,context,evidence)
        with executor.lock:
            if (executor.session!=refreshed['executorInstance'] or executor.current or executor.store.active_camera_job() or
                not executor.connected or executor.quarantined or maintenance_active(workspace)):
                raise Conflict('Executor context changed while the evidence was checked')
        root=executor.store.root/'vertical_preflights';root.mkdir(parents=True,exist_ok=True)
        identifier='preflight-'+uuid.uuid4().hex
        result=dict(result,reportId=identifier,request=copy.deepcopy(request),controlLeaseCreated=False,
            motionQueued=False,actionGranted=False,executionEligible=False,controlApplied=False)
        artifact=_json(root/(identifier+'.json'),result)
        return dict(result,reportSha256=artifact['sha256'])
    except (PreflightConflict,PreflightUnavailable,PreflightTimeout) as error:
        raise Conflict('Vertical preflight context unavailable: '+str(error)) from None
    finally:
        with executor.lock:executor.vertical_preflight_inflight=False
