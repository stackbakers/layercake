"""Development import adapter for the canonical delivery package."""
from pathlib import Path

# Keep the public import path while loading every runtime module and its skill
# resources from the template. Repository discovery still uses the caller's cwd.
__path__ = [str(Path(__file__).resolve().parents[5]
                / 'template/.agents/skills/delegate-change/scripts/delivery')]
