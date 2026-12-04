from __future__ import annotations

import random
import re
import string
import threading
import time
from dataclasses import dataclass
from typing import Optional

import requests

OTP_RE = re.compile(r"\b(\d{6})\b")


@dataclass
class TempInbox:
    email: str
    inbox_id: str = ""
    alias: str = ""


class TempMailError(RuntimeError):
    pass


class TempMailVIPClient:
    """Client for vwh/temp-mail worker API (https://api.driftz.net).

    Keyless for public/temp domains; optional API key for private domains.
    """

    def __init__(self, base_url: str, api_keys: list[str]) -> None:
        self.base_url = (base_url or "https://api.driftz.net").rstrip("/")
        self._lock = threading.Lock()
        self._keys = [k.strip() for k in api_keys if k.strip()]
        self._key_idx = 0

    def update_keys(self, api_keys: list[str]) -> None:
        with self._lock:
            self._keys = [k.strip() for k in api_keys if k.strip()]
            self._key_idx = 0

    def _current_key(self) -> Optional[str]:
        with self._lock:
            if not self._keys:
                return None
            return self._keys[self._key_idx % len(self._keys)]

    def _rotate_key(self) -> bool:
        with self._lock:
            if len(self._keys) <= 1:
                return False
            self._key_idx = (self._key_idx + 1) % len(self._keys)
            return True

    def _request(self, method: str, path: str, **kwargs) -> dict:
        attempts = max(1, len(self._keys))
        last_err: Optional[Exception] = None

        for _ in range(attempts):
            key = self._current_key()
            headers = dict(kwargs.pop("headers", {}) or {})
            if key:
                headers.setdefault("Authorization", f"Bearer {key}")
            url = f"{self.base_url}{path}"

            try:
                resp = requests.request(method, url, headers=headers, timeout=15, **kwargs)
                if resp.status_code in (401, 402, 429):
                    last_err = TempMailError(f"Mail API HTTP {resp.status_code}: {resp.text[:160]}")
                    if self._rotate_key():
                        continue
                    raise last_err
                data = resp.json()
                if resp.status_code >= 400 or (isinstance(data, dict) and data.get("success") is False):
                    err = data.get("error") if isinstance(data, dict) else resp.text[:160]
                    raise TempMailError(f"Mail API error ({resp.status_code}): {err}")
                return data
            except TempMailError:
                raise
            except Exception as exc:
                last_err = exc
                if self._rotate_key():
                    continue
                raise TempMailError(str(exc)) from exc

        raise TempMailError(str(last_err or "Mail API request failed"))

    def get_domains(self) -> list[str]:
        data = self._request("GET", "/domains")
        result = data.get("result") or {}
        domains: list[str] = []
        for group in ("public", "temp"):
            for d in result.get(group) or []:
                ds = str(d)
                if ds not in domains:
                    domains.append(ds)
        return domains

    def create_inbox(self, domain: Optional[str] = None) -> TempInbox:
        dom = (domain or "driftz.net").strip().lower()
        local = "".join(random.choices(string.ascii_lowercase + string.digits, k=10))
        email = f"{local}@{dom}"
        # Verify domain is accepted by hitting /emails/{email}
        self._request("GET", f"/emails/{email}")
        return TempInbox(email=email, inbox_id=email)

    def get_messages(self, inbox: TempInbox) -> list[dict]:
        data = self._request("GET", f"/emails/{inbox.email}")
        result = data.get("result") or {}
        return result.get("items") or []

    def get_message(self, msg_id: str) -> dict:
        data = self._request("GET", f"/inbox/{msg_id}")
        return data.get("result") or data

    @staticmethod
    def _extract_text(msg: dict) -> str:
        parts = [
            msg.get("subject", ""),
            msg.get("text_content", ""),
            msg.get("html_content", ""),
            msg.get("text", ""),
            msg.get("html", ""),
            msg.get("body", ""),
            msg.get("snippet", ""),
        ]
        return "\n".join(str(p) for p in parts if p)

    def poll_otp(
        self,
        inbox: TempInbox,
        timeout: float = 60.0,
        poll_interval: float = 1.2,
        stop_event: Optional[threading.Event] = None,
    ) -> str:
        deadline = time.monotonic() + timeout
        interval = max(1.0, poll_interval)
        while time.monotonic() < deadline:
            if stop_event and stop_event.is_set():
                raise TempMailError("Stopped")
            try:
                msgs = self.get_messages(inbox)
                for msg in msgs:
                    if not isinstance(msg, dict):
                        continue
                    combined = self._extract_text(msg)
                    msg_id = str(msg.get("id") or "")
                    if msg_id and not OTP_RE.search(combined):
                        try:
                            full = self.get_message(msg_id)
                            if isinstance(full, dict):
                                combined = f"{combined}\n{self._extract_text(full)}"
                        except Exception:
                            pass
                    if "garena" in combined.lower() or OTP_RE.search(combined):
                        m = OTP_RE.search(combined)
                        if m:
                            return m.group(1)
            except TempMailError:
                raise
            except Exception:
                pass
            time.sleep(interval)
        raise TempMailError("OTP timeout (60s)")
