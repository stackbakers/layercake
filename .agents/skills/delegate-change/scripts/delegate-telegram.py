#!/usr/bin/env python3
"""Development entrypoint for the canonical Telegram bridge."""
from pathlib import Path
import runpy

if __name__ == '__main__':
    runpy.run_path(str(Path(__file__).resolve().parents[4] / 'template/.agents/skills/delegate-change/scripts/delegate-telegram.py'), run_name='__main__')
