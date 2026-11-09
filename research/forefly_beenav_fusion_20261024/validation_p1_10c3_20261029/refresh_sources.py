"""Refresh current-process component and base evidence without full inventory hashing."""
import json
from pathlib import Path
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2];sys.path.insert(0,str(ROOT))
from autms_runtime.vehicle_envelope_probe import collect as collect_envelope
from autms_runtime.liftoff_probe import collect as collect_liftoff

def save(name,value):
    with (FOLDER/name).open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)

envelope=collect_envelope(ROOT);save('envelope_reference.json',envelope)
print(json.dumps(dict(stage='envelope',id=envelope['id'])),flush=True)
liftoff=collect_liftoff(ROOT);save('liftoff_reference.json',liftoff)
print(json.dumps(dict(stage='liftoff',id=liftoff['id'])),flush=True)
