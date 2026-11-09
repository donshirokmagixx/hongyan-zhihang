"""Read-only baseline/final snapshot, retaining every prior flight/capture file."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
spec=importlib.util.spec_from_file_location('earlier_snapshot',FOLDER.parent/'validation_p1_6_20261026/snapshot.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

def snapshot():
    result=module.snapshot()
    result['previousArchiveHashes']={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
        for name in ('runtime_data/vertical_trials','runtime_data/motion_captures','runtime_data/collision_probes',
            'assets/regions','assets/base_admissions','assets/horizontal_admissions')
        for p in sorted((ROOT/'research/mainline_20261020'/name).rglob('*')) if p.is_file()}
    return result

if __name__=='__main__':
    with (FOLDER/(sys.argv[1]+'.json')).open('x',encoding='utf-8') as stream:
        json.dump(snapshot(),stream,ensure_ascii=False,indent=2)
    print(sys.argv[1]+' snapshot saved')
