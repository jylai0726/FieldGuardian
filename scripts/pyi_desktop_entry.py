"""PyInstaller frozen entry shim for FieldGuardian native desktop executable."""

from __future__ import annotations

import sys

from fieldguardian.cli.app import cli


def main() -> None:
    cli(["desktop", *sys.argv[1:]])


if __name__ == "__main__":
    main()
