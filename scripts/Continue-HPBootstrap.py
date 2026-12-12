"""Ordinary HP controller preinstall entrypoint; no live Scheduler effects."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from selenium_pipeline.development_hp_bootstrap_continuation_v1 import main

if __name__ == "__main__":
    raise SystemExit(main())
