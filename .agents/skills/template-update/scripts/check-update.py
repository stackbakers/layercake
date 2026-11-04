#!/usr/bin/env python3
"""Development adapter for the canonical, read-only template update checks."""
from pathlib import Path

__file__ = str(Path(__file__).resolve().parents[4] /
               'template/.agents/skills/template-update/scripts/check-update.py')
exec(compile(Path(__file__).read_bytes(), __file__, 'exec'))
