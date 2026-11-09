"""Fixed simulator-state operations; called only by the executor's worker."""
import json
import hashlib
from pathlib import Path
import re

from .vehicle_envelope_probe import read_query,LOG_PATH
from .vehicle_components import _lines
from .voxel_geometry import validate_request


class CollisionProbeAdapter:
    def __init__(self,adapter,workspace):
        self.client=adapter.client;self.workspace=Path(workspace).resolve()

    def is_paused(self):
        value=self.client.simIsPause()
        if type(value) is not bool:raise ValueError('Simulator pause state is unknown')
        return value

    def pause(self,value):
        if type(value) is not bool:raise ValueError('Explicit pause state required')
        self.client.simPause(value)
        return dict(rpcReturned=True,operation='simPause',paused=value)

    @staticmethod
    def _actor(path):
        if not isinstance(path,str) or not re.fullmatch(r'/Game/[A-Za-z0-9_/]+\.[A-Za-z0-9_]+:PersistentLevel\.SimpleFlight',path):
            raise ValueError('Only the exact audited SimpleFlight actor is supported')
        return path

    def collision_enabled(self,path):
        path=self._actor(path)
        query=read_query(self.client,self.workspace/LOG_PATH,'getall Actor bActorEnableCollision NAME=SimpleFlight')
        rows=list(_lines(query['log']))
        if (len(rows)!=1 or rows[0][:3]!=('BP_FlyingPawn_C',path,'bActorEnableCollision') or rows[0][3] not in ('True','False')):
            raise ValueError('Exact actor collision readback unavailable')
        return rows[0][3]=='True'

    def set_actor_collision(self,path,value):
        path=self._actor(path)
        if type(value) is not bool:raise ValueError('Explicit actor collision state required')
        # KE invokes the native setter and its filter update. A raw SET of the
        # boolean field would skip that operation in this cooked deployment.
        command='ke '+path+' SetActorEnableCollision '+('true' if value else 'false')
        if self.client.simRunConsoleCommand(command) is not True:raise ValueError('Native collision setter transport unavailable')
        return dict(rpcReturned=True,command=command,propertyReadbackStillRequired=True)

    def capture_voxel(self,request,path):
        center,size,resolution,shape,offset=validate_request(request)
        if size!=[6,6,6] or resolution!=.125 or shape!=[48,48,48] or offset is None:
            raise ValueError('Only the registered base grid is supported')
        target=Path(path).resolve();root=(self.workspace/'research/mainline_20261020/runtime_data/collision_probes').resolve()
        target.relative_to(root)
        if target.name not in ('A1.binvox','B.binvox','A2.binvox') or target.exists():raise ValueError('Unowned or existing voxel output')
        import airsim
        response=self.client.simCreateVoxelGrid(airsim.Vector3r(*center),*size,resolution,str(target))
        if response is not True or not target.is_file() or target.is_symlink() or target.stat().st_size>2*110592+2048:
            raise ValueError('Collision voxel output not confirmed')
        raw=target.read_bytes()
        return dict(rpcReturned=True,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
