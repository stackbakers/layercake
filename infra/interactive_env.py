"""Development adapter for the canonical interactive environment resolver."""
from pathlib import Path

__file__ = str(Path(__file__).resolve().parents[1] / 'template/infra/interactive_env.py')
exec(compile(Path(__file__).read_bytes(), __file__, 'exec'))
