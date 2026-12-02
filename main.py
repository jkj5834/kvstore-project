"""Entry point: ``python3 main.py`` starts the key-value store REPL."""

import sys

from kvstore.cli import main

if __name__ == "__main__":
    sys.exit(main())
