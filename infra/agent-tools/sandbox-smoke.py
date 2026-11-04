#!/usr/bin/env python3
"""Development adapter for the canonical template implementation."""
from pathlib import Path

_development_root = Path(__file__).resolve().parents[2]
__file__ = str(_development_root / "template/infra/agent-tools/sandbox-smoke.py")
exec(compile(Path(__file__).read_bytes(), __file__, "exec"))
