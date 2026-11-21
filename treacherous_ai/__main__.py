"""Entry point for `python3 -m treacherous_ai` (the turn-based CLI)."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
