from __future__ import annotations

import re
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Iterable, Optional

BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


@dataclass
class UiNode:
    text: str
    desc: str
    res_id: str
    cls: str
    clickable: bool
    bounds: tuple[int, int, int, int]

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bounds
        return (x1 + x2) // 2, (y1 + y2) // 2

    @property
    def label(self) -> str:
        return self.text or self.desc


def list_adb_devices(adb_path: str = "adb") -> list[str]:
    try:
        out = subprocess.check_output(
            [adb_path, "devices"],
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=8,
        )
    except Exception:
        return []
    devices: list[str] = []
    for line in out.splitlines()[1:]:
        parts = line.strip().split()
        if len(parts) >= 2 and parts[1] == "device":
            devices.append(parts[0])
    return devices


class AdbClient:
    """Lightweight ADB + UIAutomator wrapper for Android emulators (LDPlayer, etc.)."""

    def __init__(self, serial: str, adb_path: str = "adb") -> None:
        self.serial = serial
        self.adb_path = adb_path

    def _run(self, *args: str, timeout: float = 15.0) -> str:
        cmd = [self.adb_path, "-s", self.serial, *args]
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=timeout,
        )
        return res.stdout or ""

    def force_stop(self, package: str) -> None:
        self._run("shell", "am", "force-stop", package)

    def clear_data(self, package: str) -> None:
        self._run("shell", "pm", "clear", package)

    def launch_app(self, package: str) -> None:
        self._run(
            "shell",
            "monkey",
            "-p",
            package,
            "-c",
            "android.intent.category.LAUNCHER",
            "1",
        )

    def set_proxy(self, local_port: int) -> None:
        self._run("reverse", f"tcp:{local_port}", f"tcp:{local_port}")
        self._run("shell", "settings", "put", "global", "http_proxy", f"127.0.0.1:{local_port}")

    def clear_proxy(self, local_port: int = 0) -> None:
        self._run("shell", "settings", "put", "global", "http_proxy", ":0")
        if local_port > 0:
            self._run("reverse", "--remove", f"tcp:{local_port}")

    def tap(self, x: int, y: int) -> None:
        self._run("shell", "input", "tap", str(x), str(y))

    def keyevent(self, code: int) -> None:
        self._run("shell", "input", "keyevent", str(code))

    def input_text(self, text: str) -> None:
        # Escape characters that break Android `input text`
        escaped = (
            text.replace("\\", "\\\\")
            .replace(" ", "%s")
            .replace("&", "\\&")
            .replace("<", "\\<")
            .replace(">", "\\>")
            .replace("(", "\\(")
            .replace(")", "\\)")
            .replace("|", "\\|")
            .replace(";", "\\;")
            .replace("'", "\\'")
            .replace('"', '\\"')
        )
        self._run("shell", "input", "text", escaped)

    def clear_field_and_type(self, node: UiNode, text: str) -> None:
        x, y = node.center
        self.tap(x, y)
        time.sleep(0.2)
        # Move to end & backspace existing text if any
        if node.text:
            self.keyevent(123)  # KEYCODE_MOVE_END
            for _ in range(min(len(node.text) + 2, 40)):
                self.keyevent(67)  # KEYCODE_DEL
        self.input_text(text)

    def dump_ui(self) -> list[UiNode]:
        self._run("shell", "uiautomator", "dump", "/sdcard/uidump.xml", timeout=15.0)
        xml_str = self._run("shell", "cat", "/sdcard/uidump.xml", timeout=10.0)
        start = xml_str.find("<hierarchy")
        if start == -1:
            return []
        xml_str = xml_str[start:]
        try:
            root = ET.fromstring(xml_str)
        except ET.ParseError:
            return []

        nodes: list[UiNode] = []
        for el in root.iter("node"):
            m = BOUNDS_RE.search(el.attrib.get("bounds", ""))
            if not m:
                continue
            bounds = (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)))
            nodes.append(
                UiNode(
                    text=el.attrib.get("text", ""),
                    desc=el.attrib.get("content-desc", ""),
                    res_id=el.attrib.get("resource-id", ""),
                    cls=el.attrib.get("class", ""),
                    clickable=el.attrib.get("clickable", "false") == "true",
                    bounds=bounds,
                )
            )
        return nodes

    def find_any_text(self, nodes: list[UiNode], keywords: Iterable[str]) -> Optional[UiNode]:
        kws = [k.lower() for k in keywords]
        for n in nodes:
            lbl = n.label.lower()
            if any(k in lbl for k in kws):
                return n
        return None

    def wait_for_any_text(
        self,
        keywords: Iterable[str],
        timeout: float = 20.0,
        poll: float = 1.0,
        stop_event=None,
    ) -> Optional[UiNode]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if stop_event and stop_event.is_set():
                return None
            nodes = self.dump_ui()
            hit = self.find_any_text(nodes, keywords)
            if hit:
                return hit
            time.sleep(poll)
        return None
