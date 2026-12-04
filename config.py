from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
ACCOUNTS_PATH = BASE_DIR / "accounts.json"

GARENA_REGISTER_URL = "https://sso.garena.com/universal/register"

DRIFTZ_BASE_URL = "https://api.driftz.net"


@dataclass
class AppConfig:
    prefix: str = "user"
    password_prefix: str = "APQT"
    threads: int = 1
    use_txt_accounts: bool = False
    txt_accounts: list[str] = field(default_factory=list)

    api_provider: str = "Driftz (vwh/temp-mail)"
    tempmail_base_url: str = DRIFTZ_BASE_URL
    api_keys: list[str] = field(default_factory=list)
    domains: list[str] = field(
        default_factory=lambda: [
            "driftz.net",
            "hacktivc.com",
            "kuruptd.ink",
            "lifetalk.us",
            "vwh.sh",
            "z44d.pro",
        ]
    )
    enabled_domains: list[str] = field(
        default_factory=lambda: [
            "driftz.net",
            "hacktivc.com",
            "kuruptd.ink",
            "lifetalk.us",
            "vwh.sh",
            "z44d.pro",
        ]
    )
    banned_domains: list[str] = field(default_factory=list)

    fake_webview: bool = True
    language_mode: str = "Mix SEA"
    timezone_id: str = "Asia/Ho_Chi_Minh"
    rotate_profile_per_acc: bool = True

    proxy_type: str = "HTTP"
    proxies_raw: str = ""
    rotate_proxy_every_n: int = 3

    show_webview: bool = True
    country_label: str = "Thailand"

    adb_path: str = "adb"
    garena_package: str = "com.garena.gas"
    clear_app_data: bool = True


def load_config() -> AppConfig:
    if not CONFIG_PATH.exists():
        cfg = AppConfig()
        save_config(cfg)
        return cfg
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        valid = {f.name for f in AppConfig.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid}
        return AppConfig(**filtered)
    except Exception:
        return AppConfig()


def save_config(cfg: AppConfig) -> None:
    CONFIG_PATH.write_text(
        json.dumps(asdict(cfg), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def load_accounts() -> list[dict[str, str]]:
    if not ACCOUNTS_PATH.exists():
        return []
    try:
        data = json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_accounts(accounts: list[dict[str, str]]) -> None:
    ACCOUNTS_PATH.write_text(
        json.dumps(accounts, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
