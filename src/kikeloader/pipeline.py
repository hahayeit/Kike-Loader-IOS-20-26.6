# Copyright (C) 2026 KikeLoader contributors
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import shutil
import tempfile

from kikeloader.apple.gsa import TwoFactorFn, login_apple_id
from kikeloader.apple.provision import provision_for_app
from kikeloader.device.connection import get_device
from kikeloader.device.installer import install_ipa
from kikeloader.exceptions import KikeError, PackageError
from kikeloader.ipa.inspect import inspect_package
from kikeloader.paths import ipa_cache_dir
from kikeloader.sign.zsign import sign_ipa
from kikeloader.store.accounts import remember_account
from kikeloader.store.installs import InstallRecord, record_install
from kikeloader.store.secrets import set_apple_password

ProgressFn = Callable[[str, int], None]


def _safe_id(bundle_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", bundle_id)


def _copy_as_ipa(source: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    return dest


def sideload(
    package_path: str | Path,
    email: str,
    password: str,
    *,
    udid: str | None = None,
    strip_extensions: bool = True,
    two_factor: TwoFactorFn | None = None,
    progress: ProgressFn | None = None,
    remember: bool = True,
) -> InstallRecord:
    def note(msg: str, pct: int = 0) -> None:
        if progress:
            progress(msg, pct)

    path = Path(package_path)
    note("Reading package", 2)
    info = inspect_package(path)

    note("Connecting to iPhone", 8)
    device = get_device(udid)
    if not device.paired:
        raise KikeError("Unlock the iPhone and tap Trust This Computer.")
    if device.developer_mode is False:
        raise KikeError(
            "Turn on Developer Mode first: Settings → Privacy & Security → Developer Mode, then reboot."
        )

    cache = ipa_cache_dir() / f"{_safe_id(info.bundle_id)}.ipa"
    _copy_as_ipa(path, cache)

    note("Signing in to Apple", 15)
    session = login_apple_id(email, password, two_factor=two_factor)
    if remember:
        set_apple_password(email, password)
        remember_account(email)

    def provision_note(msg: str) -> None:
        note(msg, 30)

    artifacts = provision_for_app(session, device, info, progress=provision_note)

    note("Signing IPA (SHA-256)", 55)
    with tempfile.TemporaryDirectory(prefix="kikeloader-") as tmp:
        signed = Path(tmp) / f"{_safe_id(info.bundle_id)}-signed.ipa"
        sign_ipa(
            cache,
            signed,
            artifacts.p12_path,
            artifacts.p12_password,
            artifacts.profile_path,
            strip_extensions=strip_extensions,
        )
        note("Installing on iPhone", 75)

        def install_progress(percent: int, stage: str) -> None:
            note(stage, 75 + min(20, max(0, percent) // 5))

        install_ipa(device.udid, signed, progress=install_progress, upgrade=False)

    expiry = artifacts.expiry
    if expiry is None and artifacts.free_team:
        expiry = datetime.now(timezone.utc) + timedelta(days=7)

    record = InstallRecord(
        bundle_id=info.bundle_id,
        name=info.display_name,
        email=session.email,
        udid=device.udid,
        cache_path=str(cache),
        signed_at=datetime.now(timezone.utc).isoformat(),
        expires_at=expiry.isoformat() if expiry else None,
        team_id=artifacts.team_id,
        version=info.version,
    )
    record_install(record)
    note("Done", 100)
    return record


def refresh_install(
    bundle_id: str,
    email: str,
    password: str,
    *,
    udid: str | None = None,
    strip_extensions: bool = True,
    two_factor: TwoFactorFn | None = None,
    progress: ProgressFn | None = None,
) -> InstallRecord:
    from kikeloader.store.installs import list_installs

    matches = [r for r in list_installs() if r.bundle_id == bundle_id]
    if udid:
        matches = [r for r in matches if r.udid == udid] or matches
    if not matches:
        raise PackageError("KikeLoader has no cached copy of that app. Drop the .ipa / .tipa again.")
    row = matches[-1]
    cache = Path(row.cache_path)
    if not cache.is_file():
        raise PackageError(
            f"The cached IPA for {bundle_id} is gone. Drop the original .ipa / .tipa and sideload it again."
        )
    return sideload(
        cache,
        email,
        password,
        udid=udid or row.udid,
        strip_extensions=strip_extensions,
        two_factor=two_factor,
        progress=progress,
        remember=True,
    )
