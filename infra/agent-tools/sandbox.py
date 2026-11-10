"""Development adapter for the canonical template implementation."""
from pathlib import Path

__file__ = str(Path(__file__).resolve().parents[2] / "template/infra/agent-tools/sandbox.py")
exec(compile(Path(__file__).read_bytes(), __file__, "exec"))
