#!/usr/bin/env python3
"""Development adapter for the canonical template VM implementation."""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]
__file__ = str(PROJECT_ROOT / "template/.agents/skills/provision-vm/scripts/provision-vm.py")
exec(compile(Path(__file__).read_bytes(), __file__, "exec"))
