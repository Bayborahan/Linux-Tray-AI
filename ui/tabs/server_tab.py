import socket
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSpinBox, QCheckBox, QLineEdit, QGroupBox, QPlainTextEdit, QApplication
)
from ui.icons import svg_icon, set_btn_icon


class ServerTabMixin:
    def init_tab_server(self):
        tab = QWidget()
        l = QVBoxLayout(tab)
        l.setSpacing(8)

        self.grp_srv_mgmt = QGroupBox()
        h_srv = QHBoxLayout(self.grp_srv_mgmt)
        self.lbl_srv_state = QLabel()
        self.btn_srv_toggle = QPushButton()
        self.btn_srv_toggle.setObjectName("stopBtn")
        set_btn_icon(self.btn_srv_toggle, "power", "#f7768e", 15)
        self.btn_srv_toggle.clicked.connect(self.toggle_server_service)
        h_srv.addWidget(self.lbl_srv_state)
        h_srv.addStretch()
        h_srv.addWidget(self.btn_srv_toggle)
        l.addWidget(self.grp_srv_mgmt)

        self.grp_srv_net = QGroupBox()
        v_net = QVBoxLayout(self.grp_srv_net)

        h_port = QHBoxLayout()
        self.lbl_port_title = QLabel()
        self.spin_port = QSpinBox()
        self.spin_port.setRange(1024, 65534)
        self.spin_port.setValue(int(self.cfg.get("port", 8080)))
        self.spin_port.valueChanged.connect(self._on_network_setting_changed)
        h_port.addWidget(self.lbl_port_title)
        h_port.addWidget(self.spin_port)

        self.btn_copy_url = QPushButton()
        set_btn_icon(self.btn_copy_url, "copy", "#7dcfff", 14)
        self.btn_copy_url.clicked.connect(self.copy_endpoint_url)
        h_port.addStretch()
        h_port.addWidget(self.btn_copy_url)
        v_net.addLayout(h_port)

        self.chk_lan = QCheckBox()
        self.chk_lan.setChecked(bool(self.cfg.get("lan_enabled", True)))
        self.chk_lan.toggled.connect(self._on_network_setting_changed)
        v_net.addWidget(self.chk_lan)

        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            self.local_ip = s.getsockname()[0]
            s.close()
        except Exception:
            self.local_ip = "127.0.0.1"

        self.lbl_ip = QLabel()
        self.lbl_ip.setWordWrap(True)
        self.lbl_ip.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_ip.setStyleSheet("color: #73daca; font-size: 12px; padding: 8px; background: #1f2335; border-radius: 6px;")
        v_net.addWidget(self.lbl_ip)

        self.chk_cors = QCheckBox()
        self.chk_cors.setChecked(True)
        v_net.addWidget(self.chk_cors)

        self.chk_tools = QCheckBox()
        self.chk_tools.setChecked(True)
        v_net.addWidget(self.chk_tools)
        l.addWidget(self.grp_srv_net)

        self.grp_srv_logs = QGroupBox()
        v_log = QVBoxLayout(self.grp_srv_logs)
        v_log.setSpacing(6)

        h_log_tools = QHBoxLayout()
        h_log_tools.setSpacing(6)

        self.input_log_filter = QLineEdit()
        self.input_log_filter.setPlaceholderText("Loglarda ara / filtrele (örn: vulkan, error, slot, tokens)...")
        self.input_log_filter.setClearButtonEnabled(True)
        self.input_log_filter.setFixedHeight(28)
        self.input_log_filter.textChanged.connect(self.filter_server_logs)

        self.chk_log_autoscroll = QCheckBox("Otomatik Kaydır")
        self.chk_log_autoscroll.setChecked(True)
        self.chk_log_autoscroll.setStyleSheet("font-size: 11px; color: #a9b1d6;")

        btn_copy_style = """
            QPushButton {
                background: transparent;
                border: none;
                color: #a9b1d6;
                font-size: 15px;
                border-radius: 6px;
                padding: 2px;
            }
            QPushButton:hover {
                background: rgba(122, 162, 247, 0.15);
                color: #7dcfff;
            }
        """
        btn_clear_style = """
            QPushButton {
                background: transparent;
                border: none;
                color: #a9b1d6;
                font-size: 15px;
                border-radius: 6px;
                padding: 2px;
            }
            QPushButton:hover {
                background: rgba(247, 118, 142, 0.18);
                color: #f7768e;
            }
        """

        self.btn_copy_logs = QPushButton()
        self.btn_copy_logs.setFixedSize(28, 28)
        self.btn_copy_logs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_logs.setToolTip("Tüm logları panoya kopyala")
        set_btn_icon(self.btn_copy_logs, "copy", "#7dcfff", 15)
        self.btn_copy_logs.setStyleSheet(btn_copy_style)
        self.btn_copy_logs.clicked.connect(self.copy_all_logs)

        self.btn_clear_logs = QPushButton()
        self.btn_clear_logs.setFixedSize(28, 28)
        self.btn_clear_logs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_logs.setToolTip("Log ekranını temizle")
        set_btn_icon(self.btn_clear_logs, "eraser", "#f7768e", 15)
        self.btn_clear_logs.setStyleSheet(btn_clear_style)
        self.btn_clear_logs.clicked.connect(self.clear_server_logs)

        h_log_tools.addWidget(self.input_log_filter, 1)
        h_log_tools.addWidget(self.chk_log_autoscroll)
        h_log_tools.addWidget(self.btn_copy_logs)
        h_log_tools.addWidget(self.btn_clear_logs)
        v_log.addLayout(h_log_tools)

        self.txt_logs = QPlainTextEdit()
        self.txt_logs.setReadOnly(True)
        self.txt_logs.setStyleSheet("""
            QPlainTextEdit {
                background: #13141c;
                color: #9ece6a;
                font-family: 'Ubuntu Mono', 'Courier New', monospace;
                font-size: 11px;
                border: 1px solid #292e42;
                border-radius: 6px;
                padding: 4px;
            }
        """)
        v_log.addWidget(self.txt_logs, 1)
        l.addWidget(self.grp_srv_logs, 1)

        self._gw_restart_timer = QTimer(self)
        self._gw_restart_timer.setSingleShot(True)
        self._gw_restart_timer.setInterval(500)
        self._gw_restart_timer.timeout.connect(self.restart_api_gateway)

        self.tabs.addTab(tab, svg_icon("server", "#7aa2f7", 14), "Sunucu")

    def copy_endpoint_url(self):
        # Dış istemcilere açık olan Gateway portunu kopyala (upstream_port değil!)
        user_port = self.spin_port.value()
        ip = self.local_ip if self.chk_lan.isChecked() else "127.0.0.1"
        url = f"http://{ip}:{user_port}/v1"
        QApplication.clipboard().setText(url)
        self.set_status_badge("ready" if self.server_mgr.is_running() else "waiting", f"Kopyalandı: {url}")
        QTimer.singleShot(2000, lambda: self.set_status_badge(
            "ready" if self.server_mgr.is_running() else ("waiting" if self.server_service_enabled else "stopped"),
            self.t("srv_ready") if self.server_mgr.is_running() else (self.t("srv_wait_model") if self.server_service_enabled else self.t("srv_stopped"))
        ))

    def _on_network_setting_changed(self):
        self.update_endpoint_display()
        if hasattr(self, "_gw_restart_timer") and hasattr(self, "api_gateway"):
            self._gw_restart_timer.start()

    def update_endpoint_display(self):
        user_port = self.spin_port.value()
        self.upstream_port = user_port + 1
        self.cfg["port"] = user_port
        self.cfg["lan_enabled"] = self.chk_lan.isChecked()
        self.save_app_config()

        if hasattr(self, "poller"):
            self.poller.set_port(self.upstream_port)
        if getattr(self, "_chat_dialog", None):
            self._chat_dialog.refresh_port(self.upstream_port)
        if getattr(self, "_voice_dialog", None):
            self._voice_dialog.refresh_port(user_port)
        if getattr(self, "_quick_assist_dialog", None):
            self._quick_assist_dialog.refresh_port(user_port)

        if self.chk_lan.isChecked():
            self.lbl_ip.setText(
                f"<b>LAN Endpoint:</b> http://{self.local_ip}:{user_port}/v1<br>"
                f"<b>Localhost:</b> http://127.0.0.1:{user_port}/v1"
            )
        else:
            self.lbl_ip.setText(f"<b>Localhost Only:</b> http://127.0.0.1:{user_port}/v1")

    def toggle_server_service(self):
        if self.server_service_enabled:
            self.server_service_enabled = False
            if self.server_mgr.is_running():
                self.unload_current_model()
            self.lbl_srv_state.setText(self.t("srv_state_off"))
            self.btn_srv_toggle.setText(self.t("btn_srv_start"))
            self.set_status_badge("stopped", self.t("srv_stopped"))
            self.set_tray_state("stopped")
        else:
            self.server_service_enabled = True
            self.lbl_srv_state.setText(self.t("srv_state_on"))
            self.btn_srv_toggle.setText(self.t("btn_srv_stop"))
            self.set_status_badge("waiting", self.t("srv_wait_model"))
            self.set_tray_state("ready")
        self._refresh_model_action_ui()

    def clear_server_logs(self):
        if hasattr(self, "_raw_log_lines"):
            self._raw_log_lines.clear()
        self.txt_logs.clear()

    def copy_all_logs(self):
        text = self.txt_logs.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self.set_status_badge("ready" if self.server_mgr.is_running() else "waiting", "Loglar Kopyalandı!")
            QTimer.singleShot(2000, lambda: self.set_status_badge(
                "ready" if self.server_mgr.is_running() else "waiting",
                self.t("srv_ready") if self.server_mgr.is_running() else self.t("srv_wait_model")
            ))

    def filter_server_logs(self):
        if not hasattr(self, "_raw_log_lines"):
            return
        query = self.input_log_filter.text().strip().lower()
        self.txt_logs.clear()
        if not query:
            self.txt_logs.setPlainText("\n".join(self._raw_log_lines))
        else:
            matched = [line for line in self._raw_log_lines if query in line.lower()]
            self.txt_logs.setPlainText("\n".join(matched))

        if self.chk_log_autoscroll.isChecked():
            self.txt_logs.verticalScrollBar().setValue(self.txt_logs.verticalScrollBar().maximum())

    def on_server_log(self, line):
        if not hasattr(self, "_raw_log_lines"):
            self._raw_log_lines = []
        self._raw_log_lines.append(line)
        if len(self._raw_log_lines) > 3000:
            self._raw_log_lines.pop(0)

        query = self.input_log_filter.text().strip().lower() if hasattr(self, "input_log_filter") else ""
        if not query or query in line.lower():
            self.txt_logs.appendPlainText(line)
            if hasattr(self, "chk_log_autoscroll") and self.chk_log_autoscroll.isChecked():
                self.txt_logs.verticalScrollBar().setValue(self.txt_logs.verticalScrollBar().maximum())
