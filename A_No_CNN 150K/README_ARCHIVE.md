# Local Archive (Git only)

This repository is archived with local Git version control only.
No remote is configured and nothing is pushed online.

## Archive scope

- Included:
  - Source code and configuration files in this project root.
  - Curated DRL checkpoints under `artifacts/models/`:
    - `stage3_260k.zip`
    - `stage4_380k.zip`
  - `stage4_380k.zip` is the canonical final handoff model.
  - `stage3_260k.zip` is kept only as a legacy comparison baseline.
- Excluded:
  - `CityEnviron/`
  - `SimpleAvoid/`
  - `logs/`
  - Python caches and temporary files (see `.gitignore`).

## Model manifest

Model metadata and checksums are recorded in:

- `artifacts/models/MANIFEST.json`

It contains original source paths, copied target paths, and SHA256 hashes.

## Validation quick commands

```powershell
git status
git ls-files | Select-String "CityEnviron|SimpleAvoid|logs"
git ls-files artifacts/models
python -m py_compile scripts/start_evaluate_with_plot.py
```

Expected:
- `git status` clean (after commit)
- no tracked files from `CityEnviron/`, `SimpleAvoid/`, `logs/`
- only the two checkpoint zips and `MANIFEST.json` under `artifacts/models/`.
- intermediate training checkpoints under `logs/SimpleAvoid/*/models/` are not part of the archive contract.
