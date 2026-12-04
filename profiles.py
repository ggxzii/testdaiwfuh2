from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class DeviceProfile:
    name: str
    user_agent: str
    width: int
    height: int
    device_scale_factor: float
    locale: str
    timezone_id: str


DEVICE_POOL: list[DeviceProfile] = [
    DeviceProfile(
        name="Xiaomi 23078PND5G",
        user_agent=(
            "Mozilla/5.0 (Linux; Android 14; 23078PND5G) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.6478.122 Mobile Safari/537.36"
        ),
        width=412,
        height=915,
        device_scale_factor=3.0,
        locale="vi-VN",
        timezone_id="Asia/Ho_Chi_Minh",
    ),
    DeviceProfile(
        name="Samsung Galaxy S24 Ultra",
        user_agent=(
            "Mozilla/5.0 (Linux; Android 14; SM-S928B) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/127.0.6533.84 Mobile Safari/537.36"
        ),
        width=412,
        height=892,
        device_scale_factor=3.0,
        locale="vi-VN",
        timezone_id="Asia/Ho_Chi_Minh",
    ),
    DeviceProfile(
        name="Google Pixel 8 Pro",
        user_agent=(
            "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.6478.186 Mobile Safari/537.36"
        ),
        width=412,
        height=915,
        device_scale_factor=2.625,
        locale="en-US",
        timezone_id="Asia/Ho_Chi_Minh",
    ),
    DeviceProfile(
        name="OPPO Find X7",
        user_agent=(
            "Mozilla/5.0 (Linux; Android 14; PHZ110) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/125.0.6422.165 Mobile Safari/537.36"
        ),
        width=412,
        height=915,
        device_scale_factor=3.0,
        locale="th-TH",
        timezone_id="Asia/Bangkok",
    ),
    DeviceProfile(
        name="Samsung Galaxy A54 5G",
        user_agent=(
            "Mozilla/5.0 (Linux; Android 13; SM-A546E) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.6367.179 Mobile Safari/537.36"
        ),
        width=390,
        height=844,
        device_scale_factor=2.625,
        locale="en-SG",
        timezone_id="Asia/Singapore",
    ),
    DeviceProfile(
        name="vivo V30 Pro",
        user_agent=(
            "Mozilla/5.0 (Linux; Android 14; V2319) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.6478.134 Mobile Safari/537.36"
        ),
        width=412,
        height=915,
        device_scale_factor=2.75,
        locale="id-ID",
        timezone_id="Asia/Jakarta",
    ),
]

SEA_LOCALES = ["vi-VN", "en-US", "th-TH", "id-ID", "en-SG", "ms-MY"]

TIMEZONE_MAP = {
    "VN (Ho Chi Minh)": "Asia/Ho_Chi_Minh",
    "TH (Bangkok)": "Asia/Bangkok",
    "SG (Singapore)": "Asia/Singapore",
    "ID (Jakarta)": "Asia/Jakarta",
}


def pick_profile(language_mode: str = "Mix SEA", timezone_id: str = "Asia/Ho_Chi_Minh") -> DeviceProfile:
    base = random.choice(DEVICE_POOL)
    if language_mode == "Mix SEA":
        locale = random.choice(SEA_LOCALES)
    elif language_mode in ("vi-VN", "en-US", "th-TH", "id-ID"):
        locale = language_mode
    else:
        locale = base.locale

    return DeviceProfile(
        name=base.name,
        user_agent=base.user_agent,
        width=base.width,
        height=base.height,
        device_scale_factor=base.device_scale_factor,
        locale=locale,
        timezone_id=timezone_id or base.timezone_id,
    )
