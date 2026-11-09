"""Refresh the grounded pose/grid after native landing; reuse unchanged envelope."""
import json
from pathlib import Path
import sys
FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[3];sys.path.insert(0,str(ROOT))
from autms_runtime.liftoff_probe import collect
result=collect(ROOT)
with (FOLDER/'liftoff_reference.json').open('x',encoding='utf-8') as stream:
    json.dump(result,stream,ensure_ascii=False,indent=2)
print(json.dumps(dict(stage='liftoff',id=result['id'])),flush=True)
