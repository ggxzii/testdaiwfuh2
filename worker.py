from __future__ import annotations

import random
import re
import string
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from config import AppConfig
from emu import AdbClient, UiNode
from proxy_mgr import LocalProxyRelay, ProxyEntry, ProxyManager
from tempmail import TempMailError, TempMailVIPClient


@dataclass
class AccountResult:
    username: str
    password: str
    email: str


def generate_username(prefix: str) -> str:
    clean = "".join(c for c in prefix.lower() if c.isalnum())[:6] or "user"
    suffix_len = max(4, 10 - len(clean))
    chars = string.ascii_lowercase + string.digits
    suffix = "".join(random.choices(chars, k=suffix_len))
    return f"{clean}{suffix}"


def generate_password(prefix: str) -> str:
    clean = "".join(c for c in prefix if c.isalnum())[:6] or "APQT"
    tail = "".join(random.choices(string.ascii_letters + string.digits, k=6))
    return f"{clean}@{tail}1"


class RegWorker(threading.Thread):
    """Runs Garena registration inside an Android emulator via ADB + UIAutomator."""

    def __init__(
        self,
        worker_id: int,
        serial: str,
        cfg: AppConfig,
        proxy_mgr: ProxyManager,
        mail_client: TempMailVIPClient,
        stop_event: threading.Event,
        txt_queue: list[str],
        txt_lock: threading.Lock,
        on_status: Callable[[int, str, Optional[str]], None],
        on_success: Callable[[AccountResult], None],
        on_fail: Callable[[str], None],
    ) -> None:
        super().__init__(daemon=True)
        self.worker_id = worker_id
        self.serial = serial
        self.cfg = cfg
        self.proxy_mgr = proxy_mgr
        self.mail_client = mail_client
        self.stop_event = stop_event
        self.txt_queue = txt_queue
        self.txt_lock = txt_lock
        self.on_status = on_status
        self.on_success = on_success
        self.on_fail = on_fail
        self.adb = AdbClient(serial=serial, adb_path=cfg.adb_path)
        self.relay: Optional[LocalProxyRelay] = None
        self._acc_count_on_proxy = 0

    def set_proxy(self, proxy: Optional[ProxyEntry]) -> None:
        if self.relay:
            self.relay.set_upstream(proxy)

    def _emit(self, msg: str) -> None:
        self.on_status(self.worker_id, msg, self.serial)

    def _next_username(self) -> str:
        if self.cfg.use_txt_accounts:
            with self.txt_lock:
                if self.txt_queue:
                    raw = self.txt_queue.pop(0).strip()
                    if raw:
                        return raw.split(":")[0].strip()
        return generate_username(self.cfg.prefix)

    def _pick_domain(self) -> Optional[str]:
        pool = [d for d in self.cfg.enabled_domains if d not in self.cfg.banned_domains]
        if not pool:
            pool = [d for d in self.cfg.domains if d not in self.cfg.banned_domains]
        return random.choice(pool) if pool else None

    def _open_sso_register(self) -> bool:
        self._emit(f"Launching {self.cfg.garena_package}...")
        if self.cfg.clear_app_data:
            self.adb.clear_data(self.cfg.garena_package)
        else:
            self.adb.force_stop(self.cfg.garena_package)
        time.sleep(0.5)
        self.adb.launch_app(self.cfg.garena_package)

        # Wait for home screen or drawer
        home_node = self.adb.wait_for_any_text(
            ("ไม่ได้ล็อกอิน", "กดเพื่อล็อกอิน", "Not logged in", "Tap to login", "LATEST", "FORUM", "RoV"),
            timeout=25.0,
            poll=1.2,
            stop_event=self.stop_event,
        )
        if not home_node:
            return False

        # Open left profile drawer if not already open
        nodes = self.adb.dump_ui()
        login_entry = self.adb.find_any_text(nodes, ("ไม่ได้ล็อกอิน", "กดเพื่อล็อกอิน", "Not logged in", "Tap to login"))
        if not login_entry:
            # Tap top-left avatar icon
            top_left = [n for n in nodes if n.clickable and n.bounds[0] < 140 and n.bounds[1] < 160]
            if top_left:
                self.adb.tap(*top_left[0].center)
            else:
                self.adb.tap(54, 96)
            login_entry = self.adb.wait_for_any_text(
                ("ไม่ได้ล็อกอิน", "กดเพื่อล็อกอิน", "Not logged in", "Tap to login"),
                timeout=10.0,
                poll=0.8,
                stop_event=self.stop_event,
            )
            if not login_entry:
                return False

        self._emit("Opening login...")
        self.adb.tap(*login_entry.center)

        reg_btn = self.adb.wait_for_any_text(
            ("สมัคร", "Register", "Sign Up"),
            timeout=12.0,
            poll=0.8,
            stop_event=self.stop_event,
        )
        if not reg_btn:
            return False
        self.adb.tap(*reg_btn.center)

        email_reg_btn = self.adb.wait_for_any_text(
            ("ลงทะเบียนด้วยอีเมล", "Register with email", "Register by Email"),
            timeout=12.0,
            poll=0.8,
            stop_event=self.stop_event,
        )
        if not email_reg_btn:
            return False
        self.adb.tap(*email_reg_btn.center)
        return True

    def _wait_edit_fields(self, min_count: int = 4, timeout: float = 20.0) -> list[UiNode]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.stop_event.is_set():
                return []
            nodes = self.adb.dump_ui()
            edits = [n for n in nodes if "EditText" in n.cls]
            if len(edits) >= min_count:
                edits.sort(key=lambda n: n.bounds[1])
                return edits
            time.sleep(1.0)
        return []

    def _register_one(self, username: str, password: str, email: str, inbox) -> bool:
        if not self._open_sso_register():
            return False

        self._emit("Waiting for SSO form...")
        edits = self._wait_edit_fields(min_count=4, timeout=20.0)
        if len(edits) < 4:
            return False

        self._emit("Filling SSO form...")
        self.adb.clear_field_and_type(edits[0], username)
        self.adb.clear_field_and_type(edits[1], password)
        self.adb.clear_field_and_type(edits[2], password)
        self.adb.clear_field_and_type(edits[3], email)

        # Hide keyboard if open
        self.adb.keyevent(4)  # KEYCODE_BACK
        time.sleep(0.4)

        nodes = self.adb.dump_ui()
        # If this region's SSO form includes an inline GET CODE button, click it and handle OTP
        get_code = self.adb.find_any_text(nodes, ("GET CODE", "Get Code", "รับรหัส", "NHẬN MÃ"))
        if get_code:
            self.adb.tap(*get_code.center)
            self._emit("Waiting for manual slider in emulator...")
            deadline = time.monotonic() + 120.0
            sent = False
            while time.monotonic() < deadline and not self.stop_event.is_set():
                cur_nodes = self.adb.dump_ui()
                joined = " ".join(n.label for n in cur_nodes)
                if re.search(r"\b(?:Wait\s*\d+s|รอ\s*\d+|Chờ\s*\d+s|\d{1,2}s)\b", joined, re.I):
                    sent = True
                    break
                time.sleep(0.8)
            if not sent:
                return False

            self._emit("Polling Driftz OTP...")
            otp = self.mail_client.poll_otp(inbox, timeout=60.0, poll_interval=1.2, stop_event=self.stop_event)
            edits = self._wait_edit_fields(min_count=5, timeout=5.0)
            if len(edits) >= 5:
                self._emit(f"Entering OTP {otp}...")
                self.adb.clear_field_and_type(edits[4], otp)

        # Tap Register button
        nodes = self.adb.dump_ui()
        submit = self.adb.find_any_text(nodes, ("ลงทะเบียน", "Register Now", "Register", "Đăng Ký Ngay"))
        if not submit:
            return False
        self._emit("Submitting registration...")
        self.adb.tap(*submit.center)

        # Wait for confirmation (or manual slider/verification in emulator if prompted)
        self._emit("Waiting for confirmation (complete slider in emu if shown)...")
        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline:
            if self.stop_event.is_set():
                return False
            cur_nodes = self.adb.dump_ui()
            joined = " ".join(n.label for n in cur_nodes).lower()
            if any(
                tok in joined
                for tok in (
                    "ขอบคุณ",
                    "thank you for creating",
                    "successfully",
                    "สำเร็จ",
                    "account center",
                    username.lower(),
                )
            ):
                return True
            time.sleep(1.0)
        return False

    def run(self) -> None:
        relay_port = 0
        current_proxy = self.proxy_mgr.current()
        if current_proxy:
            self.relay = LocalProxyRelay(current_proxy)
            relay_port = self.relay.start()
            self.adb.set_proxy(relay_port)
            self._emit(f"Proxy -> {current_proxy.display}")
        else:
            self.adb.clear_proxy(0)

        try:
            while not self.stop_event.is_set():
                if self.relay and self.cfg.rotate_proxy_every_n > 0 and self._acc_count_on_proxy >= self.cfg.rotate_proxy_every_n:
                    current_proxy = self.proxy_mgr.next_proxy()
                    self.relay.set_upstream(current_proxy)
                    self._acc_count_on_proxy = 0

                username = self._next_username()
                password = generate_password(self.cfg.password_prefix)
                domain = self._pick_domain()

                self._emit(f"Creating inbox ({domain or 'auto'})...")
                try:
                    inbox = self.mail_client.create_inbox(domain)
                except TempMailError as exc:
                    self.on_fail(f"E{self.worker_id}: {exc}")
                    time.sleep(2.0)
                    continue

                self._emit(f"{username} | {inbox.email}")
                try:
                    ok = self._register_one(username, password, inbox.email, inbox)
                    if ok:
                        self._acc_count_on_proxy += 1
                        self.on_success(AccountResult(username=username, password=password, email=inbox.email))
                    else:
                        if not self.stop_event.is_set():
                            self.on_fail(f"E{self.worker_id}: Registration failed ({username})")
                except Exception as exc:
                    if not self.stop_event.is_set():
                        self.on_fail(f"E{self.worker_id}: {exc}")
        finally:
            if relay_port > 0:
                self.adb.clear_proxy(relay_port)
            if self.relay:
                self.relay.stop()
                self.relay = None
