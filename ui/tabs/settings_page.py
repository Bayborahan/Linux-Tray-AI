import os
import subprocess
import sys
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QScrollArea, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QGroupBox, QCheckBox, QComboBox, QLineEdit,
    QProgressBar, QFrame, QMessageBox
)
from core.version import APP_VERSION, GITHUB_RELEASES_URL
from core.app_updater import AppUpdateChecker, AppUpdateInstaller
from core.engine_updater import EngineVersionChecker, EngineUpdateWorker, get_clean_host_env
from ui.icons import set_btn_icon, svg_label


class SettingsPageMixin:
    def init_settings_page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        l = QVBoxLayout(page)
        l.setSpacing(12)

        top_row = QHBoxLayout()
        self.lbl_settings_header = QLabel()
        self.lbl_settings_header.setStyleSheet("font-size: 16px; color: #bb9af7;")
        self.btn_back_main = QPushButton()
        set_btn_icon(self.btn_back_main, "back", "#7aa2f7", 15)
        self.btn_back_main.clicked.connect(lambda: self.view_stack.setCurrentIndex(0))
        top_row.addWidget(self.lbl_settings_header)
        top_row.addStretch()
        top_row.addWidget(self.btn_back_main)
        l.addLayout(top_row)

        # Uygulama Güncelleme Kartı (GitHub Releases — Bayborahan/Linux-Tray-AI)
        grp_app_upd = QGroupBox(f"Uygulama Güncellemesi (Linux Tray AI v{APP_VERSION} — GitHub Releases)")
        v_au = QVBoxLayout(grp_app_upd)
        v_au.setSpacing(8)

        self.chk_auto_check_app_upd = QCheckBox("Başlangıçta yeni Linux Tray AI sürümünü GitHub üzerinden denetle")
        self.chk_auto_check_app_upd.setChecked(bool(self.cfg.get("auto_check_app_update", True)))
        self.chk_auto_check_app_upd.toggled.connect(self.save_auto_app_update_pref)
        v_au.addWidget(self.chk_auto_check_app_upd)

        h_au_btns = QHBoxLayout()
        h_au_btns.setSpacing(6)
        self.lbl_app_upd_status = QLabel(f"Mevcut Sürüm: <b>v{APP_VERSION}</b> — Yeni sürüm kontrol edilmedi.")
        self.lbl_app_upd_status.setWordWrap(True)
        self.lbl_app_upd_status.setStyleSheet("color: #7dcfff; font-size: 11px;")
        h_au_btns.addWidget(self.lbl_app_upd_status, 1)

        self.btn_check_app_upd = QPushButton("Sürümü Denetle")
        set_btn_icon(self.btn_check_app_upd, "refresh", "#7dcfff", 14)
        self.btn_check_app_upd.clicked.connect(lambda: self.check_app_update(silent=False))
        h_au_btns.addWidget(self.btn_check_app_upd)

        self.btn_install_app_upd = QPushButton("Şimdi Güncelle")
        set_btn_icon(self.btn_install_app_upd, "download", "#15161e", 14)
        self.btn_install_app_upd.setStyleSheet("background: #9ece6a; color: #15161e; font-weight: bold; padding: 5px 12px;")
        self.btn_install_app_upd.clicked.connect(self.prompt_and_install_app_update)
        self.btn_install_app_upd.hide()
        h_au_btns.addWidget(self.btn_install_app_upd)

        self.btn_open_releases = QPushButton("GitHub Releases")
        set_btn_icon(self.btn_open_releases, "globe", "#bb9af7", 14)
        self.btn_open_releases.setToolTip(GITHUB_RELEASES_URL)
        self.btn_open_releases.clicked.connect(self.open_github_releases_page)
        h_au_btns.addWidget(self.btn_open_releases)
        v_au.addLayout(h_au_btns)

        self.prog_app_upd = QProgressBar()
        self.prog_app_upd.setRange(0, 100)
        self.prog_app_upd.setValue(0)
        self.prog_app_upd.setFixedHeight(14)
        self.prog_app_upd.hide()
        v_au.addWidget(self.prog_app_upd)

        self._latest_app_update_info = None
        l.addWidget(grp_app_upd)

        grp_runtime = QGroupBox("Runtime & Engines (llama.cpp Motor Yönetimi ve Güncelleme)")
        v_rt = QVBoxLayout(grp_runtime)
        v_rt.setSpacing(8)

        self.chk_auto_update_eng = QCheckBox("Auto-update Runtime Engines (Başlangıçta güncellemeleri denetle)")
        self.chk_auto_update_eng.setChecked(self.cfg.get("auto_update_engine", True))
        self.chk_auto_update_eng.toggled.connect(self.save_auto_update_pref)
        v_rt.addWidget(self.chk_auto_update_eng)

        h_rt_top = QHBoxLayout()
        self.cb_update_channel = QComboBox()
        self.cb_update_channel.addItem("Hazır Paket İndir (GitHub Release — Önerilen)", "download")
        self.cb_update_channel.addItem("Kaynak Koddan Derle (Native Build)", "build")
        h_rt_top.addWidget(self.cb_update_channel, 1)

        self.btn_check_eng_updates = QPushButton("Güncellemeleri Denetle")
        set_btn_icon(self.btn_check_eng_updates, "refresh", "#7dcfff", 14)
        self.btn_check_eng_updates.setFixedWidth(185)
        self.btn_check_eng_updates.clicked.connect(self.check_engine_updates)
        h_rt_top.addWidget(self.btn_check_eng_updates)
        v_rt.addLayout(h_rt_top)

        self.rt_cards_layout = QVBoxLayout()
        v_rt.addLayout(self.rt_cards_layout)

        self.lbl_eng_update_status = QLabel("Motor sürüm bilgisi için 'Check for updates' butonuna tıklayın.")
        self.lbl_eng_update_status.setStyleSheet("color: #7dcfff; font-size: 11px;")
        v_rt.addWidget(self.lbl_eng_update_status)

        self.prog_eng_update = QProgressBar()
        self.prog_eng_update.setRange(0, 100)
        self.prog_eng_update.setValue(0)
        self.prog_eng_update.setFixedHeight(14)
        self.prog_eng_update.hide()
        v_rt.addWidget(self.prog_eng_update)

        l.addWidget(grp_runtime)

        self.grp_set_lang = QGroupBox()
        v_lang = QVBoxLayout(self.grp_set_lang)
        h_lang = QHBoxLayout()
        self.lbl_ui_lang = QLabel()
        self.cb_lang = QComboBox()
        self.cb_lang.addItem("Sistem Dili / Auto", "auto")
        self.cb_lang.addItem("Türkçe (TR)", "tr")
        self.cb_lang.addItem("English (EN)", "en")
        saved_l = self.cfg.get("language", "auto")
        idx = self.cb_lang.findData(saved_l)
        if idx >= 0:
            self.cb_lang.setCurrentIndex(idx)
        self.cb_lang.currentIndexChanged.connect(self.on_language_combo_changed)
        h_lang.addWidget(self.lbl_ui_lang)
        h_lang.addWidget(self.cb_lang, 1)
        v_lang.addLayout(h_lang)
        l.addWidget(self.grp_set_lang)

        self.grp_set_sys = QGroupBox()
        v_sys = QVBoxLayout(self.grp_set_sys)
        v_sys.setSpacing(8)
        self.chk_autostart = QCheckBox()
        autostart_file = os.path.expanduser("~/.config/autostart/linux-tray-ai.desktop")
        legacy_autostart = os.path.expanduser("~/.config/autostart/tray-ai.desktop")
        self.chk_autostart.setChecked(os.path.exists(autostart_file) or os.path.exists(legacy_autostart))
        self.chk_autostart.toggled.connect(self.toggle_autostart)
        v_sys.addWidget(self.chk_autostart)

        # Otomatik Boşta Kalma (Idle Auto-Unload) ayarı
        h_idle = QHBoxLayout()
        h_idle.setSpacing(6)
        h_idle.addWidget(svg_label("clock", "#73daca", 14))
        lbl_idle = QLabel("<b>Boşta Kalınca VRAM Boşalt:</b>")
        lbl_idle.setStyleSheet("color: #c0caf5; font-size: 12px;")
        self.cb_idle_unload = QComboBox()
        self.cb_idle_unload.addItem("Kapalı (Manuel)", 0)
        self.cb_idle_unload.addItem("5 Dakika", 5)
        self.cb_idle_unload.addItem("10 Dakika", 10)
        self.cb_idle_unload.addItem("15 Dakika (Önerilen)", 15)
        self.cb_idle_unload.addItem("30 Dakika", 30)
        self.cb_idle_unload.addItem("60 Dakika", 60)
        saved_idle = int(self.cfg.get("idle_unload_minutes", 0))
        idle_idx = self.cb_idle_unload.findData(saved_idle)
        if idle_idx >= 0:
            self.cb_idle_unload.setCurrentIndex(idle_idx)
        self.cb_idle_unload.currentIndexChanged.connect(self.save_idle_unload_pref)
        self.cb_idle_unload.setToolTip(
            "Model belirtilen süre boyunca hiç istek almazsa VRAM otomatik boşaltılır.\n"
            "Yeni istek geldiğinde API Gateway modeli otomatik olarak tekrar yükler."
        )
        h_idle.addWidget(lbl_idle)
        h_idle.addWidget(self.cb_idle_unload, 1)
        v_sys.addLayout(h_idle)

        # Global Hotkey & Hızlı Metin Asistanı
        h_hk = QHBoxLayout()
        h_hk.setSpacing(6)
        self.chk_global_hotkey = QCheckBox("Hızlı Metin Asistanı Global Kısayolu (Ctrl+Alt+A — X11)")
        self.chk_global_hotkey.setChecked(bool(self.cfg.get("global_hotkey_enabled", True)))
        self.chk_global_hotkey.toggled.connect(self.toggle_global_hotkey)
        h_hk.addWidget(self.chk_global_hotkey, 1)

        btn_test_qa = QPushButton("Şimdi Aç")
        set_btn_icon(btn_test_qa, "sparkles", "#bb9af7", 13)
        btn_test_qa.clicked.connect(lambda: self.open_quick_assist() if hasattr(self, "open_quick_assist") else None)
        h_hk.addWidget(btn_test_qa)

        btn_copy_hk_cmd = QPushButton("Kısayol Komutunu Kopyala")
        set_btn_icon(btn_copy_hk_cmd, "keyboard", "#7dcfff", 13)
        btn_copy_hk_cmd.setToolTip("Wayland veya masaüstü kısayol yöneticisi için CLI komutunu kopyalar")
        btn_copy_hk_cmd.clicked.connect(self.copy_quick_assist_shortcut_cmd)
        h_hk.addWidget(btn_copy_hk_cmd)
        v_sys.addLayout(h_hk)

        self.btn_install_desktop = QPushButton()
        set_btn_icon(self.btn_install_desktop, "monitor", "#7aa2f7", 15)
        self.btn_install_desktop.clicked.connect(self.register_desktop_icon)
        v_sys.addWidget(self.btn_install_desktop)
        l.addWidget(self.grp_set_sys)

        self.grp_set_hf = QGroupBox()
        v_hf = QVBoxLayout(self.grp_set_hf)
        self.lbl_hf_token = QLabel()
        self.input_hf_token = QLineEdit()
        self.input_hf_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.input_hf_token.setPlaceholderText("hf_...")
        self.input_hf_token.setText(self.cfg.get("hf_token", ""))
        self.input_hf_token.textChanged.connect(self.save_hf_token)
        v_hf.addWidget(self.lbl_hf_token)
        v_hf.addWidget(self.input_hf_token)
        l.addWidget(self.grp_set_hf)

        l.addStretch()
        scroll.setWidget(page)
        self.view_stack.addWidget(scroll)

        self.populate_runtime_cards({
            "local_main": "Kontrol ediliyor...",
            "latest_tag": "...",
            "assets": {},
            "has_vulkan": True,
            "has_rocm": os.path.exists("/opt/rocm"),
            "has_cuda": False
        })
        if self.cfg.get("auto_update_engine", True):
            QTimer.singleShot(1200, self.check_engine_updates)
        if self.cfg.get("auto_check_app_update", True):
            QTimer.singleShot(2600, lambda: self.check_app_update(silent=True))
        self._heal_autostart_if_needed()

    def save_auto_app_update_pref(self, checked):
        self.cfg["auto_check_app_update"] = bool(checked)
        self.save_app_config()

    def open_github_releases_page(self):
        url = (self._latest_app_update_info or {}).get("html_url") or GITHUB_RELEASES_URL
        try:
            subprocess.Popen(["xdg-open", url], env=get_clean_host_env())
        except Exception:
            pass

    def check_app_update(self, silent=False):
        if getattr(self, "_app_upd_checker", None) and self._app_upd_checker.isRunning():
            return
        self._app_upd_silent = bool(silent)
        self.btn_check_app_upd.setEnabled(False)
        if not silent:
            self.lbl_app_upd_status.setText("GitHub üzerinden yeni Linux Tray AI sürümü denetleniyor...")
        self._app_upd_checker = AppUpdateChecker(APP_VERSION)
        self._app_upd_checker.update_checked.connect(self._on_app_update_checked)
        self._app_upd_checker.error_occurred.connect(self._on_app_update_check_error)
        self._app_upd_checker.start()

    def _on_app_update_check_error(self, err):
        self.btn_check_app_upd.setEnabled(True)
        if not getattr(self, "_app_upd_silent", False):
            self.lbl_app_upd_status.setText(f"Hata: {err}")

    def _on_app_update_checked(self, info):
        self.btn_check_app_upd.setEnabled(True)
        self._latest_app_update_info = info
        cur_v = info.get("current_version", APP_VERSION)
        lat_tag = info.get("latest_tag", f"v{cur_v}")
        has_upd = bool(info.get("has_update"))
        asset = info.get("asset") or {}
        pub_date = info.get("published_at", "")
        date_str = f" ({pub_date})" if pub_date else ""

        if has_upd:
            size_str = f" — {asset['name']} ({asset['size_mb']} MB)" if asset.get("name") else ""
            self.lbl_app_upd_status.setText(
                f"<span style='color:#9ece6a;'><b>Yeni sürüm mevcut: {lat_tag}</b></span>{date_str} "
                f"(Mevcut: v{cur_v}){size_str}"
            )
            self.btn_install_app_upd.setText(f"{lat_tag} Güncelle")
            self.btn_install_app_upd.show()

            skipped = self.cfg.get("skipped_app_version", "")
            if not getattr(self, "_app_upd_silent", False) or skipped != lat_tag:
                if hasattr(self, "show_app_update_banner"):
                    self.show_app_update_banner(info)
                if getattr(self, "_app_upd_silent", False) and hasattr(self, "notify_desktop"):
                    self.notify_desktop(
                        "Linux Tray AI — Yeni Sürüm Mevcut",
                        f"{lat_tag} yayınlandı (Mevcut: v{cur_v}). Ayarlar veya üst çubuktan güncelleyebilirsiniz.",
                        "info",
                    )
        else:
            self.lbl_app_upd_status.setText(
                f"Uygulama güncel: <b>v{cur_v}</b> (GitHub son sürüm: {lat_tag}{date_str})"
            )
            self.btn_install_app_upd.hide()
            if hasattr(self, "hide_app_update_banner"):
                self.hide_app_update_banner()

    def skip_current_app_update(self):
        info = self._latest_app_update_info or {}
        if info.get("latest_tag"):
            self.cfg["skipped_app_version"] = info["latest_tag"]
            self.save_app_config()
        if hasattr(self, "hide_app_update_banner"):
            self.hide_app_update_banner()

    def prompt_and_install_app_update(self):
        info = self._latest_app_update_info
        if not info or not info.get("has_update"):
            return
        if getattr(self, "_app_upd_installer", None) and self._app_upd_installer.isRunning():
            return

        lat_tag = info.get("latest_tag", "")
        notes = (info.get("release_notes") or "Sürüm notu belirtilmemiş.").strip()
        if len(notes) > 700:
            notes = notes[:700] + "\n..."
        asset = info.get("asset") or {}
        pkg_fmt = info.get("pkg_format", "deb")

        if not asset.get("url"):
            ans = QMessageBox.question(
                self,
                f"Linux Tray AI {lat_tag}",
                f"Yeni sürüm ({lat_tag}) yayınlandı ancak sisteminiz ({pkg_fmt}) için otomatik paket bulunamadı.\n\n"
                f"Sürüm Notları:\n{notes}\n\nGitHub Releases sayfasını tarayıcıda açmak ister misiniz?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans == QMessageBox.StandardButton.Yes:
                self.open_github_releases_page()
            return

        ans = QMessageBox.question(
            self,
            f"Linux Tray AI {lat_tag} Güncellemesi",
            f"<b>Yeni Sürüm:</b> {lat_tag} (Mevcut: v{APP_VERSION})<br>"
            f"<b>Paket:</b> {asset['name']} ({asset.get('size_mb', 0)} MB)<br><br>"
            f"<b>Sürüm Notları:</b><br><pre style='white-space:pre-wrap;'>{notes}</pre><br>"
            f"İndirilip sistem paket yöneticisi (Polkit) ile kurulsun mu?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        self.view_stack.setCurrentIndex(1)
        self.btn_install_app_upd.setEnabled(False)
        self.btn_check_app_upd.setEnabled(False)
        self.prog_app_upd.setValue(3)
        self.prog_app_upd.show()

        self._app_upd_installer = AppUpdateInstaller(asset["url"], asset["name"], pkg_fmt)
        self._app_upd_installer.progress_msg.connect(self._on_app_upd_progress)
        self._app_upd_installer.finished_ok.connect(self._on_app_upd_finished)
        self._app_upd_installer.error_occurred.connect(self._on_app_upd_error)
        self._app_upd_installer.start()

    def _on_app_upd_progress(self, pct, msg):
        self.prog_app_upd.setValue(pct)
        self.lbl_app_upd_status.setText(msg)

    def _on_app_upd_finished(self, asset_name):
        self.btn_install_app_upd.setEnabled(True)
        self.btn_check_app_upd.setEnabled(True)
        self.prog_app_upd.setValue(100)
        self.lbl_app_upd_status.setText(f"<span style='color:#9ece6a;'><b>{asset_name} başarıyla kuruldu!</b></span>")
        if hasattr(self, "hide_app_update_banner"):
            self.hide_app_update_banner()
        ans = QMessageBox.question(
            self,
            "Linux Tray AI — Güncelleme Tamamlandı",
            "Yeni sürüm başarıyla kuruldu! Değişikliklerin geçerli olması için Linux Tray AI şimdi yeniden başlatılsın mı?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes and self.runner_ref and hasattr(self.runner_ref, "restart_application"):
            self.runner_ref.restart_application()

    def _on_app_upd_error(self, err):
        self.btn_install_app_upd.setEnabled(True)
        self.btn_check_app_upd.setEnabled(True)
        self.prog_app_upd.hide()
        self.lbl_app_upd_status.setText(f"<span style='color:#f7768e;'>Güncelleme Hatası: {err.splitlines()[0]}</span>")
        QMessageBox.warning(self, "Linux Tray AI — Uygulama Güncelleme Hatası", err)

    def save_auto_update_pref(self, checked):
        self.cfg["auto_update_engine"] = checked
        self.save_app_config()

    def save_idle_unload_pref(self):
        mins = int(self.cb_idle_unload.currentData() or 0)
        self.cfg["idle_unload_minutes"] = mins
        self.save_app_config()
        if hasattr(self, "touch_model_activity"):
            self.touch_model_activity()

    def toggle_global_hotkey(self, enabled):
        self.cfg["global_hotkey_enabled"] = bool(enabled)
        self.save_app_config()
        if self.runner_ref and hasattr(self.runner_ref, "apply_global_hotkey_setting"):
            self.runner_ref.apply_global_hotkey_setting(bool(enabled))

    def copy_quick_assist_shortcut_cmd(self):
        from PyQt6.QtWidgets import QApplication
        cmd = f"{self._get_launch_exec()} --quick-assist"
        QApplication.clipboard().setText(cmd)
        QMessageBox.information(
            self,
            "Linux Tray AI — Kısayol Komutu Kopyalandı",
            f"Masaüstü klavye kısayol ayarlarınıza şu komutu ekleyebilirsiniz:\n\n{cmd}"
        )

    def check_engine_updates(self):
        self.lbl_eng_update_status.setText("GitHub üzerinden en güncel llama.cpp sürümleri sorgulanıyor...")
        self.btn_check_eng_updates.setEnabled(False)
        self.eng_checker = EngineVersionChecker(self.user_engines_dir)
        self.eng_checker.version_info_ready.connect(self.on_engine_versions_ready)
        self.eng_checker.error_occurred.connect(lambda e: (self.lbl_eng_update_status.setText(f"Hata: {e}"), self.btn_check_eng_updates.setEnabled(True)))
        self.eng_checker.start()

    def on_engine_versions_ready(self, info):
        self.btn_check_eng_updates.setEnabled(True)
        self.latest_engine_info = info
        self.lbl_eng_update_status.setText(
            f"Son Resmi Sürüm: {info['latest_tag']} ({info['published_at']})  |  Yerel Motor: {info['local_main']}"
        )
        self.populate_runtime_cards(info)

    def populate_runtime_cards(self, info):
        while self.rt_cards_layout.count():
            child = self.rt_cards_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        engines_meta = [
            {
                "key": "vulkan",
                "title": "Vulkan llama.cpp (Linux)",
                "desc": "Vulkan accelerated llama.cpp engine (AMD / Intel / NVIDIA GPU & iGPU)",
                "local_ver": info.get("local_main", ""),
                "compat": info.get("has_vulkan", True)
            },
            {
                "key": "cpu",
                "title": "CPU llama.cpp (Linux)",
                "desc": "CPU-only llama.cpp engine (AVX2 / AVX-512)",
                "local_ver": info.get("local_main", ""),
                "compat": True
            },
            {
                "key": "rocm",
                "title": "ROCm llama.cpp (Linux)",
                "desc": "AMD ROCm / HIP accelerated llama.cpp engine",
                "local_ver": info.get("local_main", ""),
                "compat": info.get("has_rocm", False)
            },
            {
                "key": "cuda",
                "title": "CUDA llama.cpp (Linux)",
                "desc": "NVIDIA CUDA accelerated llama.cpp engine",
                "local_ver": info.get("local_main", ""),
                "compat": info.get("has_cuda", False)
            }
        ]

        latest_tag = info.get("latest_tag", "Latest")
        assets = info.get("assets", {})

        for em in engines_meta:
            card = QFrame()
            card.setStyleSheet("background: #1f2335; border: 1px solid #292e42; border-radius: 6px; padding: 6px;")
            h = QHBoxLayout(card)
            h.setContentsMargins(8, 6, 8, 6)

            v_text = QVBoxLayout()
            ver_badge = f"<span style='background:#292e42; color:#7dcfff; padding:2px 6px; border-radius:4px; font-size:11px;'>{em['local_ver']} → {latest_tag}</span>"
            lbl_t = QLabel(f"<b>{em['title']}</b><br>{ver_badge}")
            lbl_t.setWordWrap(True)
            lbl_d = QLabel(f"<span style='color:#a9b1d6; font-size:11px;'>{em['desc']}</span>")
            lbl_d.setWordWrap(True)
            v_text.addWidget(lbl_t)
            v_text.addWidget(lbl_d)
            h.addLayout(v_text, 1)

            if em["compat"]:
                lbl_c = QLabel("<span style='color:#9ece6a; font-size:11px; font-weight:bold;'>Compatible</span>")
            else:
                lbl_c = QLabel("<span style='color:#f7768e; font-size:11px; font-weight:bold;'>Non Compatible</span>")
            h.addWidget(lbl_c)

            asset_info = assets.get(em["key"], {})
            size_str = f" ({asset_info['size_mb']} MB)" if asset_info and "size_mb" in asset_info else ""
            btn_upd = QPushButton(f"Update{size_str}")
            set_btn_icon(btn_upd, "download", "#c0caf5", 13)
            btn_upd.setFixedHeight(28)
            btn_upd.setStyleSheet("background: #3b4261; color: #c0caf5; font-weight: bold; padding: 4px 10px;")
            url = asset_info.get("url", "") if asset_info else ""
            btn_upd.clicked.connect(lambda _, k=em["key"], u=url: self.start_engine_update(k, u))
            h.addWidget(btn_upd)

            self.rt_cards_layout.addWidget(card)

    def start_engine_update(self, target_key, asset_url):
        if getattr(self, "eng_updater", None) and self.eng_updater.isRunning():
            return
        if self.server_mgr.is_running():
            self.unload_current_model()

        mode = self.cb_update_channel.currentData()
        self.btn_check_eng_updates.setEnabled(False)
        self.prog_eng_update.show()
        self.prog_eng_update.setValue(5)
        self.lbl_eng_update_status.setText(f"{target_key.upper()} motoru güncelleniyor...")

        self.eng_updater = EngineUpdateWorker(
            engines_dir=self.user_engines_dir,
            target_type=target_key,
            mode=mode,
            asset_url=asset_url,
        )
        self.eng_updater.progress_msg.connect(self.on_eng_update_progress)
        self.eng_updater.finished_ok.connect(self.on_eng_update_finished)
        self.eng_updater.error_occurred.connect(self.on_eng_update_error)
        self.eng_updater.start()

    def on_eng_update_progress(self, pct, msg):
        self.prog_eng_update.setValue(pct)
        self.lbl_eng_update_status.setText(msg)

    def on_eng_update_finished(self, target_key):
        self.btn_check_eng_updates.setEnabled(True)
        self.prog_eng_update.setValue(100)
        self.lbl_eng_update_status.setText(f"✓ {target_key.upper()} motoru en son sürüme güncellendi!")
        self.check_engine_updates()

    def on_eng_update_error(self, err):
        self.btn_check_eng_updates.setEnabled(True)
        self.prog_eng_update.hide()
        self.lbl_eng_update_status.setText(f"× Güncelleme Hatası: {err.splitlines()[0]}")
        QMessageBox.warning(self, "Linux Tray AI — Motor Güncelleme Hatası", err)

    def _get_launch_exec(self):
        if getattr(sys, "frozen", False):
            if os.path.exists("/usr/bin/linux-tray-ai"):
                return "/usr/bin/linux-tray-ai"
            return os.path.abspath(sys.executable)
        return os.path.join(self.base_dir, "run.sh")

    def _get_desktop_icon_value(self):
        if getattr(sys, "frozen", False) and os.path.exists("/usr/share/icons/hicolor/scalable/apps/linux-tray-ai.svg"):
            return "linux-tray-ai"
        return self.icon_path

    def _format_desktop_exec(self, exec_path: str) -> str:
        return f'"{exec_path}"' if " " in exec_path else exec_path

    def _heal_autostart_if_needed(self):
        """Migrates legacy tray-ai.desktop and updates stale Exec= paths in ~/.config/autostart/linux-tray-ai.desktop."""
        autostart_dir = os.path.expanduser("~/.config/autostart")
        autostart_file = os.path.join(autostart_dir, "linux-tray-ai.desktop")
        legacy_file = os.path.join(autostart_dir, "tray-ai.desktop")
        if os.path.isfile(legacy_file) and not os.path.isfile(autostart_file):
            self.toggle_autostart(True)
            return
        if not os.path.isfile(autostart_file):
            return
        try:
            with open(autostart_file, "r", encoding="utf-8", errors="ignore") as f:
                raw = f.read()
            expected_exec = f"Exec={self._format_desktop_exec(self._get_launch_exec())}"
            if expected_exec not in raw or "X-GNOME-Autostart-Delay=" not in raw:
                self.toggle_autostart(True)
        except Exception:
            pass

    def toggle_autostart(self, enabled):
        autostart_dir = os.path.expanduser("~/.config/autostart")
        autostart_file = os.path.join(autostart_dir, "linux-tray-ai.desktop")
        legacy_file = os.path.join(autostart_dir, "tray-ai.desktop")
        if os.path.exists(legacy_file):
            try:
                os.remove(legacy_file)
            except Exception:
                pass
        if enabled:
            os.makedirs(autostart_dir, exist_ok=True)
            exec_path = self._get_launch_exec()
            work_dir = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else self.base_dir
            content = (
                "[Desktop Entry]\n"
                "Version=1.0\n"
                "Type=Application\n"
                "Name=Linux Tray AI\n"
                "Comment=Local GGUF LLM Server in System Tray\n"
                f"Exec={self._format_desktop_exec(exec_path)}\n"
                f"Path={work_dir}\n"
                f"Icon={self._get_desktop_icon_value()}\n"
                "Terminal=false\n"
                "Hidden=false\n"
                "NoDisplay=false\n"
                "StartupWMClass=linux-tray-ai\n"
                "X-GNOME-Autostart-enabled=true\n"
                "X-GNOME-Autostart-Delay=4\n"
                "X-MATE-Autostart-Delay=4\n"
                "X-KDE-autostart-after=panel\n"
            )
            with open(autostart_file, "w", encoding="utf-8") as f:
                f.write(content)
            try:
                os.chmod(autostart_file, 0o755)
            except Exception:
                pass
        else:
            if os.path.exists(autostart_file):
                os.remove(autostart_file)

    def register_desktop_icon(self):
        apps_dir = os.path.expanduser("~/.local/share/applications")
        os.makedirs(apps_dir, exist_ok=True)
        desk_file = os.path.join(apps_dir, "linux-tray-ai.desktop")
        legacy_file = os.path.join(apps_dir, "tray-ai.desktop")
        if os.path.exists(legacy_file):
            try:
                os.remove(legacy_file)
            except Exception:
                pass
        exec_path = self._get_launch_exec()
        work_dir = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else self.base_dir
        content = (
            "[Desktop Entry]\n"
            "Version=1.0\n"
            "Type=Application\n"
            "Name=Linux Tray AI\n"
            "GenericName=Local GGUF LLM Server\n"
            "Comment=Local GGUF LLM Server & Assistant in System Tray\n"
            f"Exec={self._format_desktop_exec(exec_path)}\n"
            f"Path={work_dir}\n"
            f"Icon={self._get_desktop_icon_value()}\n"
            "Terminal=false\n"
            "Categories=Utility;\n"
            "Keywords=AI;LLM;GGUF;Ollama;Tray;Chat;Whisper;\n"
            "StartupWMClass=linux-tray-ai\n"
        )
        with open(desk_file, "w", encoding="utf-8") as f:
            f.write(content)
        os.chmod(desk_file, 0o755)
        QMessageBox.information(self, "Linux Tray AI", "Linux Tray AI SVG simgesi uygulama menüsüne başarıyla kaydedildi!")

    def save_hf_token(self, text):
        self.cfg["hf_token"] = text.strip()
        self.save_app_config()
