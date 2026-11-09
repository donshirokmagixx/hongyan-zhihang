"""Pure read-only depth processing. No simulator/model/network imports or file writes."""
import hashlib
import io
import json
from pathlib import Path
import sys

from .survey_geometry import build_geometry


def main():
    import numpy as np
    raw=sys.stdin.buffer.read(131073)
    if len(raw)>131072: raise ValueError('Survey input exceeds bound')
    data=json.loads(raw)
    results=[]
    if not 1<=len(data['sources'])<=6: raise ValueError('Invalid source count')
    for packet in data['sources']:
        path=Path(packet['depthRef'])
        if path.stat().st_size>8*1024*1024: raise ValueError('Depth artifact too large')
        depth_bytes=path.read_bytes()
        if hashlib.sha256(depth_bytes).hexdigest()!=packet['depthSha256']:
            raise ValueError('Depth hash changed before processing')
        depth=np.load(io.BytesIO(depth_bytes),allow_pickle=False)
        if depth.size>1_000_000: raise ValueError('Depth resolution exceeds survey limit')
        geometry=build_geometry(packet,depth,dict(maxPoints=750,candidateVolumes=data['candidateVolumes']))
        results.append(dict(observationId=packet['observationId'],geometry=geometry))
    sys.stdout.write(json.dumps(dict(frames=results),ensure_ascii=False,allow_nan=False))


if __name__=='__main__': main()
