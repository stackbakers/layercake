"""Allow ``python3 -m mdma`` invocation."""

import sys

from mdma.cli import main

if __name__ == "__main__":
    sys.exit(main())
