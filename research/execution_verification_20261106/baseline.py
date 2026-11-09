"""Read-only snapshot of the existing mainline before P2.0 audit sidecars."""
import importlib.util
import json
from pathlib import Path

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
source=ROOT/'research/forefly_beenav_fusion_20261024/validation_p1_11b_20261030/snapshot.py'
spec=importlib.util.spec_from_file_location('p20_existing_snapshot',source)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
with (FOLDER/'baseline.json').open('x',encoding='utf-8') as stream:
    json.dump(module.snapshot(),stream,ensure_ascii=False,indent=2)
print('P2.0 existing-record baseline saved')
