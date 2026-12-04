from __future__ import annotations

import threading
from tkinter import filedialog, messagebox
from typing import Optional

import customtkinter as ctk

from config import AppConfig, load_accounts, load_config, save_accounts, save_config
from emu import list_adb_devices
from proxy_mgr import ProxyManager, check_proxies_batch, parse_proxies
from tempmail import TempMailError, TempMailVIPClient
from worker import AccountResult, RegWorker

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

BG_ROOT = "#0d1117"
BG_CARD = "#161b22"
BG_INPUT = "#21262d"
BORDER_COLOR = "#30363d"
TEXT_MAIN = "#f0f6fc"
TEXT_MUTED = "#8b949e"
GREEN = "#238636"
RED = "#da3633"
BLUE = "#1f6feb"
ORANGE = "#d29922"

PAGE_SIZE = 50


class AutoRegApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.title("APQT AUTOREGGARENA")
        self.geometry("540x860")
        self.minsize(480, 740)
        self.configure(fg_color=BG_ROOT)

        self.cfg: AppConfig = load_config()
        self.accounts: list[dict[str, str]] = load_accounts()
        self.proxy_mgr = ProxyManager(self.cfg.proxies_raw)
        self.mail_client = TempMailVIPClient(self.cfg.tempmail_base_url, self.cfg.api_keys)
        self.emu_serials: list[str] = list_adb_devices(self.cfg.adb_path)

        self.ok_count = len(self.accounts)
        self.fail_count = 0
        self.current_page = 1
        self.stop_event = threading.Event()
        self.workers: list[RegWorker] = []
        self.txt_queue: list[str] = list(self.cfg.txt_accounts)
        self.txt_lock = threading.Lock()
        self.is_running = False

        self.domain_vars: dict[str, ctk.BooleanVar] = {}

        self.container = ctk.CTkFrame(self, fg_color=BG_ROOT)
        self.container.pack(fill="both", expand=True)

        self.main_frame = ctk.CTkFrame(self.container, fg_color=BG_ROOT)
        self.settings_frame = ctk.CTkScrollableFrame(self.container, fg_color=BG_ROOT)

        self._build_main_ui()
        self._build_settings_ui()
        self._show_main()
        self._refresh_header_summary()
        self._refresh_table()

    # ------------------------------------------------------------------ #
    # Main UI
    # ------------------------------------------------------------------ #
    def _build_main_ui(self) -> None:
        # Header
        hdr = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        hdr.pack(fill="x", padx=14, pady=(12, 8))

        title_box = ctk.CTkFrame(hdr, fg_color="transparent")
        title_box.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            title_box,
            text="APQT AUTOREGGARENA",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=TEXT_MAIN,
            anchor="w",
        ).pack(anchor="w")
        self.lbl_subtitle = ctk.CTkLabel(
            title_box,
            text="",
            font=ctk.CTkFont(size=12),
            text_color=TEXT_MUTED,
            anchor="w",
        )
        self.lbl_subtitle.pack(anchor="w")

        ctk.CTkButton(
            hdr,
            text="Settings",
            width=84,
            height=34,
            fg_color=BLUE,
            command=self._show_settings,
        ).pack(side="right", padx=(8, 0))

        # Auto Run card
        run_card = ctk.CTkFrame(self.main_frame, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER_COLOR)
        run_card.pack(fill="x", padx=14, pady=6)

        ctk.CTkLabel(
            run_card,
            text="Auto Run",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=TEXT_MUTED,
        ).pack(anchor="w", padx=12, pady=(10, 6))

        row1 = ctk.CTkFrame(run_card, fg_color="transparent")
        row1.pack(fill="x", padx=12, pady=4)
        self.ent_prefix = ctk.CTkEntry(row1, placeholder_text="User prefix (3-6)", fg_color=BG_INPUT, border_color=BORDER_COLOR)
        self.ent_prefix.insert(0, self.cfg.prefix)
        self.ent_prefix.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.ent_pass = ctk.CTkEntry(row1, placeholder_text="Pass prefix", fg_color=BG_INPUT, border_color=BORDER_COLOR)
        self.ent_pass.insert(0, self.cfg.password_prefix)
        self.ent_pass.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.ent_threads = ctk.CTkEntry(row1, width=78, placeholder_text="Threads", fg_color=BG_INPUT, border_color=BORDER_COLOR)
        self.ent_threads.insert(0, str(self.cfg.threads))
        self.ent_threads.pack(side="left")

        row2 = ctk.CTkFrame(run_card, fg_color="transparent")
        row2.pack(fill="x", padx=12, pady=6)
        ctk.CTkButton(row2, text="TXT Accounts", fg_color=BLUE, command=self._import_txt).pack(
            side="left", fill="x", expand=True, padx=(0, 6)
        )
        ctk.CTkButton(row2, text="Clear list", width=96, fg_color=RED, command=self._clear_txt).pack(side="left")

        self.lbl_txt_status = ctk.CTkLabel(
            run_card,
            text=self._txt_status_text(),
            font=ctk.CTkFont(size=12),
            text_color=TEXT_MUTED,
        )
        self.lbl_txt_status.pack(anchor="w", padx=12, pady=(0, 4))

        row3 = ctk.CTkFrame(run_card, fg_color="transparent")
        row3.pack(fill="x", padx=12, pady=(2, 12))
        self.lbl_domain_summary = ctk.CTkLabel(
            row3,
            text="",
            fg_color=BG_INPUT,
            corner_radius=8,
            height=34,
            anchor="w",
            padx=10,
        )
        self.lbl_domain_summary.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(row3, text="Select", width=80, fg_color="#1f8a70", command=self._show_settings).pack(side="left")

        # Action buttons
        act_row = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        act_row.pack(fill="x", padx=14, pady=6)

        self.btn_start = ctk.CTkButton(act_row, text="Start", fg_color=GREEN, height=38, command=self._toggle_run)
        self.btn_start.pack(side="left", fill="x", expand=True, padx=(0, 5))

        self.btn_webview = ctk.CTkButton(
            act_row,
            text="Scan Emu",
            fg_color=BLUE,
            height=38,
            width=90,
            command=self._scan_emulators,
        )
        self.btn_webview.pack(side="left", padx=(0, 5))

        ctk.CTkButton(act_row, text="Next Proxy", fg_color="#6e40c9", height=38, width=92, command=self._manual_next_proxy).pack(
            side="left", padx=(0, 5)
        )
        ctk.CTkButton(act_row, text="Export", fg_color=ORANGE, text_color="#0d1117", height=38, width=68, command=self._export_accounts).pack(
            side="left", padx=(0, 5)
        )
        ctk.CTkButton(act_row, text="Clear", fg_color=RED, height=38, width=60, command=self._clear_accounts).pack(side="left")

        # Status card
        stat_card = ctk.CTkFrame(self.main_frame, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER_COLOR)
        stat_card.pack(fill="x", padx=14, pady=6)

        self.lbl_stats = ctk.CTkLabel(
            stat_card,
            text="OK: 0 · Fail: 0 · Driftz",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#3fb950",
        )
        self.lbl_stats.pack(anchor="w", padx=12, pady=(10, 2))

        self.lbl_worker_status = ctk.CTkLabel(
            stat_card,
            text="Ready.",
            font=ctk.CTkFont(size=12),
            text_color=TEXT_MAIN,
            wraplength=480,
            justify="left",
        )
        self.lbl_worker_status.pack(anchor="w", padx=12, pady=2)

        self.lbl_proxy_status = ctk.CTkLabel(
            stat_card,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=TEXT_MUTED,
            wraplength=480,
            justify="left",
        )
        self.lbl_proxy_status.pack(anchor="w", padx=12, pady=(0, 10))

        # Accounts table card
        tbl_card = ctk.CTkFrame(self.main_frame, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER_COLOR)
        tbl_card.pack(fill="both", expand=True, padx=14, pady=(6, 12))

        tbl_hdr = ctk.CTkFrame(tbl_card, fg_color="transparent")
        tbl_hdr.pack(fill="x", padx=12, pady=(10, 4))
        ctk.CTkLabel(tbl_hdr, text="Created Accounts", font=ctk.CTkFont(size=13, weight="bold")).pack(side="left")
        self.lbl_page_info = ctk.CTkLabel(tbl_hdr, text="Page 1/1 · 0 accs", font=ctk.CTkFont(size=12), text_color=TEXT_MUTED)
        self.lbl_page_info.pack(side="right")

        self.txt_table = ctk.CTkTextbox(
            tbl_card,
            fg_color=BG_INPUT,
            text_color=TEXT_MAIN,
            font=ctk.CTkFont(family="Consolas", size=12),
            wrap="none",
        )
        self.txt_table.pack(fill="both", expand=True, padx=12, pady=4)
        self.txt_table.configure(state="disabled")

        pag_row = ctk.CTkFrame(tbl_card, fg_color="transparent")
        pag_row.pack(fill="x", padx=12, pady=(4, 10))
        ctk.CTkButton(pag_row, text="< Prev", width=90, fg_color=BLUE, command=self._prev_page).pack(side="left")
        self.lbl_page_num = ctk.CTkLabel(pag_row, text="1 / 1", font=ctk.CTkFont(size=12))
        self.lbl_page_num.pack(side="left", expand=True)
        ctk.CTkButton(pag_row, text="Next >", width=90, fg_color=BLUE, command=self._next_page).pack(side="right")

    # ------------------------------------------------------------------ #
    # Settings UI
    # ------------------------------------------------------------------ #
    def _build_settings_ui(self) -> None:
        top = ctk.CTkFrame(self.settings_frame, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(12, 8))
        ctk.CTkButton(top, text="< Back", width=96, fg_color="#30363d", command=self._show_main).pack(side="left")
        ctk.CTkLabel(top, text="Settings", font=ctk.CTkFont(size=18, weight="bold")).pack(side="left", padx=12)

        # API Mail card
        api_card = ctk.CTkFrame(self.settings_frame, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER_COLOR)
        api_card.pack(fill="x", padx=14, pady=6)
        ctk.CTkLabel(api_card, text="Mail API (vwh/temp-mail — api.driftz.net)", font=ctk.CTkFont(size=13, weight="bold"), text_color=TEXT_MUTED).pack(
            anchor="w", padx=12, pady=(10, 4)
        )

        self.ent_api_base = ctk.CTkEntry(api_card, placeholder_text="Base URL", fg_color=BG_INPUT, border_color=BORDER_COLOR)
        self.ent_api_base.insert(0, self.cfg.tempmail_base_url)
        self.ent_api_base.pack(fill="x", padx=12, pady=4)

        ctk.CTkLabel(api_card, text="API keys (optional — public/temp domains are keyless)", font=ctk.CTkFont(size=11), text_color=TEXT_MUTED).pack(
            anchor="w", padx=12, pady=(4, 2)
        )
        self.txt_api_keys = ctk.CTkTextbox(api_card, height=70, fg_color=BG_INPUT, border_width=1, border_color=BORDER_COLOR)
        self.txt_api_keys.insert("1.0", "\n".join(self.cfg.api_keys))
        self.txt_api_keys.pack(fill="x", padx=12, pady=(0, 10))

        # Domains card
        dom_card = ctk.CTkFrame(self.settings_frame, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER_COLOR)
        dom_card.pack(fill="x", padx=14, pady=6)
        dom_hdr = ctk.CTkFrame(dom_card, fg_color="transparent")
        dom_hdr.pack(fill="x", padx=12, pady=(10, 4))
        ctk.CTkLabel(dom_hdr, text="Mail Domains", font=ctk.CTkFont(size=13, weight="bold"), text_color=TEXT_MUTED).pack(side="left")
        ctk.CTkButton(dom_hdr, text="Fetch", width=84, fg_color=GREEN, command=self._fetch_domains).pack(side="right", padx=(4, 0))
        ctk.CTkButton(dom_hdr, text="Unban all", width=84, fg_color=RED, command=self._clear_banned_domains).pack(side="right")

        add_dom_row = ctk.CTkFrame(dom_card, fg_color="transparent")
        add_dom_row.pack(fill="x", padx=12, pady=4)
        self.ent_add_domain = ctk.CTkEntry(add_dom_row, placeholder_text="Add domain manually...", fg_color=BG_INPUT, border_color=BORDER_COLOR)
        self.ent_add_domain.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(add_dom_row, text="+", width=40, fg_color=GREEN, command=self._add_manual_domain).pack(side="left")

        self.dom_list_frame = ctk.CTkScrollableFrame(dom_card, height=130, fg_color=BG_INPUT)
        self.dom_list_frame.pack(fill="x", padx=12, pady=(4, 10))
        self._rebuild_domain_checkboxes()

        # Emulator (ADB) card
        emu_card = ctk.CTkFrame(self.settings_frame, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER_COLOR)
        emu_card.pack(fill="x", padx=14, pady=6)
        ctk.CTkLabel(emu_card, text="Emulator (ADB)", font=ctk.CTkFont(size=13, weight="bold"), text_color=TEXT_MUTED).pack(
            anchor="w", padx=12, pady=(10, 4)
        )

        self.ent_adb_path = ctk.CTkEntry(emu_card, placeholder_text="ADB path (e.g. adb)", fg_color=BG_INPUT, border_color=BORDER_COLOR)
        self.ent_adb_path.insert(0, self.cfg.adb_path)
        self.ent_adb_path.pack(fill="x", padx=12, pady=4)

        self.ent_garena_pkg = ctk.CTkEntry(emu_card, placeholder_text="Garena package (com.garena.gas)", fg_color=BG_INPUT, border_color=BORDER_COLOR)
        self.ent_garena_pkg.insert(0, self.cfg.garena_package)
        self.ent_garena_pkg.pack(fill="x", padx=12, pady=4)

        self.var_clear_app = ctk.BooleanVar(value=self.cfg.clear_app_data)
        ctk.CTkCheckBox(emu_card, text="Clear app data before each account", variable=self.var_clear_app).pack(
            anchor="w", padx=12, pady=(4, 10)
        )

        # Fake WebView card
        wv_card = ctk.CTkFrame(self.settings_frame, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER_COLOR)
        wv_card.pack(fill="x", padx=14, pady=6)
        ctk.CTkLabel(wv_card, text="Fake WebView", font=ctk.CTkFont(size=13, weight="bold"), text_color=TEXT_MUTED).pack(
            anchor="w", padx=12, pady=(10, 4)
        )

        self.var_fake_wv = ctk.BooleanVar(value=self.cfg.fake_webview)
        ctk.CTkCheckBox(wv_card, text="Enable fake WebView per account", variable=self.var_fake_wv).pack(anchor="w", padx=12, pady=4)

        self.opt_lang = ctk.CTkOptionMenu(
            wv_card,
            values=["Mix SEA", "vi-VN", "en-US", "th-TH", "id-ID"],
            fg_color=BG_INPUT,
        )
        self.opt_lang.set(self.cfg.language_mode)
        self.opt_lang.pack(fill="x", padx=12, pady=4)

        self.opt_tz = ctk.CTkOptionMenu(
            wv_card,
            values=["VN (Ho Chi Minh)", "TH (Bangkok)", "SG (Singapore)", "ID (Jakarta)"],
            fg_color=BG_INPUT,
        )
        self.opt_tz.set(self.cfg.timezone_id if self.cfg.timezone_id in ("VN (Ho Chi Minh)", "TH (Bangkok)", "SG (Singapore)", "ID (Jakarta)") else "VN (Ho Chi Minh)")
        self.opt_tz.pack(fill="x", padx=12, pady=4)

        self.var_rotate_profile = ctk.BooleanVar(value=self.cfg.rotate_profile_per_acc)
        ctk.CTkCheckBox(wv_card, text="Rotate device profile each account", variable=self.var_rotate_profile).pack(anchor="w", padx=12, pady=(4, 10))

        # Proxy card
        px_card = ctk.CTkFrame(self.settings_frame, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER_COLOR)
        px_card.pack(fill="x", padx=14, pady=6)
        ctk.CTkLabel(px_card, text="Proxy / IP (HTTP — host:port:user:pass)", font=ctk.CTkFont(size=13, weight="bold"), text_color=TEXT_MUTED).pack(
            anchor="w", padx=12, pady=(10, 4)
        )

        self.txt_proxies = ctk.CTkTextbox(px_card, height=130, fg_color=BG_INPUT, font=ctk.CTkFont(family="Consolas", size=12))
        self.txt_proxies.insert("1.0", self.cfg.proxies_raw)
        self.txt_proxies.pack(fill="x", padx=12, pady=4)

        px_btn_row = ctk.CTkFrame(px_card, fg_color="transparent")
        px_btn_row.pack(fill="x", padx=12, pady=(4, 10))
        ctk.CTkButton(px_btn_row, text="Check proxy", width=120, fg_color=BLUE, command=self._check_proxies).pack(side="left")
        self.lbl_proxy_check = ctk.CTkLabel(px_btn_row, text="Live: - · Die: -", text_color=TEXT_MUTED)
        self.lbl_proxy_check.pack(side="left", padx=12)

        ctk.CTkButton(self.settings_frame, text="Save Settings", height=40, fg_color=GREEN, command=self._save_settings).pack(
            fill="x", padx=14, pady=(8, 16)
        )

    # ------------------------------------------------------------------ #
    # Helpers & Actions
    # ------------------------------------------------------------------ #
    def _show_main(self) -> None:
        self.settings_frame.pack_forget()
        self.main_frame.pack(fill="both", expand=True)

    def _show_settings(self) -> None:
        self.main_frame.pack_forget()
        self.settings_frame.pack(fill="both", expand=True)

    def _txt_status_text(self) -> str:
        if self.cfg.use_txt_accounts and self.txt_queue:
            return f"TXT list: ON ({len(self.txt_queue)} users)"
        return "TXT list: OFF (random from prefix)"

    def _webview_btn_text(self) -> str:
        return "WebView" if self.cfg.show_webview else "Headless"

    def _refresh_header_summary(self) -> None:
        emu_n = len(self.emu_serials)
        px_n = self.proxy_mgr.count()
        dom_n = len(self.cfg.enabled_domains)
        self.lbl_subtitle.configure(
            text=f"{self.cfg.api_provider} · {emu_n} emu · {px_n} proxy · {self.cfg.threads} threads · {dom_n} domains"
        )
        preview = ", ".join(self.cfg.enabled_domains[:2])
        if len(self.cfg.enabled_domains) > 2:
            preview += ", ..."
        self.lbl_domain_summary.configure(text=f"{dom_n} domains ({preview})" if dom_n else "No domains selected")
        emu_list = ", ".join(self.emu_serials[:3]) if self.emu_serials else "None (start LDPlayer)"
        cur_px = self.proxy_mgr.current()
        px_text = cur_px.display if cur_px else "Direct"
        self.lbl_proxy_status.configure(
            text=f"Emu: {emu_list} · Proxy: {px_text}"
        )
        self.lbl_stats.configure(text=f"OK: {self.ok_count} · Fail: {self.fail_count} · {self.cfg.api_provider}")

    def _rebuild_domain_checkboxes(self) -> None:
        for w in self.dom_list_frame.winfo_children():
            w.destroy()
        self.domain_vars.clear()
        for dom in self.cfg.domains:
            var = ctk.BooleanVar(value=dom in self.cfg.enabled_domains)
            self.domain_vars[dom] = var
            ctk.CTkCheckBox(self.dom_list_frame, text=dom, variable=var).pack(anchor="w", padx=6, pady=2)

    def _add_manual_domain(self) -> None:
        dom = self.ent_add_domain.get().strip().lower()
        if not dom or "." not in dom:
            return
        if dom not in self.cfg.domains:
            self.cfg.domains.append(dom)
        if dom not in self.cfg.enabled_domains:
            self.cfg.enabled_domains.append(dom)
        self.ent_add_domain.delete(0, "end")
        self._rebuild_domain_checkboxes()

    def _clear_banned_domains(self) -> None:
        self.cfg.banned_domains.clear()
        messagebox.showinfo("Info", "Cleared banned domain list.")

    def _fetch_domains(self) -> None:
        self._sync_api_keys_from_ui()
        try:
            domains = self.mail_client.get_domains()
            for d in domains:
                if d not in self.cfg.domains:
                    self.cfg.domains.append(d)
                if d not in self.cfg.enabled_domains:
                    self.cfg.enabled_domains.append(d)
            self._rebuild_domain_checkboxes()
            messagebox.showinfo("Success", f"Fetched {len(domains)} domains from Driftz.")
        except TempMailError as exc:
            messagebox.showerror("API Error", str(exc))

    def _sync_api_keys_from_ui(self) -> None:
        self.cfg.tempmail_base_url = self.ent_api_base.get().strip() or self.cfg.tempmail_base_url
        keys = [k.strip() for k in self.txt_api_keys.get("1.0", "end").splitlines() if k.strip()]
        self.cfg.api_keys = keys
        self.mail_client = TempMailVIPClient(self.cfg.tempmail_base_url, keys)

    def _check_proxies(self) -> None:
        raw = self.txt_proxies.get("1.0", "end")
        entries = parse_proxies(raw)
        if not entries:
            self.lbl_proxy_check.configure(text="Live: 0 · Die: 0")
            return
        self.lbl_proxy_check.configure(text=f"Checking {len(entries)} proxies...")

        def _run() -> None:
            live, dead = check_proxies_batch(entries)
            self.after(0, lambda: self.lbl_proxy_check.configure(text=f"Live: {len(live)} · Die: {len(dead)}"))

        threading.Thread(target=_run, daemon=True).start()

    def _save_settings(self) -> None:
        self._sync_api_keys_from_ui()
        self.cfg.enabled_domains = [d for d, var in self.domain_vars.items() if var.get()]
        self.cfg.fake_webview = self.var_fake_wv.get()
        self.cfg.language_mode = self.opt_lang.get()
        self.cfg.timezone_id = self.opt_tz.get()
        self.cfg.rotate_profile_per_acc = self.var_rotate_profile.get()
        self.cfg.adb_path = self.ent_adb_path.get().strip() or "adb"
        self.cfg.garena_package = self.ent_garena_pkg.get().strip() or "com.garena.gas"
        self.cfg.clear_app_data = self.var_clear_app.get()
        self.emu_serials = list_adb_devices(self.cfg.adb_path)
        self.cfg.proxies_raw = self.txt_proxies.get("1.0", "end").strip()
        self.proxy_mgr.reload(self.cfg.proxies_raw)
        save_config(self.cfg)
        self._refresh_header_summary()
        self._show_main()

    def _import_txt(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("Text files", "*.txt")])
        if not path:
            return
        lines = [ln.strip() for ln in open(path, encoding="utf-8", errors="ignore") if ln.strip()]
        with self.txt_lock:
            self.txt_queue = lines
        self.cfg.txt_accounts = lines
        self.cfg.use_txt_accounts = bool(lines)
        save_config(self.cfg)
        self.lbl_txt_status.configure(text=self._txt_status_text())

    def _clear_txt(self) -> None:
        with self.txt_lock:
            self.txt_queue.clear()
        self.cfg.txt_accounts.clear()
        self.cfg.use_txt_accounts = False
        save_config(self.cfg)
        self.lbl_txt_status.configure(text=self._txt_status_text())

    def _scan_emulators(self) -> None:
        self.emu_serials = list_adb_devices(self.cfg.adb_path)
        self._refresh_header_summary()
        if self.emu_serials:
            self.lbl_worker_status.configure(text=f"Found {len(self.emu_serials)} emulator(s): {', '.join(self.emu_serials)}")
        else:
            self.lbl_worker_status.configure(text="No ADB emulators detected. Start LDPlayer and enable ADB.")

    def _manual_next_proxy(self) -> None:
        nxt = self.proxy_mgr.next_proxy()
        for w in self.workers:
            w.set_proxy(nxt)
        self._refresh_header_summary()
        if nxt:
            self.lbl_worker_status.configure(text=f"Switched proxy -> {nxt.display}")

    def _export_accounts(self) -> None:
        if not self.accounts:
            messagebox.showinfo("Export", "No accounts to export.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text files", "*.txt")])
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            for acc in self.accounts:
                f.write(f"{acc['user']}|{acc['pass']}|{acc['mail']}\n")
        messagebox.showinfo("Export", f"Exported {len(self.accounts)} accounts.")

    def _clear_accounts(self) -> None:
        if not self.accounts:
            return
        if messagebox.askyesno("Confirm", "Clear all created accounts?"):
            self.accounts.clear()
            save_accounts(self.accounts)
            self.ok_count = 0
            self.current_page = 1
            self._refresh_header_summary()
            self._refresh_table()

    def _toggle_run(self) -> None:
        if self.is_running:
            self.stop_event.set()
            self.is_running = False
            self.btn_start.configure(text="Start", fg_color=GREEN)
            self.lbl_worker_status.configure(text="Stopping...")
            return

        self.cfg.prefix = self.ent_prefix.get().strip() or "user"
        self.cfg.password_prefix = self.ent_pass.get().strip() or "APQT"
        try:
            self.cfg.threads = max(1, min(10, int(self.ent_threads.get().strip() or "1")))
        except ValueError:
            self.cfg.threads = 1
        save_config(self.cfg)
        self._refresh_header_summary()

        self.emu_serials = list_adb_devices(self.cfg.adb_path)
        if not self.emu_serials:
            messagebox.showwarning("No Emulator", "No ADB emulator found. Start LDPlayer and click Scan Emu.")
            return

        self.stop_event.clear()
        self.is_running = True
        self.btn_start.configure(text="Stop", fg_color=RED)
        self.workers.clear()

        count = min(self.cfg.threads, len(self.emu_serials))
        for idx in range(count):
            w = RegWorker(
                worker_id=idx + 1,
                serial=self.emu_serials[idx],
                cfg=self.cfg,
                proxy_mgr=self.proxy_mgr,
                mail_client=self.mail_client,
                stop_event=self.stop_event,
                txt_queue=self.txt_queue,
                txt_lock=self.txt_lock,
                on_status=lambda wid, msg, px: self.after(0, self._on_worker_status, wid, msg, px),
                on_success=lambda res: self.after(0, self._on_worker_success, res),
                on_fail=lambda msg: self.after(0, self._on_worker_fail, msg),
            )
            self.workers.append(w)
            w.start()

    def _on_worker_status(self, wid: int, msg: str, serial_str: Optional[str]) -> None:
        self.lbl_worker_status.configure(text=f"E{wid} ({serial_str or 'emu'}): {msg}")

    def _on_worker_success(self, res: AccountResult) -> None:
        self.accounts.append({"user": res.username, "pass": res.password, "mail": res.email})
        save_accounts(self.accounts)
        self.ok_count += 1
        total_pages = max(1, (len(self.accounts) + PAGE_SIZE - 1) // PAGE_SIZE)
        self.current_page = total_pages
        self._refresh_header_summary()
        self._refresh_table()

    def _on_worker_fail(self, msg: str) -> None:
        self.fail_count += 1
        self.lbl_worker_status.configure(text=msg)
        self._refresh_header_summary()

    def _refresh_table(self) -> None:
        total = len(self.accounts)
        total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        self.current_page = max(1, min(self.current_page, total_pages))

        start = (self.current_page - 1) * PAGE_SIZE
        end = start + PAGE_SIZE
        page_items = self.accounts[start:end]

        lines = [f"{'#':<5} {'USER':<15} {'PASS':<16} {'MAIL'}", "-" * 64]
        for idx, acc in enumerate(page_items, start=start + 1):
            lines.append(f"{idx:<5} {acc['user']:<15} {acc['pass']:<16} {acc['mail']}")

        self.txt_table.configure(state="normal")
        self.txt_table.delete("1.0", "end")
        self.txt_table.insert("1.0", "\n".join(lines))
        self.txt_table.configure(state="disabled")

        self.lbl_page_info.configure(text=f"Page {self.current_page}/{total_pages} · {total} accs ({PAGE_SIZE}/page)")
        self.lbl_page_num.configure(text=f"{self.current_page} / {total_pages}")

    def _prev_page(self) -> None:
        if self.current_page > 1:
            self.current_page -= 1
            self._refresh_table()

    def _next_page(self) -> None:
        total_pages = max(1, (len(self.accounts) + PAGE_SIZE - 1) // PAGE_SIZE)
        if self.current_page < total_pages:
            self.current_page += 1
            self._refresh_table()
