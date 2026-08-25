# Copyright (C) 2026 KikeLoader contributors
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kikeloader", description="Sideload .ipa / .tipa onto your iPhone.")
    parser.add_argument(
        "command",
        nargs="?",
        default="gui",
        choices=("gui", "doctor", "fetch-zsign"),
        help="gui (default), doctor, or fetch-zsign",
    )
    args = parser.parse_args(argv)

    from kikeloader.apple.tls import inject_os_trust

    inject_os_trust()

    if args.command == "doctor":
        from kikeloader.doctor import format_doctor, run_doctor

        print(format_doctor())
        return 0 if all(c.ok for c in run_doctor()) else 1

    if args.command == "fetch-zsign":
        from kikeloader.sign.fetch import fetch_zsign

        try:
            path = fetch_zsign()
        except Exception as exc:
            print(f"fetch-zsign failed: {exc}", file=sys.stderr)
            return 1
        print(f"Installed {path}")
        return 0

    from kikeloader.gui.app import run_app

    run_app()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
