"""Re-run a saved configuration or exported evaluation on the local engine."""
import argparse
import json
from pathlib import Path
import shutil

from .worker import execute


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('config', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() and any(args.output.iterdir()):
        parser.error('输出目录必须为空，避免覆盖已有实验')
    args.output.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.config, args.output / 'config.json')
    config = json.loads(args.config.read_text(encoding='utf-8'))
    if config.get('kind') == 'trajectory_evaluation':
        shutil.copyfile(args.config.parent / 'input.json', args.output / 'input.json')
    execute(args.output.resolve())
    print(str(args.output.resolve() / 'report.md'))


if __name__ == '__main__':
    main()
