# DRL Stack (Organized Copy)

This folder contains organized DRL-related assets copied from the project root.

## Structure

- `configs/`: training/evaluation `.ini` files.
- `scripts/`: DRL training/evaluation Python scripts.
- `tools/`: PowerShell launch scripts.

## Notes

- Root-level files are kept for backward compatibility.
- `logs/`, `CityEnviron/`, and `SimpleAvoid/` are intentionally not copied here.
- Runtime behavior still depends on AirSim environment binaries in the project root.

## Recommended usage

- For DRL workflow, use scripts in this folder as the canonical organized entry point.
- For legacy commands, root-level scripts continue to work.
