import sys
import os
import json
import time
import shlex
import shutil
import psutil
import subprocess

if getattr(sys, "frozen", False):
    BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    if not os.path.exists(os.path.join(BASE_DIR, "lang")):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        if os.path.exists(os.path.join(exe_dir, "lang")):
            BASE_DIR = exe_dir
        elif os.path.exists(os.path.join(exe_dir, "_internal", "lang")):
            BASE_DIR = os.path.join(exe_dir, "_internal")
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QSystemTrayIcon, QMenu, QTabWidget,
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QProgressBar, QMessageBox, QFrame, QInputDialog, QLineEdit,
    QStackedWidget
)
from PyQt6.QtCore import Qt, QTimer, QLocale
from PyQt6.QtGui import QIcon, QAction, QColor, QPixmap, QCursor, QGuiApplication, QPainter, QBrush
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

from core.cache_manager import CacheManager
from core.gguf_parser import is_secondary_gguf_shard, strip_shard_suffix, parse_gguf_shard_info
from core.server_manager import ServerManager, TelemetryPoller
from core.hardware import read_gpu_vram_used_gb
from core.api_gateway import APIGatewayServer
from ui.styles import DARK_STYLE
from ui.icons import svg_icon, set_btn_icon, tray_ghost_penguin_icon, load_svg_pixmap, svg_label
from ui.chat_dialog import ChatTesterDialog
from ui.voice_dialog import VoiceAssistantDialog
from ui.quick_assist_dialog import QuickAssistDialog
from core.hotkey_listener import X11GlobalHotkeyListener
from core.engine_updater import get_clean_host_env
from ui.tabs import (
    ModelsTabMixin, ConfigTabMixin, HardwareTabMixin,
    ServerTabMixin, HFTabMixin, DownloadsTabMixin, SettingsPageMixin
)

USER_ENGINES_DIR = os.path.expanduser("~/.local/share/tray-ai/engines")
os.makedirs(USER_ENGINES_DIR, exist_ok=True)

for sdir in (
    os.path.join(BASE_DIR, "engines"),
    "/opt/linux-tray-ai/_internal/engines",
    "/opt/linux-tray-ai/engines",
    "/opt/tray-ai/_internal/engines",
    "/opt/tray-ai/engines"
):
    if os.path.isdir(sdir):
        seeded_any = False
        for ef in ("llama-server", "whisper-cli"):
            src = os.path.join(sdir, ef)
            dst = os.path.join(USER_ENGINES_DIR, ef)
            if os.path.exists(src) and not os.path.exists(dst):
                try:
                    shutil.copy2(src, dst)
                    os.chmod(dst, 0o755)
                    seeded_any = True
                except Exception:
                    pass
        if seeded_any:
            for fname in os.listdir(sdir):
                if ".so" in fname:
                    src_so = os.path.join(sdir, fname)
                    dst_so = os.path.join(USER_ENGINES_DIR, fname)
                    if not os.path.lexists(dst_so):
                        try:
                            if os.path.islink(src_so):
                                os.symlink(os.readlink(src_so), dst_so)
                            else:
                                shutil.copy2(src_so, dst_so)
                        except Exception:
                            pass

CONFIG_DIR = os.path.expanduser("~/.config/tray-ai")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
ICON_PATH = os.path.join(BASE_DIR, "assets", "linux-tray-ai.svg")
LANG_DIR = os.path.join(BASE_DIR, "lang")
SINGLE_INSTANCE_KEY = "linux-tray-ai-single-instance"

tray_ref = None


def load_lang_dict(lang_code):
    fpath = os.path.join(LANG_DIR, f"{lang_code}.json")
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    fallback_path = os.path.join(LANG_DIR, "en.json")
    if os.path.exists(fallback_path):
        try:
            with open(fallback_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def save_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def get_tray_icon(state="ready"):
    return tray_ghost_penguin_icon(state)


class TrayAIApp(
    QMainWindow,
    ModelsTabMixin,
    ConfigTabMixin,
    HardwareTabMixin,
    ServerTabMixin,
    HFTabMixin,
    DownloadsTabMixin,
    SettingsPageMixin
):
    def __init__(self, runner_ref):
        super().__init__()
        self.runner_ref = runner_ref
        self.base_dir = BASE_DIR
        self.user_engines_dir = USER_ENGINES_DIR
        self.icon_path = ICON_PATH

        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("Linux Tray AI")
        self.resize(780, 880)
        self.setStyleSheet(DARK_STYLE)
        if os.path.exists(ICON_PATH):
            self.setWindowIcon(QIcon(ICON_PATH))

        self._drag_pos = None
        self._chat_dialog = None
        self._voice_dialog = None
        self._quick_assist_dialog = None
        self.last_model_activity_ts = time.time()
        self.last_loaded_model_path = None
        self._is_generating_now = False
        self.cfg = load_json(CONFIG_FILE, {
            "last_folder": "",
            "enabled_gpus": {},
            "port": 8080,
            "lan_enabled": True,
            "language": "auto",
            "hf_token": "",
            "per_model_cfg": {}
        })

        self.current_lang = self._resolve_language(self.cfg.get("language", "auto"))
        self.cache_mgr = CacheManager()
        self.server_mgr = ServerManager(engines_dir=USER_ENGINES_DIR)

        self.server_service_enabled = True
        self.loaded_models = {}
        self.selected_model_path = None
        self.selected_draft_path = None
        self.active_model_info = None
        self.loaded_model_info = None
        self.running_model_name = None
        self.running_model_path = None
        self._locked_running_model = None
        self._is_model_loading = False
        self.gpu_toggles = {}
        self.remote_tool_active = False
        self.active_downloads = {}

        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        self.main_layout = QVBoxLayout(main_widget)
        self.main_layout.setContentsMargins(10, 10, 10, 10)
        self.main_layout.setSpacing(6)

        self._init_top_bar()

        self.view_stack = QStackedWidget()
        self.main_layout.addWidget(self.view_stack, 1)

        self.tabs = QTabWidget()
        self.view_stack.addWidget(self.tabs)

        self.init_tab_models()
        self.init_tab_config()
        self.init_tab_hardware()
        self.init_tab_server()
        self.init_tab_hf()
        self.init_tab_downloads()
        self.init_settings_page()

        self._init_bottom_dock()

        self.res_timer = QTimer(self)
        self.res_timer.timeout.connect(self._on_periodic_monitor_tick)
        self.res_timer.start(2000)

        self.load_tracker_timer = QTimer(self)
        self.load_tracker_timer.timeout.connect(self._track_model_loading_progress)

        user_port = int(self.cfg.get("port", 8080))
        self.upstream_port = user_port + 1

        self.poller = TelemetryPoller(port=self.upstream_port)
        self.poller.health_ready.connect(self.on_health_confirmed_ready)
        self.poller.loading_tick.connect(self.on_health_loading_tick)
        self.poller.telemetry_update.connect(self.on_live_telemetry)
        self.poller.start()

        self.api_gateway = None
        self._start_api_gateway(user_port, "0.0.0.0" if self.chk_lan.isChecked() else "127.0.0.1")

        self.apply_language()

        last_dir = self.cfg.get("last_folder", "")
        if last_dir and os.path.isdir(last_dir):
            self.lbl_folder.setText(f".../{os.path.basename(last_dir)}")
            self.load_from_sqlite_instant(last_dir)

        QTimer.singleShot(600, lambda: self.fetch_hf_models(mode="trending"))

    def _init_top_bar(self):
        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)
        self.lbl_app_logo = QLabel()
        self.lbl_app_logo.setFixedSize(26, 26)
        self.lbl_app_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if os.path.exists(ICON_PATH):
            self.lbl_app_logo.setPixmap(load_svg_pixmap(ICON_PATH, 26))
        self.lbl_title = QLabel()
        self.lbl_title.setStyleSheet("font-size: 15px; color: #7aa2f7;")
        self.status_lbl = QLabel()
        self.status_lbl.setStyleSheet("color: #7dcfff; font-weight: bold;")

        btn_frameless_style = """
            QPushButton {
                background: transparent;
                border: none;
                border-radius: 6px;
                padding: 4px;
            }
            QPushButton:hover {
                background: rgba(122, 162, 247, 0.16);
            }
        """
        btn_close_frameless_style = """
            QPushButton {
                background: transparent;
                border: none;
                border-radius: 6px;
                padding: 4px;
            }
            QPushButton:hover {
                background: rgba(247, 118, 142, 0.18);
            }
        """

        self.btn_chat_tester = QPushButton()
        self.btn_chat_tester.setFixedSize(30, 30)
        self.btn_chat_tester.setCursor(Qt.CursorShape.PointingHandCursor)
        set_btn_icon(self.btn_chat_tester, "chat", "#7dcfff", 16)
        self.btn_chat_tester.setStyleSheet(btn_frameless_style)
        self.btn_chat_tester.setToolTip("Model Test Sohbeti (Mini Playground)")
        self.btn_chat_tester.clicked.connect(self.open_chat_tester)

        self.btn_quick_assist = QPushButton()
        self.btn_quick_assist.setFixedSize(30, 30)
        self.btn_quick_assist.setCursor(Qt.CursorShape.PointingHandCursor)
        set_btn_icon(self.btn_quick_assist, "sparkles", "#e0af68", 16)
        self.btn_quick_assist.setStyleSheet(btn_frameless_style)
        self.btn_quick_assist.setToolTip("Hızlı Metin Asistanı — Seçili Metni Özetle/Çevir (Ctrl+Alt+A)")
        self.btn_quick_assist.clicked.connect(self.open_quick_assist)

        self.btn_voice_assistant = QPushButton()
        self.btn_voice_assistant.setFixedSize(30, 30)
        self.btn_voice_assistant.setCursor(Qt.CursorShape.PointingHandCursor)
        set_btn_icon(self.btn_voice_assistant, "mic", "#bb9af7", 16)
        self.btn_voice_assistant.setStyleSheet(btn_frameless_style)
        self.btn_voice_assistant.setToolTip("Sesli Asistan (Whisper Bas-Konuş + Piper TTS)")
        self.btn_voice_assistant.clicked.connect(self.open_voice_assistant)

        self.btn_settings = QPushButton()
        self.btn_settings.setFixedSize(30, 30)
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        set_btn_icon(self.btn_settings, "settings", "#a9b1d6", 16)
        self.btn_settings.setStyleSheet(btn_frameless_style)
        self.btn_settings.setToolTip("Uygulama Ayarları / Application Settings")
        self.btn_settings.clicked.connect(self.toggle_settings_view)

        btn_close = QPushButton()
        btn_close.setFixedSize(30, 30)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        set_btn_icon(btn_close, "close", "#f7768e", 16)
        btn_close.setStyleSheet(btn_close_frameless_style)
        btn_close.setToolTip("Pencereyi Gizle")
        btn_close.clicked.connect(self.hide)

        top_bar.addWidget(self.lbl_app_logo)
        top_bar.addWidget(self.lbl_title)
        top_bar.addStretch()
        top_bar.addWidget(self.status_lbl)
        top_bar.addWidget(self.btn_chat_tester)
        top_bar.addWidget(self.btn_quick_assist)
        top_bar.addWidget(self.btn_voice_assistant)
        top_bar.addWidget(self.btn_settings)
        top_bar.addWidget(btn_close)
        self.main_layout.addLayout(top_bar)

        # Yeni uygulama sürümü bildirim şeridi (varsayılan gizli)
        self.app_update_banner = QFrame()
        self.app_update_banner.setObjectName("appUpdateBanner")
        self.app_update_banner.setStyleSheet("""
            QFrame#appUpdateBanner {
                background: #1a2b25;
                border: 1px solid #2e6b53;
                border-left: 3px solid #9ece6a;
                border-radius: 7px;
            }
        """)
        h_upd = QHBoxLayout(self.app_update_banner)
        h_upd.setContentsMargins(10, 5, 8, 5)
        h_upd.setSpacing(8)
        h_upd.addWidget(svg_label("sparkles", "#9ece6a", 14))
        self.lbl_app_upd_banner = QLabel()
        self.lbl_app_upd_banner.setStyleSheet("color: #c0caf5; font-size: 12px; background: transparent; border: none;")
        h_upd.addWidget(self.lbl_app_upd_banner, 1)

        btn_banner_upd = QPushButton("Güncelle")
        set_btn_icon(btn_banner_upd, "download", "#15161e", 13)
        btn_banner_upd.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_banner_upd.setStyleSheet("background: #9ece6a; color: #15161e; font-weight: bold; font-size: 11px; padding: 3px 10px; border-radius: 5px;")
        btn_banner_upd.clicked.connect(lambda: self.prompt_and_install_app_update())
        h_upd.addWidget(btn_banner_upd)

        btn_banner_skip = QPushButton()
        set_btn_icon(btn_banner_skip, "close", "#9aa5ce", 12)
        btn_banner_skip.setFixedSize(22, 22)
        btn_banner_skip.setToolTip("Bu sürüm bildirimini kapat")
        btn_banner_skip.setStyleSheet("background: transparent; border: none;")
        btn_banner_skip.clicked.connect(lambda: self.skip_current_app_update())
        h_upd.addWidget(btn_banner_skip)

        self.app_update_banner.hide()
        self.main_layout.addWidget(self.app_update_banner)

    def show_app_update_banner(self, info):
        lat_tag = info.get("latest_tag", "")
        cur_v = info.get("current_version", "")
        self.lbl_app_upd_banner.setText(
            f"<b>Yeni Linux Tray AI sürümü hazır: {lat_tag}</b> <span style='color:#9aa5ce;'>(Mevcut: v{cur_v})</span>"
        )
        self.app_update_banner.show()

    def hide_app_update_banner(self):
        if hasattr(self, "app_update_banner"):
            self.app_update_banner.hide()

    def _init_bottom_dock(self):
        bottom_dock = QFrame()
        bottom_dock.setStyleSheet("""
            QFrame#bottomDock {
                background: #16161e;
                border: 1px solid #292e42;
                border-top: 2px solid #3b4261;
                border-radius: 10px;
                padding: 6px;
            }
        """)
        bottom_dock.setObjectName("bottomDock")
        v_dock = QVBoxLayout(bottom_dock)
        v_dock.setContentsMargins(10, 8, 10, 8)
        v_dock.setSpacing(6)

        h_hud_top = QHBoxLayout()
        self.lbl_tel_phase = QLabel()
        self.lbl_tel_phase.setStyleSheet("color: #a9b1d6; font-size: 12px; font-weight: 500;")

        self.lbl_tel_speed = QLabel(self.t("speed_prefix").format(val="0.0"))
        self.lbl_tel_speed.setStyleSheet("""
            background: #1f2335;
            color: #73daca;
            font-weight: bold;
            font-size: 11px;
            padding: 3px 8px;
            border-radius: 5px;
            border: 1px solid #3b4261;
        """)

        self.btn_abort_gen = QPushButton()
        set_btn_icon(self.btn_abort_gen, "stop-circle", "#f7768e", 14)
        self.btn_abort_gen.setFixedHeight(26)
        self.btn_abort_gen.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_abort_gen.setToolTip("Mevcut üretimi yarıda kes")
        self.btn_abort_gen.setStyleSheet("""
            QPushButton {
                background: #24283b;
                border: 1px solid #414868;
                color: #f7768e;
                font-size: 11px;
                border-radius: 5px;
                padding: 2px 8px;
            }
            QPushButton:hover {
                background: #f7768e;
                color: #15161e;
            }
        """)
        self.btn_abort_gen.clicked.connect(self.abort_current_generation)

        h_hud_top.addWidget(self.lbl_tel_phase, 1)
        h_hud_top.addWidget(self.lbl_tel_speed)
        h_hud_top.addWidget(self.btn_abort_gen)
        v_dock.addLayout(h_hud_top)

        h_counters = QHBoxLayout()
        h_counters.setSpacing(6)
        counter_style = """
            QLabel {
                background: #1a1e2d;
                border: 1px solid #292e42;
                border-radius: 5px;
                padding: 3px 6px;
                font-size: 11px;
            }
        """

        self.lbl_prompt_read = QLabel("Prompt: %0")
        self.lbl_prompt_read.setStyleSheet(counter_style + "QLabel { color: #7dcfff; font-weight: bold; }")

        self.lbl_token_counter = QLabel("Token: 0")
        self.lbl_token_counter.setStyleSheet(counter_style + "QLabel { color: #bb9af7; font-weight: bold; }")

        self.lbl_ctx_usage = QLabel("Ctx: 0 / 0")
        self.lbl_ctx_usage.setStyleSheet(counter_style + "QLabel { color: #e0af68; }")

        h_counters.addWidget(self.lbl_prompt_read, 1)
        h_counters.addWidget(self.lbl_token_counter, 1)
        h_counters.addWidget(self.lbl_ctx_usage, 1)
        v_dock.addLayout(h_counters)

        self.bar_prompt_activity = QProgressBar()
        self.bar_prompt_activity.setRange(0, 100)
        self.bar_prompt_activity.setValue(0)
        self.bar_prompt_activity.setFixedHeight(4)
        self.bar_prompt_activity.setTextVisible(False)
        self.bar_prompt_activity.setStyleSheet("""
            QProgressBar { background: #1f2335; border: none; border-radius: 2px; }
            QProgressBar::chunk { background: #bb9af7; border-radius: 2px; }
        """)
        v_dock.addWidget(self.bar_prompt_activity)

        h_load_info = QHBoxLayout()
        self.lbl_load_stage = QLabel()
        self.lbl_load_stage.setStyleSheet("font-size: 11px; color: #7aa2f7;")
        h_load_info.addWidget(self.lbl_load_stage)
        v_dock.addLayout(h_load_info)

        self.load_progress_bar = QProgressBar()
        self.load_progress_bar.setRange(0, 100)
        self.load_progress_bar.setValue(0)
        self.load_progress_bar.setFixedHeight(5)
        self.load_progress_bar.setTextVisible(False)
        self.load_progress_bar.setStyleSheet("""
            QProgressBar { background: #1f2335; border: none; border-radius: 2px; }
            QProgressBar::chunk { background: #9ece6a; border-radius: 2px; }
        """)
        v_dock.addWidget(self.load_progress_bar)

        h_actions = QHBoxLayout()
        h_actions.setSpacing(8)

        self.btn_load_model = QPushButton()
        self.btn_load_model.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_load_model.setFixedHeight(36)
        self.btn_load_model.clicked.connect(self.on_load_unload_clicked)

        self.btn_drop_cache = QPushButton()
        set_btn_icon(self.btn_drop_cache, "eraser", "#7aa2f7", 15)
        self.btn_drop_cache.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_drop_cache.setFixedHeight(36)
        self.btn_drop_cache.setStyleSheet("""
            QPushButton {
                background: #1f2335;
                border: 1px solid #3b4261;
                color: #7aa2f7;
                font-size: 11px;
                font-weight: 500;
                border-radius: 6px;
                padding: 4px 10px;
            }
            QPushButton:hover {
                background: #24283b;
                border-color: #7aa2f7;
                color: #7dcfff;
            }
        """)
        self.btn_drop_cache.clicked.connect(self.flush_system_ram_cache)

        h_actions.addWidget(self.btn_load_model, 3)
        h_actions.addWidget(self.btn_drop_cache, 2)
        v_dock.addLayout(h_actions)

        self.main_layout.addWidget(bottom_dock)

    # ============================================================
    # YARDIMCI & SİSTEM METOTLARI
    # ============================================================
    def save_app_config(self):
        save_json(CONFIG_FILE, self.cfg)

    def set_tray_state(self, state):
        tray = getattr(self.runner_ref, "tray", None) if self.runner_ref else tray_ref
        if tray:
            tray.setIcon(get_tray_icon(state))

    def touch_model_activity(self):
        self.last_model_activity_ts = time.time()

    def _on_periodic_monitor_tick(self):
        self.update_resource_monitor()
        self._check_idle_auto_unload()

    def _check_idle_auto_unload(self):
        idle_mins = int(self.cfg.get("idle_unload_minutes", 0) or 0)
        if idle_mins <= 0:
            return
        if not self.server_mgr.is_running() or self._is_model_loading or self._is_generating_now:
            return
        idle_secs = time.time() - getattr(self, "last_model_activity_ts", time.time())
        if idle_secs >= idle_mins * 60:
            m_name = self._get_running_model_name()
            self.txt_logs.appendPlainText(
                f"[Linux Tray AI] {m_name} {idle_mins} dakikadır boşta olduğu için VRAM otomatik boşaltıldı."
            )
            self.unload_current_model()
            self.notify_desktop(
                "Linux Tray AI — VRAM Boşaltıldı",
                f"{m_name} {idle_mins} dk boşta kaldığı için otomatik boşaltıldı. Yeni istek gelince tekrar yüklenecektir.",
                "info",
            )

    def _start_api_gateway(self, user_port, host):
        self.api_gateway = APIGatewayServer(
            host=host,
            port=user_port,
            upstream_port=self.upstream_port,
            get_all_models_func=self.get_gateway_models_list,
            get_active_model_id_func=self.get_current_active_model_id
        )
        self.api_gateway.log_signal.connect(lambda msg: self.txt_logs.appendPlainText(f"[Gateway] {msg}"))
        self.api_gateway.sig_switch_model.connect(self.on_gateway_request_switch_model)
        self.api_gateway.sig_activity.connect(self.touch_model_activity)
        self.api_gateway.start()

    def restart_api_gateway(self):
        user_port = self.spin_port.value()
        host = "0.0.0.0" if self.chk_lan.isChecked() else "127.0.0.1"
        self.upstream_port = user_port + 1

        if self.api_gateway:
            if self.api_gateway.port == user_port and self.api_gateway.host == host and self.api_gateway.isRunning():
                return
            self.api_gateway.stop()
            self.api_gateway.wait(2000)

        self._start_api_gateway(user_port, host)
        if self.server_mgr.is_running() and self.running_model_path:
            self.txt_logs.appendPlainText(f"[Gateway] Port/Ağ ayarı güncellendi ({host}:{user_port}). Aktif model yeni dahili porta ({self.upstream_port}) taşınıyor...")
            self.selected_model_path = self.running_model_path
            self.load_selected_model()

    def _resolve_language(self, lang_setting):
        if lang_setting in ("tr", "en"):
            return lang_setting
        sys_loc = QLocale.system().name().lower()
        return "tr" if sys_loc.startswith("tr") else "en"

    def t(self, key, default=None):
        if not hasattr(self, "_lang_cache") or self._cached_lang != self.current_lang:
            self._lang_cache = load_lang_dict(self.current_lang)
            self._cached_lang = self.current_lang
        val = self._lang_cache.get(key)
        if val is None:
            return default if default is not None else key
        return val

    def set_status_badge(self, state, text=None):
        styles = {
            "waiting": "background: rgba(122, 162, 247, 0.12); color: #7aa2f7; border: 1px solid rgba(122, 162, 247, 0.4);",
            "loading": "background: rgba(224, 175, 104, 0.12); color: #e0af68; border: 1px solid rgba(224, 175, 104, 0.4);",
            "ready": "background: rgba(158, 206, 106, 0.14); color: #9ece6a; border: 1px solid rgba(158, 206, 106, 0.45);",
            "stopped": "background: rgba(247, 118, 142, 0.12); color: #f7768e; border: 1px solid rgba(247, 118, 142, 0.4);",
            "unloaded": "background: rgba(125, 207, 255, 0.12); color: #7dcfff; border: 1px solid rgba(125, 207, 255, 0.4);",
            "error": "background: rgba(247, 118, 142, 0.20); color: #f7768e; border: 1px solid #f7768e;"
        }
        st = styles.get(state, styles["waiting"])
        self.status_lbl.setStyleSheet(f"border-radius: 13px; padding: 4px 12px; font-weight: bold; font-size: 11px; {st}")
        if text:
            self.status_lbl.setText(text)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 45:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def notify_desktop(self, title, message, icon_type="info"):
        tray = getattr(self.runner_ref, "tray", None) if hasattr(self, "runner_ref") else None
        if not tray:
            return
        icon_map = {
            "info": QSystemTrayIcon.MessageIcon.Information,
            "warning": QSystemTrayIcon.MessageIcon.Warning,
            "error": QSystemTrayIcon.MessageIcon.Critical
        }
        tray.showMessage(title, message, icon_map.get(icon_type, QSystemTrayIcon.MessageIcon.Information), 4000)

    def get_active_sampler_params(self):
        return {
            "temperature": round(self.spin_temp.value(), 2),
            "top_p": round(self.spin_topp.value(), 2),
            "top_k": self.spin_topk.value(),
            "min_p": round(self.spin_minp.value(), 2),
            "repeat_penalty": round(self.spin_rep_pen.value(), 2),
            "presence_penalty": round(self.spin_pres_pen.value(), 2),
            "frequency_penalty": round(self.spin_freq_pen.value(), 2),
        }

    def open_chat_tester(self):
        target_port = getattr(self, "upstream_port", self.spin_port.value() + 1)
        if self._chat_dialog is None:
            self._chat_dialog = ChatTesterDialog(
                None,
                target_port,
                self.get_current_active_model_id,
                sampler_func=self.get_active_sampler_params
            )
            if os.path.exists(ICON_PATH):
                self._chat_dialog.setWindowIcon(QIcon(ICON_PATH))
        else:
            self._chat_dialog.refresh_port(target_port)
            self._chat_dialog.update_model_header()
        self._chat_dialog.show()
        self._chat_dialog.raise_()
        self._chat_dialog.activateWindow()

    def open_voice_assistant(self):
        user_port = self.spin_port.value()
        if self._voice_dialog is None:
            self._voice_dialog = VoiceAssistantDialog(None, USER_ENGINES_DIR, user_port)
            if os.path.exists(ICON_PATH):
                self._voice_dialog.setWindowIcon(QIcon(ICON_PATH))
        else:
            self._voice_dialog.refresh_port(user_port)
        self._voice_dialog.show()
        self._voice_dialog.raise_()
        self._voice_dialog.activateWindow()

    def open_quick_assist(self):
        user_port = self.spin_port.value()
        if self._quick_assist_dialog is None:
            self._quick_assist_dialog = QuickAssistDialog(None, user_port, self.get_current_active_model_id)
            if os.path.exists(ICON_PATH):
                self._quick_assist_dialog.setWindowIcon(QIcon(ICON_PATH))
        else:
            self._quick_assist_dialog.refresh_port(user_port)
        self._quick_assist_dialog.open_near_cursor()

    def toggle_settings_view(self):
        self.view_stack.setCurrentIndex(1 if self.view_stack.currentIndex() == 0 else 0)

    def on_language_combo_changed(self):
        lang_code = self.cb_lang.currentData()
        self.cfg["language"] = lang_code
        self.save_app_config()
        self.current_lang = self._resolve_language(lang_code)
        if hasattr(self, "_cached_lang"):
            self._cached_lang = None
        self.apply_language()
        if hasattr(self, "refresh_model_list_view"):
            self.refresh_model_list_view()

    def flush_system_ram_cache(self):
        if self.server_mgr.is_running():
            QMessageBox.warning(self, "Linux Tray AI", "Model şu anda bellekte aktif! Lütfen önce modeli boşaltın.")
            return

        mem_before = round(psutil.virtual_memory().used / (1024**3), 2)
        pwd, ok = QInputDialog.getText(
            self,
            self.t("pwd_title"),
            self.t("pwd_prompt"),
            QLineEdit.EchoMode.Password
        )
        if not ok or not pwd:
            return

        try:
            proc = subprocess.run(
                ["sudo", "-S", "-k", "sh", "-c", "sync && echo 3 > /proc/sys/vm/drop_caches"],
                input=pwd + "\n",
                text=True,
                capture_output=True,
                timeout=15
            )
            if proc.returncode == 0:
                time.sleep(0.3)
                mem_after = round(psutil.virtual_memory().used / (1024**3), 2)
                diff = round(max(0.0, mem_before - mem_after), 2)
                self.update_resource_monitor()
                QMessageBox.information(
                    self,
                    self.t("ram_freed_title"),
                    self.t("ram_freed_msg").format(before=mem_before, after=mem_after, diff=diff)
                )
            else:
                err_detail = (proc.stderr or "").strip()
                QMessageBox.warning(self, self.t("pwd_title"), f"{self.t('ram_err_msg')}\n\n{err_detail}")
        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))

    def abort_current_generation(self):
        if self._chat_dialog and self._chat_dialog.is_generating:
            self._chat_dialog.abort_generation()

        if not self.server_mgr.is_running():
            return

        cancelled = self.server_mgr.cancel_active_slots(self.upstream_port)
        if cancelled:
            self.txt_logs.appendPlainText("[Linux Tray AI] Aktif üretim slotu modeli yeniden başlatmadan durduruldu.")
            self.lbl_tel_phase.setText(self.t("tel_waiting"))
            self.set_tray_state("active")
        else:
            self.txt_logs.appendPlainText("[Linux Tray AI] Üretim iptal sinyali gönderildi (aktif slot boş veya istemci bağlantıyı kesti).")

    # ============================================================
    # DİL GÜNCELLEME
    # ============================================================
    def apply_language(self):
        self.lbl_title.setText(f"<b>Linux Tray AI</b> <span style='font-size:11px; color:#565f89;'>{self.t('drag_hint')}</span>")
        if not self.server_mgr.is_running():
            self.set_status_badge("waiting" if self.server_service_enabled else "stopped", self.t("srv_wait_model") if self.server_service_enabled else self.t("srv_stopped"))
            self.lbl_load_stage.setText(self.t("lbl_no_model"))

        self._refresh_model_action_ui()
        self.btn_drop_cache.setText(self.t("btn_drop_cache"))
        self.btn_abort_gen.setText(self.t("btn_abort"))

        self.tabs.setTabText(0, self.t("tab_models"))
        self.tabs.setTabText(1, self.t("tab_config"))
        self.tabs.setTabText(2, self.t("tab_hw"))
        self.tabs.setTabText(3, self.t("tab_server"))
        self.tabs.setTabText(4, self.t("tab_hf"))
        self.tabs.setTabText(5, self.t("tab_dl"))

        if hasattr(self, "btn_open_folder"):
            self.btn_open_folder.setText(self.t("btn_show_folder"))
        if hasattr(self, "input_model_search"):
            self.input_model_search.setPlaceholderText(self.t("search_model_placeholder"))
        if hasattr(self, "btn_inspect_meta"):
            self.btn_inspect_meta.setText(self.t("btn_inspect"))
        if hasattr(self, "btn_autotune"):
            self.btn_autotune.setText(self.t("btn_autotune"))
        if hasattr(self, "btn_reset_meta"):
            self.btn_reset_meta.setText(self.t("btn_reset_meta"))
        if hasattr(self, "btn_check_eng_updates"):
            self.btn_check_eng_updates.setText(self.t("btn_check_eng_updates"))
        if hasattr(self, "chk_auto_update_eng"):
            self.chk_auto_update_eng.setText(self.t("chk_auto_update_eng"))

        if hasattr(self, "cb_model_filter"):
            cur_f = self.cb_model_filter.currentIndex()
            self.cb_model_filter.blockSignals(True)
            self.cb_model_filter.clear()
            self.cb_model_filter.addItems([
                self.t("filter_all"), self.t("filter_mtp"), self.t("filter_yarn"),
                self.t("filter_thinking"), self.t("filter_tools"), self.t("filter_moe"),
                self.t("filter_vision"), self.t("filter_fav", "Favoriler")
            ])
            self.cb_model_filter.setCurrentIndex(cur_f if cur_f >= 0 else 0)
            self.cb_model_filter.blockSignals(False)

        if hasattr(self, "cb_model_sort"):
            cur_s = self.cb_model_sort.currentIndex()
            self.cb_model_sort.blockSignals(True)
            self.cb_model_sort.clear()
            self.cb_model_sort.addItems([
                self.t("sort_name"), self.t("sort_size_asc"),
                self.t("sort_size_desc"), self.t("sort_ctx")
            ])
            self.cb_model_sort.setCurrentIndex(cur_s if cur_s >= 0 else 0)
            self.cb_model_sort.blockSignals(False)

        self.btn_select_dir.setText(self.t("btn_pick_dir"))
        self.btn_rescan.setText(self.t("btn_rescan"))
        if not self.cfg.get("last_folder"):
            self.lbl_folder.setText(self.t("lbl_no_folder"))

        if not self.active_model_info:
            self.lbl_model_meta_summary.setText(self.t("lbl_no_meta"))
        self.grp_ctx.setTitle(self.t("grp_ctx"))
        self.lbl_ctx_title.setText(self.t("lbl_ctx"))
        self.lbl_ngl_title.setText(self.t("lbl_ngl"))
        self.grp_kv.setTitle(self.t("grp_kv"))
        self.chk_offload_kv.setText(self.t("chk_kv_gpu"))
        self.chk_mmap.setText(self.t("chk_mmap"))
        self.chk_mlock.setText(self.t("chk_mlock"))
        self.chk_prompt_cache.setText(self.t("chk_prompt_cache", "Prompt Caching (Anlık Kodlama / Snapshot)"))
        self.grp_batch.setTitle(self.t("grp_batch"))
        self.lbl_parallel.setText(self.t("lbl_parallel"))
        self.grp_spec.setTitle(self.t("grp_spec"))
        self.lbl_effort.setText(self.t("lbl_effort"))
        self.lbl_custom_budget.setText(self.t("lbl_custom_budget"))

        if self.active_model_info and self.active_model_info.get("has_mtp"):
            mtp_l = max(1, int(self.active_model_info.get("mtp_layers", 1)))
            reason = self.active_model_info.get("extra_meta", {}).get("mtp_reason", "Algılandı")
            self.chk_mtp.setText(self.t("chk_mtp_supported").format(layers=mtp_l, reason=reason))
        else:
            self.chk_mtp.setText(self.t("chk_mtp_none"))

        self.chk_enable_draft.setText(self.t("chk_draft"))
        self.btn_draft_pick.setText(self.t("btn_pick_draft"))
        self.grp_samp.setTitle(self.t("grp_samp"))
        self.lbl_temp_title.setText(self.t("lbl_temp"))
        self.lbl_seed_title.setText(self.t("lbl_seed"))

        self.lbl_hw_cpu_ok.setText(self.t("hw_cpu_ok"))
        self.lbl_hw_ram.setText(f"{self.t('hw_sys_ram')} {self.hw_info['ram_gb']} GB")
        self.lbl_hw_vram.setText(f"{self.t('hw_tot_vram')} {self.hw_info['total_vram_gb']} GB")
        self.grp_gpus.setTitle(f"{self.t('hw_gpus')} ({len(self.hw_info['gpus'])})")
        self.lbl_hw_split.setText(self.t("hw_split"))
        self.grp_mon.setTitle(self.t("hw_mon"))

        self.grp_srv_mgmt.setTitle(self.t("srv_mgmt"))
        self.lbl_srv_state.setText(self.t("srv_state_on") if self.server_service_enabled else self.t("srv_state_off"))
        self.btn_srv_toggle.setText(self.t("btn_srv_stop") if self.server_service_enabled else self.t("btn_srv_start"))
        self.grp_srv_net.setTitle(self.t("srv_net_grp"))
        self.lbl_port_title.setText(self.t("lbl_port"))
        self.btn_copy_url.setText(self.t("btn_copy_api"))
        self.chk_lan.setText(self.t("chk_lan"))
        self.chk_cors.setText(self.t("chk_cors"))
        self.chk_tools.setText(self.t("chk_tools"))
        self.grp_srv_logs.setTitle(self.t("srv_logs"))
        self.update_endpoint_display()

        self.input_hf.setPlaceholderText(self.t("hf_placeholder"))
        self.btn_hf_search.setText(self.t("btn_search"))
        self.btn_hf_trend.setText(self.t("btn_hf_trend"))
        self.btn_hf_dl.setText(self.t("btn_hf_dl"))
        self.btn_hf_likes.setText(self.t("btn_hf_likes"))
        self.btn_hf_new.setText(self.t("btn_hf_new"))
        self.lbl_hf_models.setText(self.t("hf_models_lbl"))
        self.lbl_hf_files.setText(self.t("hf_files_lbl"))

        self.lbl_dl_header.setText(f"<b>{self.t('dl_active_grp')}</b>")
        self.lbl_dl_empty.setText(self.t("dl_empty"))

        self.lbl_tel_phase.setText(self.t("tel_waiting"))
        self.lbl_settings_header.setText(self.t("settings_title"))
        self.lbl_tel_speed.setText(self.t("speed_prefix").format(val="0.0"))
        if not self.active_model_info:
            self.lbl_mem_estimate.setText(self.t("mem_est_initial"))
        else:
            self.recalculate_memory_estimate()

        self.btn_back_main.setText(self.t("btn_back_main"))
        self.grp_set_lang.setTitle(self.t("set_grp_lang"))
        self.lbl_ui_lang.setText(self.t("lbl_ui_lang"))
        self.grp_set_sys.setTitle(self.t("set_grp_sys"))
        self.chk_autostart.setText(self.t("chk_autostart"))
        self.btn_install_desktop.setText(self.t("btn_install_desktop"))
        self.grp_set_hf.setTitle(self.t("set_grp_hf"))
        self.lbl_hf_token.setText(self.t("lbl_hf_token"))

        if self.runner_ref:
            self.runner_ref.refresh_menu_labels()

    # ============================================================
    # MODEL SEÇİMİ, KASA (VAULT) VE BİRLEŞİK YÜKLE/BOŞALT
    # ============================================================
    def reset_current_model_to_metadata(self):
        """Seçili modelin kaydedilmiş tüm özel ayarlarını temizler ve GGUF metadatasına döndürür."""
        path = getattr(self, "selected_model_path", None)
        if not path or path not in self.loaded_models:
            QMessageBox.information(self, "Linux Tray AI", "Lütfen önce Modeller sekmesinden bir model seçin.")
            return
        m_key = os.path.basename(path)
        if "model_vault" in self.cfg and m_key in self.cfg["model_vault"]:
            del self.cfg["model_vault"][m_key]
        if "per_model_cfg" in self.cfg and path in self.cfg["per_model_cfg"]:
            del self.cfg["per_model_cfg"][path]
        if "model_profiles" in self.cfg and m_key in self.cfg["model_profiles"]:
            del self.cfg["model_profiles"][m_key]
        self.save_app_config()
        # Önceki model kaydını tekrar tetiklememek için geçici olarak sıfırla
        self.selected_model_path = None
        self.select_and_apply_model(path)

    def select_and_apply_model(self, path):
        if not path or path not in self.loaded_models:
            return

        if getattr(self, "selected_model_path", None) and self.selected_model_path != path:
            self.save_model_full_config(self.selected_model_path)

        self.selected_model_path = path
        info = self.loaded_models[path]
        self.active_model_info = info
        extra_m = info.get("extra_meta", {})

        for idx in range(self.list_models.count()):
            it = self.list_models.item(idx)
            if it and it.data(Qt.ItemDataRole.UserRole) == path:
                self.list_models.blockSignals(True)
                self.list_models.setCurrentItem(it)
                self.list_models.blockSignals(False)
                break

        mtp_badge = self.t("badge_mtp_active").format(layers=info.get("mtp_layers", 1)) if info.get("has_mtp") else self.t("badge_mtp_none")
        yarn_badge = self.t("badge_yarn_active") if info.get("has_yarn") else self.t("badge_yarn_none")
        think_badge = "<span style='color:#bb9af7;'>✓ Düşünce</span>" if info.get("has_thinking") else "<span style='color:#565f89;'>Standart</span>"
        sampler_src = extra_m.get("sampler_source", "Profil")

        layers = max(1, int(info.get("total_layers", 32)))
        base_ctx = max(512, int(info.get("base_context", info.get("max_context", 4096))))
        rope_scale = float(extra_m.get("rope_scale", 1.0))

        self.lbl_model_meta_summary.setText(
            self.t("meta_summary_format").format(
                fn=info["filename"],
                arch=info["arch"].upper(),
                layers=layers,
                ctx=f"{base_ctx:,}",
                mtp=f"{mtp_badge} | {think_badge}",
                yarn=yarn_badge,
                src=sampler_src,
                temp=info.get("recommended_temp", 0.70),
                topp=info.get("recommended_topp", 0.90),
                minp=info.get("recommended_minp", 0.05)
            )
        )

        # 1. Adım: Önce GGUF metadatasına göre tüm temiz varsayılanları sinyal tetiklemeden uygula
        self._suppress_save = True
        try:
            for w in (self.slider_ngl, self.spin_ngl, self.slider_ctx, self.spin_ctx, self.cb_rope_scaling, self.cb_thinking_effort, self.chk_mtp):
                w.blockSignals(True)

            self.slider_ngl.setRange(0, layers)
            self.spin_ngl.setRange(0, layers)
            self.slider_ngl.setValue(layers)
            self.spin_ngl.setValue(layers)

            self.cb_rope_scaling.setCurrentText("Auto (Varsayılan)")
            self.slider_ctx.setRange(512, base_ctx)
            self.spin_ctx.setRange(512, base_ctx)
            self.slider_ctx.setValue(base_ctx)
            self.spin_ctx.setValue(base_ctx)

            self.spin_rope_base.setValue(float(extra_m.get("rope_freq_base", 10000.0)))
            self.spin_rope_scale.setValue(rope_scale)
            self.spin_temp.setValue(float(info.get("recommended_temp", 0.70)))
            self.spin_topp.setValue(float(info.get("recommended_topp", 0.90)))
            self.spin_minp.setValue(float(info.get("recommended_minp", 0.05)))
            self.spin_topk.setValue(int(info.get("recommended_top_k", 40)))

            has_real_mtp = bool(info.get("has_mtp", False))
            self.chk_mtp.setEnabled(has_real_mtp)
            if has_real_mtp:
                mtp_l = max(1, int(info.get("mtp_layers", 1)))
                reason = extra_m.get("mtp_reason", "Algılandı")
                self.chk_mtp.setChecked(True)
                self.chk_mtp.setText(self.t("chk_mtp_supported").format(layers=mtp_l, reason=reason))
                self.chk_mtp.setStyleSheet("color: #9ece6a; font-weight: bold;")
                self.chk_enable_draft.setChecked(False)
                self.spin_draft_max.setEnabled(True)
                self.spin_draft_max.setValue(3)
            else:
                self.chk_mtp.setChecked(False)
                mtp_note = extra_m.get("mtp_reason", "")
                self.chk_mtp.setText(f"{self.t('chk_mtp_none')} — [{mtp_note}]" if mtp_note else self.t("chk_mtp_none"))
                self.chk_mtp.setStyleSheet("color: #a9b1d6;")
                self.chk_enable_draft.setEnabled(True)

            has_thinking = bool(info.get("has_thinking", False))
            self.cb_thinking_effort.setEnabled(has_thinking)
            if has_thinking:
                self.cb_thinking_effort.setCurrentIndex(2)
                self.spin_thinking_tokens.setEnabled(False)
            else:
                self.cb_thinking_effort.setCurrentIndex(0)
                self.spin_thinking_tokens.setEnabled(False)
        finally:
            for w in (self.slider_ngl, self.spin_ngl, self.slider_ctx, self.spin_ctx, self.cb_rope_scaling, self.cb_thinking_effort, self.chk_mtp):
                w.blockSignals(False)
            self._suppress_save = False

        # 2. Adım: Kullanıcının bu model için kaydettiği geçerli özel ayarları geri yükle
        self.restore_model_full_config(path)

        self.recalculate_memory_estimate()
        self._update_multi_gpu_preview()
        self._refresh_model_action_ui()

    def on_gateway_request_switch_model(self, model_id):
        models = self.get_gateway_models_list()
        target_path = None
        if model_id:
            for m in models:
                p = m["path"]
                clean_id = os.path.splitext(m["filename"])[0]
                if model_id.lower() == clean_id.lower() or model_id.lower() in clean_id.lower() or model_id.lower() in p.lower():
                    target_path = p
                    if p not in self.loaded_models:
                        self.loaded_models[p] = m
                    break

        if not target_path:
            for cand in (getattr(self, "last_loaded_model_path", None), getattr(self, "selected_model_path", None)):
                if cand and os.path.exists(cand):
                    target_path = cand
                    break
            if not target_path and models:
                target_path = models[0]["path"]

        if target_path and os.path.exists(target_path):
            self.select_and_apply_model(target_path)
            self.load_selected_model()

    def on_model_selected(self, item):
        self.save_model_full_config()
        path = item.data(Qt.ItemDataRole.UserRole)
        self.select_and_apply_model(path)

    def get_current_active_model_id(self):
        if hasattr(self, "server_mgr") and not self.server_mgr.is_running():
            self.loaded_model_info = None
            return None
        if getattr(self, "loaded_model_info", None):
            return self.loaded_model_info.get("alias") or os.path.basename(self.loaded_model_info.get("path", ""))
        return None

    def get_gateway_models_list(self):
        models_dict = {}
        for p, m in self.loaded_models.items():
            if os.path.exists(p) and not is_secondary_gguf_shard(p):
                models_dict[p] = m
        try:
            for m in self.cache_mgr.get_all_cached_models():
                p = m["path"]
                if p not in models_dict and os.path.exists(p) and "mmproj" not in os.path.basename(p).lower() and not is_secondary_gguf_shard(p):
                    models_dict[p] = m
        except Exception:
            pass
        return list(models_dict.values())

    def _get_running_model_name(self):
        if getattr(self, "running_model_name", None):
            return self.running_model_name
        if getattr(self, "_locked_running_model", None):
            return self._locked_running_model
        if getattr(self, "loaded_model_info", None) and self.loaded_model_info.get("path"):
            return os.path.basename(self.loaded_model_info["path"])
        return "Model"

    def on_load_unload_clicked(self):
        is_running = hasattr(self, "server_mgr") and self.server_mgr.is_running()
        running_path = getattr(self, "running_model_path", None)
        selected_path = getattr(self, "selected_model_path", None)

        if is_running:
            if getattr(self, "_is_model_loading", False):
                self.unload_current_model()
            elif not selected_path or (running_path and selected_path == running_path):
                self.unload_current_model()
            else:
                self.load_selected_model()
        else:
            if selected_path:
                self.load_selected_model()

    def _refresh_model_action_ui(self):
        is_running = hasattr(self, "server_mgr") and self.server_mgr.is_running()
        is_loading = bool(getattr(self, "_is_model_loading", False)) and is_running
        loaded_name = self._get_running_model_name() if is_running else None
        running_path = getattr(self, "running_model_path", None) if is_running else None
        selected_path = getattr(self, "selected_model_path", None)
        selected_name = os.path.basename(self.active_model_info.get("path", "")) if getattr(self, "active_model_info", None) else None

        if is_running and not is_loading and loaded_name and hasattr(self, "lbl_load_stage"):
            self.lbl_load_stage.setText(f"{loaded_name} (%100)")

        target_btn = getattr(self, "btn_load_model", None)
        if not target_btn:
            return

        if not getattr(self, "server_service_enabled", True):
            target_btn.setEnabled(False)
            target_btn.setText(self.t("btn_load"))
            set_btn_icon(target_btn, "rocket", "#565f89", 15)
            target_btn.setStyleSheet(
                "QPushButton { background: #24283b; color: #565f89; font-size: 12px; font-weight: bold; "
                "border: none; border-radius: 6px; padding: 4px 14px; }"
            )
            return

        same_model = bool(running_path and selected_path and running_path == selected_path) or (
            bool(loaded_name and selected_name and loaded_name == selected_name)
        )

        if is_loading:
            target_btn.setEnabled(True)
            target_btn.setText(self.t("btn_cancel_load"))
            set_btn_icon(target_btn, "stop", "#f7768e", 14)
            target_btn.setStyleSheet("""
                QPushButton {
                    background: #2d1f2a;
                    border: 1px solid #f7768e;
                    color: #f7768e;
                    font-size: 12px;
                    font-weight: bold;
                    border-radius: 6px;
                    padding: 4px 14px;
                }
                QPushButton:hover {
                    background: #f7768e;
                    color: #15161e;
                }
            """)
        elif is_running and (same_model or not selected_path):
            target_btn.setEnabled(True)
            target_btn.setText(self.t("btn_unload"))
            set_btn_icon(target_btn, "stop", "#15161e", 14)
            target_btn.setStyleSheet("""
                QPushButton {
                    background: #f7768e;
                    color: #15161e;
                    font-size: 12px;
                    font-weight: bold;
                    border: none;
                    border-radius: 6px;
                    padding: 4px 14px;
                }
                QPushButton:hover {
                    background: #ff94a7;
                }
            """)
        elif is_running and selected_path:
            target_btn.setEnabled(True)
            target_btn.setText(self.t("btn_switch_model"))
            set_btn_icon(target_btn, "refresh", "#15161e", 15)
            target_btn.setStyleSheet("""
                QPushButton {
                    background: #e0af68;
                    color: #15161e;
                    font-size: 12px;
                    font-weight: bold;
                    border: none;
                    border-radius: 6px;
                    padding: 4px 14px;
                }
                QPushButton:hover {
                    background: #f0c47e;
                }
            """)
        elif selected_path:
            target_btn.setEnabled(True)
            target_btn.setText(self.t("btn_load"))
            set_btn_icon(target_btn, "rocket", "#15161e", 15)
            target_btn.setStyleSheet("""
                QPushButton {
                    background: #9ece6a;
                    color: #15161e;
                    font-size: 12px;
                    font-weight: bold;
                    border: none;
                    border-radius: 6px;
                    padding: 4px 14px;
                }
                QPushButton:hover {
                    background: #b9f27c;
                }
            """)
        else:
            target_btn.setEnabled(False)
            target_btn.setText(self.t("btn_select_model"))
            set_btn_icon(target_btn, "layers", "#565f89", 15)
            target_btn.setStyleSheet("""
                QPushButton {
                    background: #24283b;
                    color: #565f89;
                    font-size: 12px;
                    font-weight: bold;
                    border: 1px solid #3b4261;
                    border-radius: 6px;
                    padding: 4px 14px;
                }
            """)

    def _collect_all_current_settings(self):
        info = getattr(self, "active_model_info", None) or {}
        return {
            "_meta_ver": 7,
            "_meta_ctx": int(info.get("base_context", info.get("max_context", 4096))),
            "_meta_layers": int(info.get("total_layers", 32)),
            "ctx": self.spin_ctx.value(),
            "ngl": self.spin_ngl.value(),
            "context_shift": self.chk_ctx_shift.isChecked(),
            "cache_k": self.cb_cache_k.currentText(),
            "cache_v": self.cb_cache_v.currentText(),
            "fa": self.chk_fa.isChecked(),
            "offload_kv": self.chk_offload_kv.isChecked(),
            "mmap": self.chk_mmap.isChecked(),
            "mlock": self.chk_mlock.isChecked(),
            "prompt_cache": self.chk_prompt_cache.isChecked(),
            "threads": self.spin_threads.value(),
            "threads_batch": self.spin_threads_batch.value(),
            "batch": self.spin_batch.value(),
            "ubatch": self.spin_ubatch.value(),
            "parallel": self.spin_parallel.value(),
            "cont_batch": self.chk_cont_batch.isChecked(),
            "rope_base": self.spin_rope_base.value(),
            "rope_scale": self.spin_rope_scale.value(),
            "thinking_effort_idx": self.cb_thinking_effort.currentIndex(),
            "thinking_tokens": self.spin_thinking_tokens.value(),
            "mtp": self.chk_mtp.isChecked(),
            "enable_draft": self.chk_enable_draft.isChecked(),
            "draft_path": getattr(self, "selected_draft_path", None),
            "draft_max": self.spin_draft_max.value(),
            "temp": round(self.spin_temp.value(), 2),
            "topk": self.spin_topk.value(),
            "topp": round(self.spin_topp.value(), 2),
            "minp": round(self.spin_minp.value(), 2),
            "rep_pen": round(self.spin_rep_pen.value(), 2),
            "rep_n": self.spin_rep_n.value(),
            "pres_pen": round(self.spin_pres_pen.value(), 2),
            "freq_pen": round(self.spin_freq_pen.value(), 2),
            "mirostat_idx": self.cb_mirostat.currentIndex(),
            "seed": self.spin_seed.value(),
            "dry_mult": round(self.spin_dry_mult.value(), 2),
            "dry_base": round(self.spin_dry_base.value(), 2),
            "xtc_prob": round(self.spin_xtc_prob.value(), 2),
            "xtc_thresh": round(self.spin_xtc_thresh.value(), 2),
            "dynatemp": round(self.spin_dynatemp.value(), 2),
            "typical": round(self.spin_typical.value(), 2),
            "rope_scaling": self.cb_rope_scaling.currentText(),
            "yarn_ext": round(self.spin_yarn_ext.value(), 2),
            "chat_template": self.cb_chat_template.currentText(),
            "custom_flags": self.input_custom_flags.text().strip(),
            "preset_idx": self.cb_preset.currentIndex(),
            "split_mode": self.cb_split_mode.currentData(),
            "kv_placement": self.cb_kv_placement.currentData()
        }

    def save_model_full_config(self, m_path=None):
        if getattr(self, "_suppress_save", False):
            return
        target_path = m_path or getattr(self, "selected_model_path", None)
        if not target_path or not os.path.exists(target_path):
            return
        m_key = os.path.basename(target_path)
        self.cfg.setdefault("model_vault", {})[m_key] = self._collect_all_current_settings()
        self.cfg["last_selected_model_path"] = target_path
        self.save_app_config()

    def save_current_model_custom_config(self):
        self.save_model_full_config()

    def restore_model_full_config(self, target_path):
        if not target_path:
            return False
        m_key = os.path.basename(target_path)
        vault = self.cfg.get("model_vault", {})
        if m_key in vault:
            saved = vault[m_key]
        elif target_path in self.cfg.get("per_model_cfg", {}):
            saved = self.cfg["per_model_cfg"][target_path]
        elif m_key in self.cfg.get("model_profiles", {}):
            saved = self.cfg["model_profiles"][m_key]
        else:
            return False

        self._suppress_save = True
        try:
            info = getattr(self, "active_model_info", None) or {}
            base_ctx = max(512, int(info.get("base_context", info.get("max_context", 4096))))
            max_layers = max(1, int(info.get("total_layers", 32)))
            stale_meta = saved.get("_meta_ver", 0) < 7

            saved_scaling = str(saved.get("rope_scaling", "Auto (Varsayılan)"))
            self.cb_rope_scaling.blockSignals(True)
            self.cb_rope_scaling.setCurrentText(saved_scaling)
            self.cb_rope_scaling.blockSignals(False)

            is_scale = any(k in saved_scaling.lower() for k in ("yarn", "linear"))
            scale_val = float(saved.get("rope_scale", 1.0))
            t_max = min(1048576, max(int(base_ctx * (max(scale_val, 4.0) if scale_val > 1.0 else 4.0)), 262144)) if is_scale else base_ctx

            self.slider_ctx.blockSignals(True)
            self.spin_ctx.blockSignals(True)
            self.slider_ctx.setRange(512, t_max)
            self.spin_ctx.setRange(512, t_max)
            if not stale_meta:
                req_ctx = max(512, min(t_max, int(saved.get("ctx", saved.get("ctx_size", base_ctx)))))
                self.spin_ctx.setValue(req_ctx)
                self.slider_ctx.setValue(req_ctx)
            self.slider_ctx.blockSignals(False)
            self.spin_ctx.blockSignals(False)

            if "ngl" in saved and not stale_meta:
                clamped_ngl = max(0, min(max_layers, int(saved["ngl"])))
                self.slider_ngl.blockSignals(True)
                self.spin_ngl.blockSignals(True)
                self.spin_ngl.setValue(clamped_ngl)
                self.slider_ngl.setValue(clamped_ngl)
                self.slider_ngl.blockSignals(False)
                self.spin_ngl.blockSignals(False)
            if "context_shift" in saved:
                self.chk_ctx_shift.setChecked(bool(saved["context_shift"]))
            if "cache_k" in saved:
                self.cb_cache_k.setCurrentText(str(saved["cache_k"]))
            if "cache_v" in saved:
                self.cb_cache_v.setCurrentText(str(saved["cache_v"]))
            if "fa" in saved or "flash_attn" in saved:
                self.chk_fa.setChecked(bool(saved.get("fa", saved.get("flash_attn", True))))
            if "offload_kv" in saved:
                self.chk_offload_kv.setChecked(bool(saved["offload_kv"]))
            if "mmap" in saved:
                self.chk_mmap.setChecked(bool(saved["mmap"]))
            if "mlock" in saved:
                self.chk_mlock.setChecked(bool(saved["mlock"]))
            if "prompt_cache" in saved:
                self.chk_prompt_cache.setChecked(bool(saved["prompt_cache"]))
            if "threads" in saved:
                self.spin_threads.setValue(int(saved["threads"]))
            if "threads_batch" in saved:
                self.spin_threads_batch.setValue(int(saved["threads_batch"]))
            if "batch" in saved:
                self.spin_batch.setValue(int(saved["batch"]))
            if "ubatch" in saved:
                self.spin_ubatch.setValue(int(saved["ubatch"]))
            if "parallel" in saved:
                self.spin_parallel.setValue(int(saved["parallel"]))
            if "cont_batch" in saved:
                self.chk_cont_batch.setChecked(bool(saved["cont_batch"]))
            if "rope_base" in saved and not stale_meta:
                self.spin_rope_base.setValue(float(saved["rope_base"]))
            if "rope_scale" in saved and not stale_meta:
                self.spin_rope_scale.setValue(float(saved["rope_scale"]))
            if "thinking_effort_idx" in saved and bool(info.get("has_thinking", False)) and not stale_meta:
                eff_i = int(saved["thinking_effort_idx"])
                self.cb_thinking_effort.setCurrentIndex(eff_i)
                self.spin_thinking_tokens.setEnabled(eff_i == 4)
            if "thinking_tokens" in saved and bool(info.get("has_thinking", False)):
                self.spin_thinking_tokens.setValue(int(saved["thinking_tokens"]))
            if "mtp" in saved and not stale_meta:
                has_mtp_support = bool(info.get("has_mtp", False))
                self.chk_mtp.setChecked(bool(saved["mtp"]) and has_mtp_support)
            if "enable_draft" in saved:
                self.chk_enable_draft.setChecked(bool(saved["enable_draft"]))
            if saved.get("draft_path") and os.path.exists(saved["draft_path"]):
                self.selected_draft_path = saved["draft_path"]
                self.lbl_draft_file.setText(os.path.basename(saved["draft_path"]))
            if "draft_max" in saved:
                self.spin_draft_max.setValue(int(saved["draft_max"]))
            if "temp" in saved:
                self.spin_temp.setValue(float(saved["temp"]))
            if "topk" in saved:
                self.spin_topk.setValue(int(saved["topk"]))
            if "topp" in saved:
                self.spin_topp.setValue(float(saved["topp"]))
            if "minp" in saved:
                self.spin_minp.setValue(float(saved["minp"]))
            if "rep_pen" in saved:
                self.spin_rep_pen.setValue(float(saved["rep_pen"]))
            if "rep_n" in saved:
                self.spin_rep_n.setValue(int(saved["rep_n"]))
            if "pres_pen" in saved:
                self.spin_pres_pen.setValue(float(saved["pres_pen"]))
            if "freq_pen" in saved:
                self.spin_freq_pen.setValue(float(saved["freq_pen"]))
            if "mirostat_idx" in saved:
                self.cb_mirostat.setCurrentIndex(int(saved["mirostat_idx"]))
            if "seed" in saved:
                self.spin_seed.setValue(int(saved["seed"]))
            if "dry_mult" in saved:
                self.spin_dry_mult.setValue(float(saved["dry_mult"]))
            if "dry_base" in saved:
                self.spin_dry_base.setValue(float(saved["dry_base"]))
            if "xtc_prob" in saved:
                self.spin_xtc_prob.setValue(float(saved["xtc_prob"]))
            if "xtc_thresh" in saved:
                self.spin_xtc_thresh.setValue(float(saved["xtc_thresh"]))
            if "dynatemp" in saved:
                self.spin_dynatemp.setValue(float(saved["dynatemp"]))
            if "typical" in saved:
                self.spin_typical.setValue(float(saved["typical"]))
            if "yarn_ext" in saved:
                self.spin_yarn_ext.setValue(float(saved["yarn_ext"]))
            if "chat_template" in saved:
                self.cb_chat_template.setCurrentText(str(saved["chat_template"]))
            if "custom_flags" in saved:
                self.input_custom_flags.setText(str(saved["custom_flags"]))
            if "preset_idx" in saved:
                self.cb_preset.blockSignals(True)
                self.cb_preset.setCurrentIndex(int(saved["preset_idx"]))
                self.cb_preset.blockSignals(False)
            if "split_mode" in saved:
                idx = self.cb_split_mode.findData(saved["split_mode"])
                if idx >= 0:
                    self.cb_split_mode.setCurrentIndex(idx)
            if "kv_placement" in saved:
                idx = self.cb_kv_placement.findData(saved["kv_placement"])
                if idx >= 0:
                    self.cb_kv_placement.setCurrentIndex(idx)

            self.recalculate_memory_estimate()
            return True
        finally:
            self._suppress_save = False

    # ============================================================
    # MODEL YÜKLEME (TÜM CLI PARAMETRELERİ BAĞLI) & BOŞALTMA
    # ============================================================
    def build_llama_server_flags(self, engine="llama-server"):
        """Arayüzdeki tüm aktif model ve donanım ayarlarını eksiksiz llama-server argüman listesine dönüştürür."""
        extra = []
        env_vars = {}
        ngl = self.spin_ngl.value()

        # Kullanıcı özel bayraklarını önceden ayrıştır (çakışanlarda kullanıcının özel bayrağını koru)
        custom_f = self.input_custom_flags.text().strip()
        try:
            custom_tokens = shlex.split(custom_f) if custom_f else []
        except ValueError:
            custom_tokens = custom_f.split() if custom_f else []
        custom_flag_set = {tok for tok in custom_tokens if tok.startswith("-")}

        def add_flag(flag, *vals):
            if flag not in custom_flag_set:
                extra.append(flag)
                extra.extend(str(v) for v in vals)

        # 1. Context shifting
        if self.chk_ctx_shift.isChecked():
            add_flag("--context-shift")
        else:
            add_flag("--no-context-shift")

        # 2. KV Cache quantization & Flash Attention
        cache_k = self.cb_cache_k.currentText().strip()
        cache_v = self.cb_cache_v.currentText().strip()
        if cache_k:
            add_flag("-ctk", cache_k)
        if cache_v:
            add_flag("-ctv", cache_v)

        fa_val = "on" if self.chk_fa.isChecked() else "off"
        if "-fa" not in custom_flag_set and "--flash-attn" not in custom_flag_set:
            extra.extend(["-fa", fa_val])

        # 3. Memory load mode (mmap / mlock) — yeni ve eski llama-server sürümleriyle tam uyumlu
        use_mmap = self.chk_mmap.isChecked()
        use_mlock = self.chk_mlock.isChecked()
        if self.server_mgr.supports_flag(engine, "--load-mode"):
            if use_mmap and use_mlock:
                add_flag("--load-mode", "mmap+mlock")
            elif not use_mmap and use_mlock:
                add_flag("--load-mode", "mlock")
            elif not use_mmap and not use_mlock:
                add_flag("--load-mode", "none")
        else:
            if not use_mmap and self.server_mgr.supports_flag(engine, "--no-mmap"):
                add_flag("--no-mmap")
            if use_mlock and self.server_mgr.supports_flag(engine, "--mlock"):
                add_flag("--mlock")

        # 4. Prompt Caching
        if self.chk_prompt_cache.isChecked() and self.server_mgr.supports_flag(engine, "--cache-reuse"):
            add_flag("--cache-reuse", 256)

        # 5. CPU Threads, Batch, Parallel Slots & Continuous Batching
        if "-t" not in custom_flag_set and "--threads" not in custom_flag_set:
            extra.extend(["-t", str(self.spin_threads.value())])
        if "-tb" not in custom_flag_set and "--threads-batch" not in custom_flag_set:
            extra.extend(["-tb", str(self.spin_threads_batch.value())])
        if "-b" not in custom_flag_set and "--batch-size" not in custom_flag_set:
            extra.extend(["-b", str(self.spin_batch.value())])
        if "-ub" not in custom_flag_set and "--ubatch-size" not in custom_flag_set:
            extra.extend(["-ub", str(self.spin_ubatch.value())])
        if "-np" not in custom_flag_set and "--parallel" not in custom_flag_set:
            extra.extend(["-np", str(self.spin_parallel.value())])

        if self.chk_cont_batch.isChecked():
            if "-cb" not in custom_flag_set and "--cont-batching" not in custom_flag_set:
                extra.append("-cb")
        else:
            if "-nocb" not in custom_flag_set and "--no-cont-batching" not in custom_flag_set:
                extra.append("--no-cont-batching")

        # 6. RoPE Base / Scale / Scaling Type / YaRN
        native_rope_base = float((self.active_model_info or {}).get("extra_meta", {}).get("rope_freq_base", 10000.0))
        if self.spin_rope_base.value() > 0 and abs(self.spin_rope_base.value() - native_rope_base) > 0.5:
            add_flag("--rope-freq-base", f"{self.spin_rope_base.value():.1f}")
        if self.spin_rope_scale.value() > 0 and abs(self.spin_rope_scale.value() - 1.0) > 0.001:
            add_flag("--rope-freq-scale", f"{self.spin_rope_scale.value():.4f}")
        if self.cb_rope_scaling.currentIndex() > 0:
            add_flag("--rope-scaling", self.cb_rope_scaling.currentText())
        if self.spin_yarn_ext.value() >= 0.0:
            add_flag("--yarn-ext-factor", f"{self.spin_yarn_ext.value():.2f}")

        # 7. Tool Calling (Jinja)
        if self.chk_tools.isChecked():
            add_flag("--jinja")

        # 8. Multi-GPU & KV Cache Placement
        active_gpu_ids = [str(gid) for gid, btn in self.gpu_toggles.items() if btn.isChecked()]
        if not active_gpu_ids:
            ngl = 0
        else:
            devs_csv = ",".join(active_gpu_ids)
            env_vars["GGML_VK_VISIBLE_DEVICES"] = devs_csv
            env_vars["ROCR_VISIBLE_DEVICES"] = devs_csv
            env_vars["HIP_VISIBLE_DEVICES"] = devs_csv
            env_vars["CUDA_VISIBLE_DEVICES"] = devs_csv

            sel_main_gid = str(self.cb_main_gpu.currentData()) if hasattr(self, "cb_main_gpu") else active_gpu_ids[0]
            main_gpu_idx = active_gpu_ids.index(sel_main_gid) if sel_main_gid in active_gpu_ids else 0

            if len(active_gpu_ids) == 1:
                add_flag("--split-mode", "none")
                add_flag("--main-gpu", "0")
            else:
                split_mode = self.cb_split_mode.currentData() if hasattr(self, "cb_split_mode") else "layer"
                add_flag("--split-mode", split_mode)
                add_flag("--main-gpu", str(main_gpu_idx))

                calc_mode = self.cb_split_calc.currentData() if hasattr(self, "cb_split_calc") else "auto"
                if calc_mode == "auto":
                    proportions = []
                    for gid in active_gpu_ids:
                        tot_vram = getattr(self, "gpu_vram_widgets", {}).get(int(gid), {}).get("total_gb", 8.0)
                        hr_spin = getattr(self, "gpu_headroom_spins", {}).get(gid)
                        headroom = hr_spin.value() if hr_spin else 2.5
                        usable = max(0.2, tot_vram - headroom)
                        proportions.append(f"{usable:.1f}")
                    add_flag("-ts", ",".join(proportions))
                elif len(active_gpu_ids) == 2:
                    val = self.slider_gpu_ratio.value() if hasattr(self, "slider_gpu_ratio") else 50
                    add_flag("-ts", f"{max(1, val)},{max(1, 100 - val)}")

        kv_target = self.cb_kv_placement.currentData() if hasattr(self, "cb_kv_placement") else "gpu"
        if kv_target == "ram" or not self.chk_offload_kv.isChecked():
            add_flag("-nkvo")

        # 9. Reasoning Budget
        if self.cb_thinking_effort.isEnabled():
            eff_idx = self.cb_thinking_effort.currentIndex()
            budget_map = {0: 0, 1: 1024, 2: 4096, 3: 16384, 4: self.spin_thinking_tokens.value()}
            add_flag("--reasoning-budget", budget_map.get(eff_idx, 4096))

        # 10. Core Samplers
        add_flag("--temp", f"{self.spin_temp.value():.2f}")
        add_flag("--top-k", self.spin_topk.value())
        add_flag("--top-p", f"{self.spin_topp.value():.2f}")
        add_flag("--min-p", f"{self.spin_minp.value():.2f}")
        add_flag("--repeat-penalty", f"{self.spin_rep_pen.value():.2f}")
        add_flag("--repeat-last-n", self.spin_rep_n.value())
        if abs(self.spin_pres_pen.value()) > 1e-6:
            add_flag("--presence-penalty", f"{self.spin_pres_pen.value():.2f}")
        if abs(self.spin_freq_pen.value()) > 1e-6:
            add_flag("--frequency-penalty", f"{self.spin_freq_pen.value():.2f}")
        if self.cb_mirostat.currentIndex() > 0:
            add_flag("--mirostat", self.cb_mirostat.currentIndex())
        if self.spin_seed.value() >= 0:
            add_flag("--seed", self.spin_seed.value())

        # 11. Advanced Samplers (DRY, XTC, Dynatemp, Typical-P)
        if self.spin_dry_mult.value() > 0.0:
            add_flag("--dry-multiplier", f"{self.spin_dry_mult.value():.2f}")
            add_flag("--dry-base", f"{self.spin_dry_base.value():.2f}")
        if self.spin_xtc_prob.value() > 0.0:
            add_flag("--xtc-probability", f"{self.spin_xtc_prob.value():.2f}")
            add_flag("--xtc-threshold", f"{self.spin_xtc_thresh.value():.2f}")
        if self.spin_dynatemp.value() > 0.0:
            add_flag("--dynatemp-range", f"{self.spin_dynatemp.value():.2f}")
        if self.spin_typical.value() < 1.0:
            add_flag("--typical", f"{self.spin_typical.value():.2f}")

        # 12. Chat Template Override
        if self.cb_chat_template.currentIndex() > 0:
            add_flag("--chat-template", self.cb_chat_template.currentText())

        # 13. Speculative Decoding (MTP / Draft)
        draft_val = str(self.spin_draft_max.value()) if self.spin_draft_max.isEnabled() else "3"
        has_real_mtp = bool(self.active_model_info.get("has_mtp", False)) if getattr(self, "active_model_info", None) else False
        if self.chk_mtp.isChecked() and has_real_mtp:
            extra.extend([
                "--spec-type", "draft-mtp",
                "--spec-draft-n-max", draft_val,
                "--spec-draft-n-min", "0",
                "--spec-draft-p-min", "0",
                "--kv-unified"
            ])
        if self.chk_enable_draft.isChecked() and self.selected_draft_path and os.path.exists(self.selected_draft_path):
            extra.extend(["-md", self.selected_draft_path, "--spec-draft-n-max", str(self.spin_draft_max.value())])

        # 14. Auto-detect Vision mmproj
        mmproj_path = None
        if self.selected_model_path:
            model_dir = os.path.dirname(self.selected_model_path)
            try:
                for cand in os.listdir(model_dir):
                    if "mmproj" in cand.lower() and cand.lower().endswith(".gguf"):
                        mmproj_path = os.path.join(model_dir, cand)
                        break
            except Exception:
                pass
            if mmproj_path and os.path.exists(mmproj_path):
                add_flag("--mmproj", mmproj_path)

            clean_model_id = os.path.splitext(strip_shard_suffix(os.path.basename(self.selected_model_path)))[0]
            add_flag("--alias", clean_model_id)

        # 15. Kullanıcının özel CLI bayraklarını sona ekle
        if custom_tokens:
            extra.extend(custom_tokens)

        return ngl, extra, env_vars, mmproj_path

    def load_selected_model(self):
        if not getattr(self, "selected_model_path", None) or not os.path.exists(self.selected_model_path):
            if getattr(self, "active_model_info", None) and self.active_model_info.get("path"):
                self.selected_model_path = self.active_model_info["path"]
            else:
                return

        if not getattr(self, "server_service_enabled", True):
            return

        self.save_model_full_config()

        self.running_model_path = self.selected_model_path
        self.running_model_name = os.path.basename(self.running_model_path)
        self._locked_running_model = self.running_model_name
        if getattr(self, "active_model_info", None):
            self.loaded_model_info = dict(self.active_model_info)
        else:
            self.loaded_model_info = {"path": self.running_model_path, "name": self.running_model_name}

        engine = "llama-server"
        host = "127.0.0.1"
        port = getattr(self, "upstream_port", self.spin_port.value() + 1)
        ctx = self.spin_ctx.value()
        ngl, extra, env_vars, mmproj_path = self.build_llama_server_flags(engine)

        self.txt_logs.clear()
        self.poller.set_port(port)
        self.poller.reset_ready()
        self.load_progress_bar.setValue(5)

        shard_info = parse_gguf_shard_info(self.selected_model_path)
        model_size = shard_info["total_size_bytes"] / (1024**3)
        if mmproj_path and os.path.exists(mmproj_path):
            model_size += os.path.getsize(mmproj_path) / (1024**3)
        self._loading_target_gb = max(0.5, model_size)

        self._vram_start_map = {}
        for gid, w in getattr(self, "gpu_vram_widgets", {}).items():
            self._vram_start_map[gid] = read_gpu_vram_used_gb(
                w.get("drm_card", gid),
                is_igpu=w.get("is_igpu", None),
                is_nvidia=w.get("is_nvidia", False),
                dev_name=w.get("dev_name", "")
            )

        self._io_start_bytes = 0
        self._last_loaded_gb = 0.0
        self._last_track_time = time.time()
        self._anim_tick = 0

        self.lbl_load_stage.setText(f"⏳ Model okunuyor: 0.00 / {self._loading_target_gb:.2f} GB (%5)")
        self.set_status_badge("loading", self.t("srv_loading"))
        self.btn_drop_cache.setEnabled(False)
        self._is_model_loading = True
        self.set_tray_state("loading")
        self.load_tracker_timer.start(250)

        try:
            total_l = self.active_model_info.get("total_layers", 32) if self.active_model_info else 32
            self.last_loaded_model_path = self.selected_model_path
            self.touch_model_activity()
            reader = self.server_mgr.start_model(
                engine_name=engine,
                model_path=self.selected_model_path,
                host=host,
                port=port,
                ngl=ngl,
                ctx=ctx,
                extra_flags=extra,
                env_vars=env_vars,
                total_layers=total_l
            )
            reader.log_line.connect(self.on_server_log)
            reader.load_progress.connect(self.on_load_progress)
            reader.server_ready.connect(self.on_model_ready)
            reader.server_stopped.connect(self.on_process_stopped)
            reader.tool_call_detected.connect(self.on_tool_call_log)

            self._refresh_model_action_ui()
        except Exception as e:
            self._is_model_loading = False
            self.btn_drop_cache.setEnabled(True)
            self._refresh_model_action_ui()
            QMessageBox.critical(self, "Error", str(e))

    def unload_current_model(self):
        if hasattr(self, "load_tracker_timer"):
            self.load_tracker_timer.stop()
        self._is_model_loading = False
        self.server_mgr.stop_model()
        self.poller.reset_ready()
        self.running_model_path = None
        self.running_model_name = None
        self._locked_running_model = None
        self.loaded_model_info = None
        self.load_progress_bar.setValue(0)
        self.bar_prompt_activity.setValue(0)
        self.lbl_load_stage.setText(self.t("lbl_no_model"))
        self.lbl_tel_phase.setText(self.t("tel_waiting"))
        self.lbl_prompt_read.setText(self.t("prompt_read_prefix").format(val=0))
        self.lbl_token_counter.setText(self.t("tokens_prefix").format(val=0))
        self.btn_drop_cache.setEnabled(True)
        if self.server_service_enabled:
            self.set_status_badge("unloaded", self.t("srv_unloaded"))
            self.set_tray_state("ready")
        if self._chat_dialog:
            self._chat_dialog.update_model_header()
        self._refresh_model_action_ui()

    def _track_model_loading_progress(self):
        if not self.server_mgr.is_running() or not self.selected_model_path:
            self.load_tracker_timer.stop()
            return

        target_gb = getattr(self, "_loading_target_gb", 0.0)
        if target_gb <= 0:
            return

        proc = getattr(self.server_mgr, "process", None)
        if not proc or proc.poll() is not None:
            self.load_tracker_timer.stop()
            return

        try:
            p = psutil.Process(proc.pid)
            io_gb = 0.0
            try:
                cur_io = p.io_counters().read_bytes
                start_io = getattr(self, "_io_start_bytes", cur_io)
                io_gb = max(0.0, (cur_io - start_io) / (1024 ** 3))
            except Exception:
                pass

            vram_delta_gb = 0.0
            for gid, w in getattr(self, "gpu_vram_widgets", {}).items():
                cur_v = read_gpu_vram_used_gb(
                    w.get("drm_card", gid),
                    is_igpu=w.get("is_igpu", None),
                    is_nvidia=w.get("is_nvidia", False),
                    dev_name=w.get("dev_name", "")
                )
                start_v = getattr(self, "_vram_start_map", {}).get(gid, cur_v)
                vram_delta_gb += max(0.0, cur_v - start_v)

            rss_gb = p.memory_info().rss / (1024 ** 3)
            loaded_gb = min(target_gb, max(io_gb, vram_delta_gb, rss_gb))

            now = time.time()
            dt = max(0.1, now - getattr(self, "_last_track_time", now))
            last_loaded = getattr(self, "_last_loaded_gb", loaded_gb)
            speed_mb = max(0.0, ((loaded_gb - last_loaded) * 1024) / dt)
            self._last_loaded_gb = loaded_gb
            self._last_track_time = now

            calculated_pct = int(min(1.0, loaded_gb / target_gb) * 85.0)
            new_val = min(85, max(5, max(self.load_progress_bar.value(), calculated_pct)))
            self.load_progress_bar.setValue(new_val)

            glyphs = ["◐", "◓", "◑", "◒"]
            self._anim_tick = getattr(self, "_anim_tick", 0) + 1
            g = glyphs[self._anim_tick % len(glyphs)]
            speed_str = f" • {speed_mb:.0f} MB/s" if speed_mb >= 1.0 else ""
            self.lbl_load_stage.setText(f"{g} Yükleniyor: {loaded_gb:.2f} / {target_gb:.2f} GB (%{new_val}){speed_str}")
        except Exception:
            pass

    def on_load_progress(self, pct, stage_text):
        if pct >= self.load_progress_bar.value():
            self.load_progress_bar.setValue(pct)
            self.lbl_load_stage.setText(f"⏳ {stage_text} (%{pct})")

    def on_health_loading_tick(self):
        pass

    def on_health_confirmed_ready(self):
        if not self.server_mgr.is_running():
            self.poller.reset_ready()
            return
        if self.server_mgr.reader_thread:
            self.server_mgr.reader_thread.mark_ready_external()
        else:
            self.on_model_ready()

    def on_model_ready(self):
        if hasattr(self, "load_tracker_timer"):
            self.load_tracker_timer.stop()
        self._is_model_loading = False
        self.load_progress_bar.setValue(100)
        m_name = self._get_running_model_name()
        self.lbl_load_stage.setText(f"{m_name} (%100)")
        self.touch_model_activity()
        self.lbl_tel_phase.setText(self.t("tel_waiting"))
        self.set_status_badge("ready", self.t("srv_ready"))
        self.btn_drop_cache.setEnabled(False)
        self.set_tray_state("active")
        if self._chat_dialog:
            self._chat_dialog.update_model_header()
        self._refresh_model_action_ui()

    def on_tool_call_log(self, msg):
        self.remote_tool_active = True
        self.lbl_tel_phase.setText(self.t("tel_tool"))

    def on_live_telemetry(self, info):
        is_proc = info["is_processing"]
        phase = info["phase"]
        n_ctx = info["n_ctx"]
        n_past = info["n_past"]
        tokens_gen = info.get("tokens_generated", 0)
        tg_speed = info.get("tg_speed", 0.0)
        pp_speed = info.get("pp_speed", 0.0)
        is_tool = info.get("is_tool_call", False) or self.remote_tool_active

        self.lbl_ctx_usage.setText(self.t("ctx_prefix").format(past=n_past, ctx=n_ctx))

        self._is_generating_now = bool(is_proc)
        if is_proc:
            self.touch_model_activity()
            self.set_tray_state("generating")
            if phase == "prompt":
                self.remote_tool_active = False
                pct = info["prompt_pct"]
                self.lbl_tel_phase.setText(self.t("tel_reading"))
                self.lbl_prompt_read.setText(self.t("prompt_read_prefix").format(val=pct))
                self.lbl_token_counter.setText(self.t("tokens_prefix").format(val=0))
                self.bar_prompt_activity.setValue(pct)
                if pp_speed > 0:
                    self.lbl_tel_speed.setText(self.t("speed_pp").format(val=f"{pp_speed:.1f}"))
            else:
                self.lbl_prompt_read.setText(self.t("prompt_read_prefix").format(val=100))
                self.bar_prompt_activity.setValue(100)
                if is_tool:
                    self.lbl_tel_phase.setText(self.t("tel_tool"))
                else:
                    self.lbl_tel_phase.setText(self.t("tel_gen"))
                    self.lbl_token_counter.setText(self.t("tokens_prefix").format(val=tokens_gen))
                if tg_speed > 0:
                    self.lbl_tel_speed.setText(self.t("speed_tg").format(val=f"{tg_speed:.1f}"))
        else:
            self.remote_tool_active = False
            self.set_tray_state("active")
            self.lbl_tel_phase.setText(self.t("tel_done"))
            if tg_speed > 0:
                self.lbl_tel_speed.setText(self.t("speed_prefix").format(val=f"{tg_speed:.1f}"))

    def on_process_stopped(self, code):
        if hasattr(self, "load_tracker_timer"):
            self.load_tracker_timer.stop()
        self._is_model_loading = False
        self.btn_drop_cache.setEnabled(True)
        if self.load_progress_bar.value() < 100 and code != 0:
            self.lbl_load_stage.setText(f"Hata Kodu: {code} (Sunucu Loglarına Bakın)")
            self.set_status_badge("error", self.t("srv_error"))
            self.set_tray_state("stopped")
        if self._chat_dialog:
            self._chat_dialog.update_model_header()
        self._refresh_model_action_ui()


class MainRunner:
    def __init__(self):
        self.app = QApplication(sys.argv)
        self.app.setApplicationName("Linux Tray AI")
        self.app.setApplicationDisplayName("Linux Tray AI")
        self.app.setDesktopFileName("linux-tray-ai")
        self.app.setQuitOnLastWindowClosed(False)
        if os.path.exists(ICON_PATH):
            self.app.setWindowIcon(QIcon(ICON_PATH))

        cli_cmd = self._parse_cli_trigger()

        # Tek Örnek (Single Instance) Koruması + CLI Kısayol İletimi
        if self._notify_existing_instance(cli_cmd):
            sys.exit(0)

        self.local_server = QLocalServer(self.app)
        QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
        if self.local_server.listen(SINGLE_INSTANCE_KEY):
            self.local_server.newConnection.connect(self._on_second_instance_message)

        global tray_ref
        self.tray = QSystemTrayIcon(get_tray_icon("ready"), self.app)
        tray_ref = self.tray
        self.tray.setToolTip("Linux Tray AI — LLM Server")

        self.window = TrayAIApp(self)

        self.menu = QMenu()
        self.menu.aboutToShow.connect(self._rebuild_tray_menu)
        self._rebuild_tray_menu()

        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.on_tray_clicked)
        self._tray_show_retries = 0
        self._ensure_tray_visible()

        # X11 Global Hotkey Listener (Ctrl+Alt+A -> Quick Text Assist)
        self.hotkey_listener = None
        if self.window.cfg.get("global_hotkey_enabled", True):
            self.apply_global_hotkey_setting(True)

        if cli_cmd == "QUICK_ASSIST":
            QTimer.singleShot(250, self.window.open_quick_assist)
        elif cli_cmd == "CHAT":
            QTimer.singleShot(250, self.window.open_chat_tester)
        elif cli_cmd == "VOICE":
            QTimer.singleShot(250, self.window.open_voice_assistant)

    def _ensure_tray_visible(self):
        """
        Ensures the system tray icon appears reliably at desktop boot/autostart
        even when Linux Tray AI launches slightly before the desktop panel finishes initializing.
        """
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
            return
        self.tray.show()
        if self._tray_show_retries < 15:
            self._tray_show_retries += 1
            QTimer.singleShot(2000, self._ensure_tray_visible)

    def _parse_cli_trigger(self) -> str:
        args = set(sys.argv[1:])
        if "--quick-assist" in args:
            return "QUICK_ASSIST"
        if "--chat" in args:
            return "CHAT"
        if "--voice" in args:
            return "VOICE"
        return "SHOW"

    def apply_global_hotkey_setting(self, enabled: bool):
        if enabled:
            if self.hotkey_listener is None or not self.hotkey_listener.isRunning():
                self.hotkey_listener = X11GlobalHotkeyListener(key_name="a")
                self.hotkey_listener.triggered.connect(self.window.open_quick_assist)
                self.hotkey_listener.start()
        else:
            if self.hotkey_listener and self.hotkey_listener.isRunning():
                self.hotkey_listener.stop()
                self.hotkey_listener = None

    def _rebuild_tray_menu(self):
        self.menu.clear()

        is_running = self.window.server_mgr.is_running()
        active_name = self.window._get_running_model_name() if is_running else None
        status_title = f"Aktif: {active_name[:34]}" if active_name else "Durum: Model Yüklü Değil"
        act_status = QAction(svg_icon("cpu", "#9ece6a" if is_running else "#565f89", 15), status_title, self.menu)
        act_status.setEnabled(False)
        self.menu.addAction(act_status)
        self.menu.addSeparator()

        act_chat = QAction(svg_icon("chat", "#7dcfff", 15), "Hızlı Sohbeti Aç", self.menu)
        act_chat.triggered.connect(self.window.open_chat_tester)
        self.menu.addAction(act_chat)

        act_qa = QAction(svg_icon("sparkles", "#e0af68", 15), "Hızlı Metin Asistanı (Ctrl+Alt+A)", self.menu)
        act_qa.triggered.connect(self.window.open_quick_assist)
        self.menu.addAction(act_qa)

        act_voice = QAction(svg_icon("mic", "#bb9af7", 15), "Sesli Asistan (Whisper + Piper)", self.menu)
        act_voice.triggered.connect(self.window.open_voice_assistant)
        self.menu.addAction(act_voice)

        # Hızlı Model Yükle alt menüsü (Favoriler en üstte)
        sub_models = QMenu("Hızlı Model Yükle", self.menu)
        sub_models.setIcon(svg_icon("layers", "#7aa2f7", 15))
        models = self.window.get_gateway_models_list()
        fav_set = set(self.window.cfg.get("favorite_models", []))
        models.sort(key=lambda m: (0 if m["path"] in fav_set else 1, m["filename"].lower()))

        if models:
            for m in models[:10]:
                m_path = m["path"]
                is_fav = m_path in fav_set
                disp = strip_shard_suffix(m["filename"])
                if disp.lower().endswith(".gguf"):
                    disp = disp[:-5]
                if len(disp) > 38:
                    disp = disp[:35] + "..."
                ico = svg_icon("star-filled", "#e0af68", 14) if is_fav else svg_icon("rocket", "#73daca", 14)
                act_m = QAction(ico, f"{disp} ({m.get('size_gb', 0)} GB)", sub_models)
                act_m.triggered.connect(lambda _, p=m_path: self._quick_load_from_tray(p))
                sub_models.addAction(act_m)
        else:
            empty_act = QAction("Kayıtlı model bulunamadı", sub_models)
            empty_act.setEnabled(False)
            sub_models.addAction(empty_act)
        self.menu.addMenu(sub_models)

        if is_running:
            act_unload = QAction(svg_icon("stop-circle", "#f7768e", 15), "Modeli Boşalt (VRAM Temizle)", self.menu)
            act_unload.triggered.connect(self.window.unload_current_model)
            self.menu.addAction(act_unload)

        self.menu.addSeparator()

        self.act_toggle = QAction(svg_icon("eye", "#7aa2f7", 15), self.window.t("tray_toggle"), self.menu)
        self.act_toggle.triggered.connect(self.toggle_popup)
        self.act_settings = QAction(svg_icon("settings", "#bb9af7", 15), self.window.t("tray_settings"), self.menu)
        self.act_settings.triggered.connect(self.open_settings)
        self.act_exit = QAction(svg_icon("power", "#f7768e", 15), self.window.t("tray_exit"), self.menu)
        self.act_exit.triggered.connect(self.exit_app)

        self.menu.addAction(self.act_toggle)
        self.menu.addAction(self.act_settings)
        self.menu.addSeparator()
        self.menu.addAction(self.act_exit)

    def _quick_load_from_tray(self, model_path):
        if os.path.exists(model_path):
            self.window.select_and_apply_model(model_path)
            self.window.load_selected_model()

    def _notify_existing_instance(self, cmd="SHOW"):
        sock = QLocalSocket()
        sock.connectToServer(SINGLE_INSTANCE_KEY)
        if sock.waitForConnected(250):
            sock.write(cmd.encode("utf-8"))
            sock.flush()
            sock.waitForBytesWritten(250)
            sock.disconnectFromServer()
            return True
        return False

    def _on_second_instance_message(self):
        conn = self.local_server.nextPendingConnection()
        cmd = "SHOW"
        if conn:
            conn.waitForReadyRead(200)
            raw = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip()
            if raw:
                cmd = raw
            conn.disconnectFromServer()
            conn.deleteLater()
        if cmd == "QUICK_ASSIST":
            self.window.open_quick_assist()
        elif cmd == "CHAT":
            self.window.open_chat_tester()
        elif cmd == "VOICE":
            self.window.open_voice_assistant()
        else:
            self.show_popup()

    def refresh_menu_labels(self):
        if hasattr(self, "menu"):
            self._rebuild_tray_menu()

    def open_settings(self):
        if not self.window.isVisible():
            self.show_popup()
        self.window.view_stack.setCurrentIndex(1)

    def show_popup(self):
        cursor_pos = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor_pos) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()

        win_w = self.window.width()
        win_h = min(self.window.height(), geo.height() - 20)
        self.window.resize(win_w, win_h)

        target_x = cursor_pos.x() - (win_w // 2)
        x = max(geo.left() + 10, min(target_x, geo.right() - win_w - 10))

        if cursor_pos.y() < geo.center().y():
            y = max(geo.top() + 10, min(cursor_pos.y() + 25, geo.bottom() - win_h - 10))
        else:
            y = max(geo.top() + 10, min(cursor_pos.y() - win_h - 25, geo.bottom() - win_h - 10))

        self.window.move(x, y)
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def toggle_popup(self):
        if self.window.isVisible():
            self.window.hide()
        else:
            self.show_popup()

    def on_tray_clicked(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_popup()

    def restart_application(self):
        """Cleanly shuts down current instance and spawns the updated binary/script."""
        launch_cmd = [self.window._get_launch_exec()] if hasattr(self.window, "_get_launch_exec") else [sys.executable] + sys.argv
        if hasattr(self.window, "save_model_full_config"):
            self.window.save_model_full_config()
        if getattr(self.window, "_chat_dialog", None):
            self.window._chat_dialog.close()
        if getattr(self.window, "_voice_dialog", None):
            self.window._voice_dialog.close()
        if getattr(self.window, "_quick_assist_dialog", None):
            self.window._quick_assist_dialog.close()
        if getattr(self, "hotkey_listener", None):
            self.hotkey_listener.stop()
        self.window.poller.stop()
        if getattr(self.window, "api_gateway", None):
            self.window.api_gateway.stop()
        if self.window.server_mgr.is_running():
            self.window.server_mgr.stop_model()
        if getattr(self, "local_server", None):
            self.local_server.close()
            QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
        try:
            subprocess.Popen(launch_cmd, env=get_clean_host_env(), start_new_session=True)
        except Exception:
            pass
        self.app.quit()

    def exit_app(self):
        if hasattr(self.window, "save_model_full_config"):
            self.window.save_model_full_config()
        if getattr(self.window, "_chat_dialog", None):
            self.window._chat_dialog.close()
        if getattr(self.window, "_voice_dialog", None):
            self.window._voice_dialog.close()
        if getattr(self.window, "_quick_assist_dialog", None):
            self.window._quick_assist_dialog.close()
        if getattr(self, "hotkey_listener", None):
            self.hotkey_listener.stop()
        self.window.poller.stop()
        if getattr(self.window, "api_gateway", None):
            self.window.api_gateway.stop()
        if self.window.server_mgr.is_running():
            self.window.server_mgr.stop_model()
        if getattr(self, "local_server", None):
            self.local_server.close()
            QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
        self.app.quit()

    def run(self):
        sys.exit(self.app.exec())


if __name__ == "__main__":
    if any(a in ("--version", "-v") for a in sys.argv[1:]):
        from core.version import APP_NAME, APP_VERSION
        print(f"{APP_NAME} v{APP_VERSION}")
        sys.exit(0)
    if any(a in ("--help", "-h") for a in sys.argv[1:]):
        print(
            "Linux Tray AI — Local GGUF LLM Server & Assistant\n"
            "Usage: linux-tray-ai [--quick-assist | --chat | --voice | --version | --help]"
        )
        sys.exit(0)
    runner = MainRunner()
    runner.run()
