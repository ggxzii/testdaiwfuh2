from __future__ import annotations

import base64
import socket
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Optional

import requests


@dataclass(frozen=True)
class ProxyEntry:
    raw: str
    host: str
    port: int
    username: str = ""
    password: str = ""

    @property
    def server_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def to_playwright(self) -> dict[str, str]:
        cfg: dict[str, str] = {"server": self.server_url}
        if self.username:
            cfg["username"] = self.username
            cfg["password"] = self.password
        return cfg

    def to_requests(self) -> dict[str, str]:
        if self.username:
            auth = f"{self.username}:{self.password}@"
        else:
            auth = ""
        url = f"http://{auth}{self.host}:{self.port}"
        return {"http": url, "https": url}

    @property
    def display(self) -> str:
        if self.username:
            return f"{self.username}@{self.host}:{self.port}"
        return f"{self.host}:{self.port}"


def parse_proxies(raw_text: str) -> list[ProxyEntry]:
    entries: list[ProxyEntry] = []
    seen: set[str] = set()
    for line in raw_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) < 2:
            continue
        host = parts[0].strip()
        try:
            port = int(parts[1].strip())
        except ValueError:
            continue
        user = parts[2].strip() if len(parts) >= 3 else ""
        pwd = ":".join(parts[3:]).strip() if len(parts) >= 4 else ""
        if line in seen:
            continue
        seen.add(line)
        entries.append(ProxyEntry(raw=line, host=host, port=port, username=user, password=pwd))
    return entries


def check_single_proxy(proxy: ProxyEntry, timeout: float = 8.0) -> bool:
    try:
        resp = requests.get(
            "https://api.ipify.org?format=json",
            proxies=proxy.to_requests(),
            timeout=timeout,
        )
        return resp.status_code == 200
    except Exception:
        return False


def check_proxies_batch(
    proxies: list[ProxyEntry],
    max_workers: int = 12,
    timeout: float = 8.0,
) -> tuple[list[ProxyEntry], list[ProxyEntry]]:
    live: list[ProxyEntry] = []
    dead: list[ProxyEntry] = []
    if not proxies:
        return live, dead

    with ThreadPoolExecutor(max_workers=min(max_workers, len(proxies))) as pool:
        future_map = {pool.submit(check_single_proxy, p, timeout): p for p in proxies}
        for fut in as_completed(future_map):
            p = future_map[fut]
            try:
                ok = fut.result()
            except Exception:
                ok = False
            (live if ok else dead).append(p)
    return live, dead


class ProxyManager:
    """Thread-safe round-robin proxy pool with manual advance."""

    def __init__(self, raw_text: str = "") -> None:
        self._lock = threading.Lock()
        self._proxies: list[ProxyEntry] = parse_proxies(raw_text)
        self._index: int = 0

    def reload(self, raw_text: str) -> int:
        with self._lock:
            self._proxies = parse_proxies(raw_text)
            self._index = 0
            return len(self._proxies)

    def count(self) -> int:
        with self._lock:
            return len(self._proxies)

    def current(self) -> Optional[ProxyEntry]:
        with self._lock:
            if not self._proxies:
                return None
            return self._proxies[self._index % len(self._proxies)]

    def next_proxy(self) -> Optional[ProxyEntry]:
        with self._lock:
            if not self._proxies:
                return None
            self._index = (self._index + 1) % len(self._proxies)
            return self._proxies[self._index]

    def all_proxies(self) -> list[ProxyEntry]:
        with self._lock:
            return list(self._proxies)


class LocalProxyRelay:
    """Local unauthenticated HTTP/CONNECT relay that injects upstream Proxy-Authorization.

    Lets Android emulators use host:port:user:pass proxies via `adb reverse` + `http_proxy`.
    """

    def __init__(self, upstream: Optional[ProxyEntry] = None) -> None:
        self._lock = threading.Lock()
        self._upstream: Optional[ProxyEntry] = upstream
        self._sock: Optional[socket.socket] = None
        self._running = False
        self.port: int = 0

    def set_upstream(self, upstream: Optional[ProxyEntry]) -> None:
        with self._lock:
            self._upstream = upstream

    def start(self) -> int:
        if self._running:
            return self.port
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(64)
        srv.settimeout(1.0)
        self._sock = srv
        self.port = srv.getsockname()[1]
        self._running = True
        threading.Thread(target=self._accept_loop, daemon=True).start()
        return self.port

    def stop(self) -> None:
        self._running = False
        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None

    def _accept_loop(self) -> None:
        while self._running and self._sock:
            try:
                client, _ = self._sock.accept()
            except socket.timeout:
                continue
            except Exception:
                break
            threading.Thread(target=self._handle_client, args=(client,), daemon=True).start()

    @staticmethod
    def _pipe(src: socket.socket, dst: socket.socket) -> None:
        try:
            while True:
                data = src.recv(16384)
                if not data:
                    break
                dst.sendall(data)
        except Exception:
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except Exception:
                pass

    def _handle_client(self, client: socket.socket) -> None:
        remote: Optional[socket.socket] = None
        try:
            client.settimeout(15.0)
            buf = b""
            while b"\r\n\r\n" not in buf and len(buf) < 65536:
                chunk = client.recv(4096)
                if not chunk:
                    return
                buf += chunk

            header_end = buf.find(b"\r\n\r\n")
            if header_end == -1:
                return
            head = buf[:header_end].decode("latin-1", errors="ignore")
            rest = buf[header_end + 4 :]

            lines = head.split("\r\n")
            if not lines:
                return
            req_line = lines[0]

            with self._lock:
                up = self._upstream
            if not up:
                client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                return

            remote = socket.create_connection((up.host, up.port), timeout=15.0)
            out_lines = [req_line]
            for ln in lines[1:]:
                if ln.lower().startswith("proxy-authorization:"):
                    continue
                out_lines.append(ln)
            if up.username:
                token = base64.b64encode(f"{up.username}:{up.password}".encode("utf-8")).decode("ascii")
                out_lines.append(f"Proxy-Authorization: Basic {token}")

            payload = ("\r\n".join(out_lines) + "\r\n\r\n").encode("latin-1") + rest
            remote.sendall(payload)

            client.settimeout(None)
            remote.settimeout(None)
            t1 = threading.Thread(target=self._pipe, args=(client, remote), daemon=True)
            t2 = threading.Thread(target=self._pipe, args=(remote, client), daemon=True)
            t1.start()
            t2.start()
            t1.join()
            t2.join()
        except Exception:
            pass
        finally:
            for s in (client, remote):
                if s:
                    try:
                        s.close()
                    except Exception:
                        pass
