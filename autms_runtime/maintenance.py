"""A local maintenance barrier shared by launcher, BFF and services."""
import json
from pathlib import Path


def marker_path(workspace):
    return Path(workspace)/'research/mainline_20261020/runtime_data/maintenance.json'


def active(workspace):
    return marker_path(workspace).exists()


def write_marker(workspace,data):
    path=marker_path(workspace)
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.'+data['jobId']+'.tmp')
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    temporary.replace(path)
