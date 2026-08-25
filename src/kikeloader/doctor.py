# Copyright (C) 2026 KikeLoader contributors
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass
import subprocess
import sys

from kikeloader.paths import vendor_dir
from kikeloader.sign.zsign import find_zsign


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def _apple_usb_service_running() -> tuple[bool, str]:
    if sys.platform != "win32":
        return True, "Not Windows; USB mux is provided by the OS."
    names = (
        "Apple Mobile Device Service",
        "AppleMobileDeviceService",
        "Apple Mobile Device Service (CoreFoundation)",
    )
    for name in names:
        try:
            proc = subprocess.run(
                ["sc", "query", name],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            return False, f"Could not query Windows services: {exc}"
        blob = (proc.stdout or "") + (proc.stderr or "")
        if "RUNNING" in blob.upper():
            return True, f"Windows service '{name}' is running."
        if proc.returncode == 0 and "STOPPED" in blob.upper():
            return False, f"Windows service '{name}' is installed but stopped."
    return (
        False,
        "Apple Mobile Device Support is not running. Install Apple Devices "
        "from the Microsoft Store (or iTunes) and reconnect the iPhone.",
    )


def run_doctor() -> list[Check]:
    checks: list[Check] = []

    checks.append(
        Check(
            "Python",
            sys.version_info >= (3, 11),
            f"{sys.version.split()[0]} ({sys.executable})",
        )
    )

    zsign = find_zsign()
    checks.append(
        Check(
            "zsign",
            zsign is not None,
            str(zsign) if zsign else f"Missing. Run: python -m kikeloader fetch-zsign  (looked in {vendor_dir()})",
        )
    )

    try:
        import pymobiledevice3  # noqa: F401

        checks.append(Check("pymobiledevice3", True, "Installed."))
    except Exception as exc:
        checks.append(Check("pymobiledevice3", False, str(exc)))

    try:
        import cryptography  # noqa: F401

        checks.append(Check("cryptography", True, "Installed."))
    except Exception as exc:
        checks.append(Check("cryptography", False, str(exc)))

    try:
        import anisette  # noqa: F401

        checks.append(Check("anisette", True, "Local Apple device identity library is installed."))
    except Exception as exc:
        checks.append(Check("anisette", False, str(exc)))

    ok, detail = _apple_usb_service_running()
    checks.append(Check("Apple USB drivers", ok, detail))

    try:
        from kikeloader.device.connection import list_usb_devices

        devices = list_usb_devices()
        if devices:
            names = ", ".join(f"{d.name} (iOS {d.ios_version})" for d in devices)
            checks.append(Check("Connected iPhone", True, names))
            paired = all(d.paired for d in devices)
            checks.append(
                Check(
                    "Pairing",
                    paired,
                    "Trusted." if paired else "Unlock the iPhone and tap Trust This Computer.",
                )
            )
            devmode = all(d.developer_mode is not False for d in devices)
            off = [d.name for d in devices if d.developer_mode is False]
            checks.append(
                Check(
                    "Developer Mode",
                    devmode,
                    "On."
                    if not off
                    else "Turn on Settings → Privacy & Security → Developer Mode, then reboot: "
                    + ", ".join(off),
                )
            )
        else:
            checks.append(
                Check(
                    "Connected iPhone",
                    False,
                    "No USB iPhone found. Use a data cable, unlock the phone, and tap Trust.",
                )
            )
    except Exception as exc:
        checks.append(Check("Connected iPhone", False, str(exc)))

    return checks


def format_doctor(checks: list[Check] | None = None) -> str:
    checks = checks if checks is not None else run_doctor()
    lines = ["KikeLoader doctor", ""]
    for item in checks:
        mark = "OK" if item.ok else "FAIL"
        lines.append(f"[{mark}] {item.name}: {item.detail}")
    lines.append("")
    if all(c.ok for c in checks):
        lines.append("Ready to sideload.")
    else:
        lines.append("Fix the FAIL items before sideloading.")
    return "\n".join(lines)
