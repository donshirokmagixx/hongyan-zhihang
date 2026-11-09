"""Read-only checkpoint before the identified idle 0.4.9 service upgrade."""
import importlib.util
import json
from pathlib import Path
FOLDER=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('snapshot',FOLDER.parent/'validation_p1_6_20261026/snapshot.py')
snapshot=importlib.util.module_from_spec(spec);spec.loader.exec_module(snapshot)
with (FOLDER/'baseline.json').open('x',encoding='utf-8') as stream:
    json.dump(snapshot.snapshot(),stream,ensure_ascii=False,indent=2)
print(str(FOLDER/'baseline.json'))
