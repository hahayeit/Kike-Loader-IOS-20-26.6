# Copyright (C) 2026 KikeLoader contributors
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from io import BytesIO
import queue
import re
import threading

import customtkinter as ctk
from PIL import Image

from kikeloader import __version__
from kikeloader.device.connection import ConnectedDevice, list_usb_devices
from kikeloader.device.installer import list_user_apps, uninstall_app
from kikeloader.doctor import format_doctor, run_doctor
from kikeloader.exceptions import EncryptedIpaError, KikeError, PackageError
from kikeloader.ipa.inspect import PackageInfo, inspect_package
from kikeloader.pipeline import refresh_install, sideload
from kikeloader.store.accounts import active_email, list_saved_emails
from kikeloader.store.installs import forget_install, list_installs
from kikeloader.store.secrets import get_apple_password

ACCENT = "#7C5CFC"
BG = "#101218"
CARD = "#181B24"
MUTED = "#9AA0AE"
OK = "#3DD68C"
WARN = "#F5C542"
ERR = "#FF6B6B"


try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    class _Root(ctk.CTk, TkinterDnD.DnDWrapper):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.TkdndVersion = TkinterDnD._require(self)

    HAS_DND = True
except Exception:
    _Root = ctk.CTk  # type: ignore[misc, assignment]
    DND_FILES = None
    HAS_DND = False


class LoginDialog(ctk.CTkToplevel):
    def __init__(self, master, email: str = "") -> None:
        super().__init__(master)
        self.title("Apple ID")
        self.geometry("420x280")
        self.resizable(False, False)
        self.result: tuple[str, str] | None = None
        self.transient(master)
        self.grab_set()

        ctk.CTkLabel(self, text="Sign in with your Apple ID", font=ctk.CTkFont(size=18, weight="bold")).pack(
            pady=(20, 6)
        )
        ctk.CTkLabel(
            self,
            text="Used only with Apple. Stored in Windows Credential Manager.",
            text_color=MUTED,
            wraplength=360,
        ).pack(pady=(0, 12))

        self.email = ctk.CTkEntry(self, placeholder_text="Apple ID email", width=320)
        self.email.pack(pady=6)
        if email:
            self.email.insert(0, email)
        self.password = ctk.CTkEntry(self, placeholder_text="Password", width=320, show="•")
        self.password.pack(pady=6)
        self.password.bind("<Return>", lambda _e: self._ok())

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(pady=16)
        ctk.CTkButton(row, text="Cancel", fg_color="#2A2E3A", hover_color="#343949", width=120, command=self.destroy).pack(
            side="left", padx=8
        )
        ctk.CTkButton(row, text="Sign in", fg_color=ACCENT, hover_color="#6A4BE6", width=120, command=self._ok).pack(
            side="left", padx=8
        )
        self.after(50, self.email.focus)

    def _ok(self) -> None:
        email = self.email.get().strip()
        password = self.password.get()
        if not email or not password:
            return
        self.result = (email, password)
        self.destroy()


class KikeApp(_Root):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"KikeLoader  {__version__}")
        self.geometry("980x760")
        self.minsize(860, 640)
        self.configure(fg_color=BG)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")

        self.device: ConnectedDevice | None = None
        self.package: PackageInfo | None = None
        self.email = active_email() or (list_saved_emails()[0] if list_saved_emails() else "")
        self._busy = False
        self._icon_image = None
        self._events: queue.Queue = queue.Queue()

        self._build()
        self.after(200, self.refresh_device)
        self.after(250, self._pump)
        self.after(4000, self._poll_device)

        if HAS_DND and DND_FILES is not None:
            try:
                self.drop_target_register(DND_FILES)
                self.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                pass

    def _build(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=22, pady=(18, 8))
        ctk.CTkLabel(header, text="KikeLoader", font=ctk.CTkFont(size=26, weight="bold")).pack(side="left")
        ctk.CTkLabel(header, text="iOS 26 sideload", text_color=MUTED).pack(side="left", padx=12)
        ctk.CTkButton(header, text="Doctor", width=90, fg_color="#2A2E3A", command=self.show_doctor).pack(side="right")

        self.device_bar = ctk.CTkFrame(self, fg_color=CARD, corner_radius=12)
        self.device_bar.pack(fill="x", padx=22, pady=8)
        self.device_label = ctk.CTkLabel(
            self.device_bar,
            text="No iPhone on USB",
            anchor="w",
            font=ctk.CTkFont(size=14),
        )
        self.device_label.pack(fill="x", padx=16, pady=(12, 2))
        self.udid_label = ctk.CTkLabel(self.device_bar, text="", anchor="w", text_color=MUTED)
        self.udid_label.pack(fill="x", padx=16, pady=(0, 12))

        account = ctk.CTkFrame(self, fg_color=CARD, corner_radius=12)
        account.pack(fill="x", padx=22, pady=8)
        self.account_label = ctk.CTkLabel(account, text=self._account_text(), anchor="w")
        self.account_label.pack(side="left", padx=16, pady=12)
        ctk.CTkButton(account, text="Sign in", width=110, fg_color=ACCENT, command=self.sign_in).pack(
            side="right", padx=16, pady=12
        )

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=22, pady=8)

        left = ctk.CTkFrame(body, fg_color=CARD, corner_radius=12)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self.drop = ctk.CTkFrame(left, fg_color="#12141C", corner_radius=10, height=160)
        self.drop.pack(fill="x", padx=16, pady=16)
        self.drop_label = ctk.CTkLabel(
            self.drop,
            text="Drop an .ipa or .tipa here\n(or browse)",
            text_color=MUTED,
            font=ctk.CTkFont(size=16),
        )
        self.drop_label.pack(expand=True, pady=28)
        ctk.CTkButton(left, text="Browse…", width=140, fg_color="#2A2E3A", command=self.browse).pack(pady=(0, 8))

        meta = ctk.CTkFrame(left, fg_color="transparent")
        meta.pack(fill="x", padx=16, pady=8)
        self.icon_label = ctk.CTkLabel(meta, text="", width=56, height=56)
        self.icon_label.pack(side="left", padx=(0, 12))
        self.pkg_label = ctk.CTkLabel(meta, text="No package selected", anchor="w", justify="left")
        self.pkg_label.pack(side="left", fill="x", expand=True)

        self.strip_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            left,
            text="Strip app extensions (recommended for free Apple IDs — avoids extra App IDs)",
            variable=self.strip_var,
            text_color=MUTED,
        ).pack(anchor="w", padx=16, pady=8)

        self.sideload_btn = ctk.CTkButton(
            left, text="Sideload", height=40, fg_color=ACCENT, hover_color="#6A4BE6", command=self.start_sideload
        )
        self.sideload_btn.pack(fill="x", padx=16, pady=(8, 6))
        self.progress = ctk.CTkProgressBar(left, progress_color=ACCENT)
        self.progress.pack(fill="x", padx=16, pady=(4, 4))
        self.progress.set(0)
        self.status = ctk.CTkLabel(
            left,
            text="Ready",
            text_color=MUTED,
            anchor="w",
            justify="left",
            wraplength=520,
        )
        self.status.pack(fill="x", padx=16, pady=(0, 6))
        self.trust = ctk.CTkLabel(
            left,
            text="After install: Settings → General → VPN & Device Management → trust your Apple ID.",
            text_color=MUTED,
            wraplength=520,
            anchor="w",
            justify="left",
        )
        self.trust.pack(fill="x", padx=16, pady=(0, 16))

        right = ctk.CTkFrame(body, fg_color=CARD, corner_radius=12, width=340)
        right.pack(side="right", fill="both", padx=(8, 0))
        right.pack_propagate(False)
        head = ctk.CTkFrame(right, fg_color="transparent")
        head.pack(fill="x", padx=12, pady=(12, 4))
        ctk.CTkLabel(head, text="Sideloaded apps", font=ctk.CTkFont(size=16, weight="bold")).pack(side="left")
        ctk.CTkButton(head, text="Refresh list", width=90, fg_color="#2A2E3A", command=self.reload_apps).pack(side="right")
        self.apps_frame = ctk.CTkScrollableFrame(right, fg_color="transparent")
        self.apps_frame.pack(fill="both", expand=True, padx=8, pady=8)

        foot = ctk.CTkLabel(
            self,
            text="TrollStore does not work on iOS 26. .tipa files are signed and installed like normal IPAs (7-day free certs).",
            text_color=MUTED,
            wraplength=900,
        )
        foot.pack(fill="x", padx=22, pady=(0, 12))

    def _account_text(self) -> str:
        if self.email:
            return f"Apple ID  ·  {self.email}"
        return "Apple ID  ·  not signed in"

    def _set_status(self, text: str, *, error: bool = False, pct: int | None = None) -> None:
        self.status.configure(text=text, text_color=ERR if error else MUTED)
        if pct is not None:
            self.progress.set(max(0, min(100, pct)) / 100)

    def _pump(self) -> None:
        try:
            while True:
                fn = self._events.get_nowait()
                fn()
        except queue.Empty:
            pass
        self.after(80, self._pump)

    def ui(self, fn) -> None:
        self._events.put(fn)

    def _poll_device(self) -> None:
        if not self._busy:
            threading.Thread(target=self._refresh_device_bg, daemon=True).start()
        self.after(5000, self._poll_device)

    def refresh_device(self) -> None:
        threading.Thread(target=self._refresh_device_bg, daemon=True).start()

    def _refresh_device_bg(self) -> None:
        try:
            devices = list_usb_devices()
        except Exception as exc:
            self.ui(lambda: self._show_device(None, str(exc)))
            return
        device = devices[0] if devices else None
        self.ui(lambda: self._show_device(device, None))

    def _show_device(self, device: ConnectedDevice | None, error: str | None) -> None:
        self.device = device
        if error:
            self.device_label.configure(text=f"Device error: {error}", text_color=ERR)
            self.udid_label.configure(text="")
            return
        if device is None:
            self.device_label.configure(text="No iPhone on USB", text_color=WARN)
            self.udid_label.configure(text="Plug in a data cable, unlock, and tap Trust.")
            return
        color = OK if device.paired and device.developer_mode is not False else WARN
        self.device_label.configure(text=device.summary, text_color=color)
        extra = f"UDID  {device.udid}"
        if not device.paired:
            extra += "  ·  tap Trust This Computer"
        elif device.developer_mode is False:
            extra += "  ·  enable Developer Mode"
        self.udid_label.configure(text=extra)

    def sign_in(self) -> None:
        dlg = LoginDialog(self, self.email)
        self.wait_window(dlg)
        if not dlg.result:
            return
        email, password = dlg.result
        self.email = email
        from kikeloader.store.secrets import set_apple_password
        from kikeloader.store.accounts import remember_account

        try:
            set_apple_password(email, password)
            remember_account(email)
        except Exception:
            pass
        self.account_label.configure(text=self._account_text())
        self._set_status("Apple ID saved. It will be used on the next sideload.")

    def browse(self) -> None:
        from tkinter import filedialog

        path = filedialog.askopenfilename(
            title="Choose IPA or TIPA",
            filetypes=[("iOS apps", "*.ipa *.tipa"), ("All files", "*.*")],
        )
        if path:
            self._load_package(path)

    def _on_drop(self, event) -> None:  # type: ignore[no-untyped-def]
        raw = event.data.strip()
        if raw.startswith("{") and raw.endswith("}"):
            raw = raw[1:-1]
        path = raw.split("} {")[0].strip().strip("{}")
        if path:
            self._load_package(path)

    def _load_package(self, path: str) -> None:
        try:
            info = inspect_package(path)
        except EncryptedIpaError as exc:
            self.package = None
            self.pkg_label.configure(text=str(exc))
            self._set_status(str(exc), error=True)
            return
        except PackageError as exc:
            self.package = None
            self.pkg_label.configure(text=str(exc))
            self._set_status(str(exc), error=True)
            return
        self.package = info
        extra = f"{info.display_name}\n{info.bundle_id}  ·  {info.version or 'unknown version'}"
        if info.suffix == ".tipa":
            extra += "\n.tipa treated as IPA (no TrollStore on iOS 26)"
        if info.has_extensions and self.strip_var.get():
            extra += "\nApp extensions will be stripped"
        self.pkg_label.configure(text=extra)
        self._set_icon(info.icon_png)
        self._set_status(f"Loaded {info.display_name}")

    def _set_icon(self, png: bytes | None) -> None:
        if not png:
            self.icon_label.configure(image=None, text="")
            self._icon_image = None
            return
        try:
            img = Image.open(BytesIO(png)).convert("RGBA").resize((56, 56))
            ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=(56, 56))
            self._icon_image = ctk_img
            self.icon_label.configure(image=ctk_img, text="")
        except Exception:
            self.icon_label.configure(image=None, text="")
            self._icon_image = None

    def _two_factor(self, prompt: str) -> str:
        box: queue.Queue[str] = queue.Queue()

        def ask() -> None:
            dialog = ctk.CTkInputDialog(text=prompt, title="Apple ID verification")
            raw = dialog.get_input() or ""
            box.put(re.sub(r"\D", "", raw))

        self.ui(ask)
        try:
            return box.get(timeout=300)
        except queue.Empty:
            return ""

    def _credentials(self) -> tuple[str, str] | None:
        email = self.email
        password = get_apple_password(email) if email else None
        if email and password:
            return email, password
        dlg = LoginDialog(self, email)
        self.wait_window(dlg)
        if not dlg.result:
            return None
        self.email = dlg.result[0]
        self.account_label.configure(text=self._account_text())
        return dlg.result

    def start_sideload(self) -> None:
        if self._busy:
            return
        if self.package is None:
            self._set_status("Choose an .ipa or .tipa first.", error=True)
            return
        creds = self._credentials()
        if not creds:
            return
        email, password = creds
        path = str(self.package.path)
        udid = self.device.udid if self.device else None
        strip = bool(self.strip_var.get())
        self._busy = True
        self.sideload_btn.configure(state="disabled")
        self._set_status("Starting…", pct=1)

        def work() -> None:
            try:
                record = sideload(
                    path,
                    email,
                    password,
                    udid=udid,
                    strip_extensions=strip,
                    two_factor=self._two_factor,
                    progress=lambda msg, pct: self.ui(lambda m=msg, p=pct: self._set_status(m, pct=p)),
                )
            except Exception as exc:
                message = str(exc) or type(exc).__name__
                self.ui(lambda: self._sideload_done(error=message))
                return
            self.ui(lambda: self._sideload_done(record=record))

        threading.Thread(target=work, daemon=True).start()

    def _sideload_done(self, record=None, error: str | None = None) -> None:
        self._busy = False
        self.sideload_btn.configure(state="normal")
        if error:
            self._set_status(error, error=True)
            return
        name = record.name if record else "App"
        self._set_status(
            f"{name} installed. Trust this Apple ID under Settings → General → VPN & Device Management.",
            pct=100,
        )
        self.reload_apps()

    def reload_apps(self) -> None:
        threading.Thread(target=self._reload_apps_bg, daemon=True).start()

    def _reload_apps_bg(self) -> None:
        udid = self.device.udid if self.device else None
        device_apps = []
        if udid:
            try:
                device_apps = list_user_apps(udid)
            except Exception:
                device_apps = []
        local = list_installs()
        self.ui(lambda: self._render_apps(device_apps, local, udid))

    def _render_apps(self, device_apps: list[dict], local, udid: str | None) -> None:
        for child in self.apps_frame.winfo_children():
            child.destroy()
        by_id = {r.bundle_id: r for r in local if (not udid or r.udid == udid)}
        seen = set()
        rows = []
        for app in device_apps:
            bid = app["bundle_id"]
            seen.add(bid)
            rec = by_id.get(bid)
            days = rec.days_left() if rec else None
            rows.append((app["name"], bid, days, True))
        for rec in local:
            if rec.bundle_id in seen:
                continue
            if udid and rec.udid != udid:
                continue
            rows.append((rec.name, rec.bundle_id, rec.days_left(), False))
        if not rows:
            ctk.CTkLabel(self.apps_frame, text="Nothing sideloaded yet.", text_color=MUTED).pack(anchor="w")
            return
        for name, bid, days, on_device in rows:
            card = ctk.CTkFrame(self.apps_frame, fg_color="#12141C", corner_radius=8)
            card.pack(fill="x", pady=6)
            expiry = "unknown expiry"
            if days is None:
                expiry = "free cert · refresh weekly"
            elif days < 0:
                expiry = "expired — refresh"
            elif days == 0:
                expiry = "expires today"
            else:
                expiry = f"{days} day{'s' if days != 1 else ''} left"
            if not on_device:
                expiry += " · not on this iPhone"
            ctk.CTkLabel(card, text=name, anchor="w", font=ctk.CTkFont(weight="bold")).pack(fill="x", padx=10, pady=(8, 0))
            ctk.CTkLabel(card, text=f"{bid}\n{expiry}", anchor="w", text_color=MUTED, justify="left").pack(
                fill="x", padx=10
            )
            btns = ctk.CTkFrame(card, fg_color="transparent")
            btns.pack(fill="x", padx=8, pady=(4, 8))
            ctk.CTkButton(
                btns, text="Refresh", width=80, fg_color="#2A2E3A", command=lambda b=bid: self.start_refresh(b)
            ).pack(side="left", padx=4)
            ctk.CTkButton(
                btns, text="Uninstall", width=80, fg_color="#3A1F2A", hover_color="#5A2A38", command=lambda b=bid: self.start_uninstall(b)
            ).pack(side="left", padx=4)

    def start_refresh(self, bundle_id: str) -> None:
        if self._busy:
            return
        creds = self._credentials()
        if not creds:
            return
        email, password = creds
        udid = self.device.udid if self.device else None
        strip = bool(self.strip_var.get())
        self._busy = True
        self.sideload_btn.configure(state="disabled")

        def work() -> None:
            try:
                record = refresh_install(
                    bundle_id,
                    email,
                    password,
                    udid=udid,
                    strip_extensions=strip,
                    two_factor=self._two_factor,
                    progress=lambda msg, pct: self.ui(lambda m=msg, p=pct: self._set_status(m, pct=p)),
                )
            except Exception as exc:
                self.ui(lambda: self._sideload_done(error=str(exc)))
                return
            self.ui(lambda: self._sideload_done(record=record))

        threading.Thread(target=work, daemon=True).start()

    def start_uninstall(self, bundle_id: str) -> None:
        if not self.device:
            self._set_status("Connect an iPhone first.", error=True)
            return

        def work() -> None:
            try:
                uninstall_app(self.device.udid, bundle_id)  # type: ignore[union-attr]
                forget_install(bundle_id, self.device.udid)  # type: ignore[union-attr]
            except Exception as exc:
                self.ui(lambda: self._set_status(str(exc), error=True))
                return
            self.ui(lambda: (self._set_status(f"Uninstalled {bundle_id}"), self.reload_apps()))

        threading.Thread(target=work, daemon=True).start()

    def show_doctor(self) -> None:
        win = ctk.CTkToplevel(self)
        win.title("Doctor")
        win.geometry("640x480")
        box = ctk.CTkTextbox(win, wrap="word")
        box.pack(fill="both", expand=True, padx=12, pady=12)
        box.insert("1.0", "Running checks…")

        def work() -> None:
            text = format_doctor(run_doctor())
            self.ui(lambda: (box.delete("1.0", "end"), box.insert("1.0", text)))

        threading.Thread(target=work, daemon=True).start()


def run_app() -> None:
    app = KikeApp()
    app.mainloop()
