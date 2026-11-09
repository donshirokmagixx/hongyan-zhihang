"""Current scene evidence only; do not rehash the large packaged environment."""
import json
from pathlib import Path
import sys
FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2];sys.path.insert(0,str(ROOT))
from autms_runtime.vehicle_envelope_probe import collect as collect_envelope
from autms_runtime.liftoff_probe import collect as collect_liftoff

for name,collect in [('envelope',collect_envelope),('liftoff',collect_liftoff)]:
    result=collect(ROOT)
    with (FOLDER/(name+'_reference.json')).open('x',encoding='utf-8') as stream:
        json.dump(result,stream,ensure_ascii=False,indent=2)
    print(json.dumps(dict(stage=name,id=result['id'])),flush=True)
