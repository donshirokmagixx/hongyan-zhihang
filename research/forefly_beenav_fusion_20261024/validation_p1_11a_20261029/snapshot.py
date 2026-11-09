"""Read-only records, service identities and immutable prior artifact hashes."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
spec=importlib.util.spec_from_file_location('prior_snapshot',FOLDER.parent/'validation_p1_6_20261026/snapshot.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

def snapshot():
    value=module.snapshot()
    roots=['research/mainline_20261020/runtime_data/vertical_trials',
           'research/mainline_20261020/assets/regions',
           'research/mainline_20261020/assets/base_admissions',
           'research/mainline_20261020/assets/horizontal_admissions']
    value['previousArchiveHashes']={str(p.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest()
        for name in roots for p in sorted((ROOT/name).rglob('*')) if p.is_file()}
    return value

if __name__=='__main__':
    path=FOLDER/(sys.argv[1]+'.json')
    with path.open('x',encoding='utf-8') as stream:json.dump(snapshot(),stream,ensure_ascii=False,indent=2)
    print(str(path))
