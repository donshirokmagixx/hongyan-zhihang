"""Fetch fixed public revisions; hash artifacts and never upgrade runtime dependencies."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('HF_HUB_DISABLE_TELEMETRY', '1')
os.environ.setdefault('HF_HUB_DISABLE_XET', '1')
os.environ.setdefault('HF_HUB_DOWNLOAD_TIMEOUT', '45')
SPECS = {
    'openclip': dict(repo='laion/CLIP-ViT-B-32-laion2B-s34B-b79K',
        revision='1a25a446712ba5ee05982a381eed697ef9b435cf',
        files=['open_clip_model.safetensors', 'open_clip_config.json', 'README.md'], architecture='ViT-B-32'),
    'grounding_dino': dict(repo='IDEA-Research/grounding-dino-tiny',
        revision='a2bb814dd30d776dcf7e30523b00659f4f141c71',
        files=['model.safetensors','config.json','preprocessor_config.json','tokenizer.json',
               'tokenizer_config.json','vocab.txt','special_tokens_map.json','added_tokens.json','README.md']),
}


def digest(file):
    result = hashlib.sha256()
    with Path(file).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            result.update(block)
    return result.hexdigest()


def main():
    from huggingface_hub import hf_hub_download
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', choices=['openclip','grounding_dino','all'], default='openclip')
    args = parser.parse_args()
    output = ROOT / 'models/perception'
    output.mkdir(parents=True, exist_ok=True)
    manifest_file = output / 'manifest.json'
    manifest = json.loads(manifest_file.read_text(encoding='utf-8')) if manifest_file.exists() else {'schemaVersion':'1.0','models':{}}
    for name in SPECS if args.model == 'all' else [args.model]:
        spec = SPECS[name]
        folder = output / name
        artifacts = {}
        for file in spec['files']:
            local = hf_hub_download(spec['repo'], filename=file, revision=spec['revision'], local_dir=str(folder))
            artifacts[file] = dict(sha256=digest(local), bytes=Path(local).stat().st_size)
        manifest['models'][name] = dict(spec, path=str(folder), artifacts=artifacts, status='downloaded_not_calibrated')
        temp = manifest_file.with_suffix('.tmp')
        temp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(manifest_file)
        print(json.dumps({'model':name,'revision':spec['revision'],'files':len(artifacts)}), flush=True)
    versions = {}
    for package in ('torch','torchvision','transformers','open_clip_torch','timm','ftfy','numpy','Pillow','huggingface-hub','safetensors'):
        versions[package] = importlib.metadata.version(package)
    (output / 'environment.json').write_text(json.dumps(dict(python=sys.version,executable=sys.executable,
        packages=versions, isolation='project venv inherits installed Python 3.11 packages; old airsim_drl untouched'), indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
