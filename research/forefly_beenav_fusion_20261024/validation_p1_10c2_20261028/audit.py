"""Entry point for the current preservation audit; the failed flight stays failed."""
from pathlib import Path
import runpy
if __name__=='__main__':
    runpy.run_path(str(Path(__file__).resolve().parent/'recovery_20261029/audit.py'),run_name='__main__')
