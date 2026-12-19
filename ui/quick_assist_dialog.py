import json
import time
import requests
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt6.QtGui import QClipboard, QCursor, QGuiApplication
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QPlainTextEdit, QLineEdit, QFrame, QApplication
)
from ui.styles import DARK_STYLE
from ui.icons import set_btn_icon, svg_label


class QuickAssistStreamWorker(QThread):
    chunk_received = pyqtSignal(str)
    finished_ok = pyqtSignal(float, float, int)
    error_occurred = pyqtSignal(str)

    def __init__(self, gateway_port: int, model_id: str, messages: list):
        super().__init__()
        self.gateway_port = gateway_port
        self.model_id = model_id or ""
        self.messages = list(messages)
        self._aborted = False
        self._resp = None

    def abort(self):
        self._aborted = True
        try:
            if self._resp:
                self._resp.close()
        except Exception:
            pass

    def run(self):
        url = f"http://127.0.0.1:{self.gateway_port}/v1/chat/completions"
        payload = {
            "model": self.model_id,
            "messages": self.messages,
            "stream": True,
            "temperature": 0.4,
            "top_p": 0.9,
        }
        start_t = time.time()
        first_t = None
        tokens = 0
        in_think = False

        try:
            self._resp = requests.post(url, json=payload, stream=True, timeout=180)
            if self._resp.status_code != 200:
                if not self._aborted:
                    self.error_occurred.emit(f"HTTP {self._resp.status_code}: {self._resp.text[:200]}")
                return

            for line in self._resp.iter_lines():
                if self._aborted:
                    break
                if not line:
                    continue
                s = line.decode("utf-8", errors="replace").strip()
                if not s.startswith("data: "):
                    continue
                data_s = s[6:]
                if data_s == "[DONE]":
                    break
                try:
                    obj = json.loads(data_s)
                    delta = obj.get("choices", [{}])[0].get("delta", {})
                    content = delta.get("content", "")
                    if not content:
                        continue
                    if first_t is None:
                        first_t = time.time()
                    tokens += 1
                    if "<think>" in content:
                        in_think = True
                        content = content.replace("<think>", "")
                    if "</think>" in content:
                        in_think = False
                        parts = content.split("</think>", 1)
                        content = parts[1] if len(parts) > 1 else ""
                    if not in_think and content and not self._aborted:
                        self.chunk_received.emit(content)
                except Exception:
                    pass

            end_t = time.time()
            ttft = (first_t - start_t) if first_t else 0.0
            dur = max(0.01, end_t - (first_t or start_t))
            speed = (tokens / dur) if tokens > 0 else 0.0
            if not self._aborted:
                self.finished_ok.emit(ttft, speed, tokens)
        except Exception as e:
            if not self._aborted:
                self.error_occurred.emit(str(e))
        finally:
            try:
                if self._resp:
                    self._resp.close()
            except Exception:
                pass


class QuickAssistDialog(QDialog):
    """
    Spotlight-style floating desktop assistant for selected/clipboard text:
    Summarize, Translate (TR/EN), Explain Code, Fix/Improve, or Custom Instruction.
    """

    def __init__(self, parent, gateway_port: int, active_model_func):
        super().__init__(parent)
        self.gateway_port = gateway_port
        self.active_model_func = active_model_func
        self.worker = None
        self._response_buf = ""

        self.setWindowTitle("Linux Tray AI — Hızlı Metin Asistanı")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.resize(580, 500)
        self.setStyleSheet(DARK_STYLE)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Header
        h_top = QHBoxLayout()
        h_top.setSpacing(6)
        h_top.addWidget(svg_label("sparkles", "#bb9af7", 16))
        lbl_h = QLabel("<b>Hızlı Metin Asistanı</b> <span style='color:#565f89; font-size:11px;'>(Seçili Metin / Pano)</span>")
        lbl_h.setStyleSheet("color: #c0caf5; font-size: 13px;")
        h_top.addWidget(lbl_h)
        h_top.addStretch()

        self.lbl_model = QLabel()
        self.lbl_model.setStyleSheet("color: #7dcfff; font-size: 11px; font-weight: bold;")
        h_top.addWidget(self.lbl_model)

        btn_grab = QPushButton("Panodan Al")
        set_btn_icon(btn_grab, "clipboard", "#7aa2f7", 13)
        btn_grab.setFixedHeight(26)
        btn_grab.setStyleSheet("background: #24283b; border: 1px solid #414868; font-size: 11px; padding: 2px 8px;")
        btn_grab.clicked.connect(self.capture_selection_or_clipboard)
        h_top.addWidget(btn_grab)
        layout.addLayout(h_top)

        # Source text box
        self.txt_source = QPlainTextEdit()
        self.txt_source.setFixedHeight(105)
        self.txt_source.setPlaceholderText("Seçili metin otomatik buraya alınır; dilerseniz doğrudan metin veya kod yapıştırın...")
        self.txt_source.setStyleSheet(
            "background: #16161e; border: 1px solid #3b4261; border-radius: 6px; padding: 6px; color: #c0caf5; font-size: 12px;"
        )
        layout.addWidget(self.txt_source)

        # Quick action buttons
        act_row = QHBoxLayout()
        act_row.setSpacing(5)
        actions = [
            ("Özetle", "file-text", "#7dcfff", "Aşağıdaki metni maddeler halinde, kısa ve net Türkçe olarak özetle:"),
            ("Türkçeye Çevir", "languages", "#9ece6a", "Aşağıdaki metni doğal, akıcı ve doğru bir Türkçeye çevir:"),
            ("İngilizceye Çevir", "globe", "#7aa2f7", "Translate the following text into clear, natural English:"),
            ("Kodu Açıkla", "code", "#bb9af7", "Aşağıdaki kodu Türkçe olarak anlaşılır biçimde açıkla ve varsa hatalarını belirt:"),
            ("Düzelt / İyileştir", "sparkles", "#e0af68", "Aşağıdaki metni dilbilgisi, akıcılık ve netlik açısından düzeltip iyileştir:"),
        ]
        self._action_buttons = []
        for label, icon_name, color, prompt in actions:
            btn = QPushButton(label)
            set_btn_icon(btn, icon_name, color, 13)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton { background: #1f2335; border: 1px solid #3b4261; border-radius: 5px; "
                "padding: 5px 8px; font-size: 11px; color: #c0caf5; } "
                "QPushButton:hover { background: #292e42; border-color: #7aa2f7; }"
            )
            btn.clicked.connect(lambda _, p=prompt: self.run_assist(p))
            act_row.addWidget(btn)
            self._action_buttons.append(btn)
        layout.addLayout(act_row)

        # Custom prompt row
        custom_row = QHBoxLayout()
        custom_row.setSpacing(6)
        self.input_custom = QLineEdit()
        self.input_custom.setPlaceholderText("Özel talimat yazın (örn: 'Bunu resmi bir e-posta haline getir') ve Enter'a basın...")
        self.input_custom.returnPressed.connect(self.run_custom_instruction)
        custom_row.addWidget(self.input_custom, 1)

        self.btn_run_custom = QPushButton("Çalıştır")
        set_btn_icon(self.btn_run_custom, "send", "#15161e", 13)
        self.btn_run_custom.setFixedHeight(30)
        self.btn_run_custom.setStyleSheet("background: #7aa2f7; color: #15161e; font-weight: bold; font-size: 11px; padding: 0 12px;")
        self.btn_run_custom.clicked.connect(self.run_custom_instruction)
        custom_row.addWidget(self.btn_run_custom)
        layout.addLayout(custom_row)

        # Output area
        self.txt_result = QPlainTextEdit()
        self.txt_result.setReadOnly(True)
        self.txt_result.setPlaceholderText("Yerel modelin yanıtı burada akacak...")
        self.txt_result.setStyleSheet(
            "background: #13141c; border: 1px solid #292e42; border-radius: 6px; padding: 8px; color: #c0caf5; font-size: 13px;"
        )
        layout.addWidget(self.txt_result, 1)

        # Bottom bar
        bot_row = QHBoxLayout()
        self.lbl_status = QLabel("Hazır")
        self.lbl_status.setStyleSheet("color: #73daca; font-size: 11px; font-weight: bold;")
        bot_row.addWidget(self.lbl_status)
        bot_row.addStretch()

        self.btn_stop = QPushButton("Durdur")
        set_btn_icon(self.btn_stop, "stop", "#15161e", 13)
        self.btn_stop.setStyleSheet("background: #f7768e; color: #15161e; font-weight: bold; font-size: 11px; padding: 4px 10px;")
        self.btn_stop.clicked.connect(self.abort_stream)
        self.btn_stop.hide()
        bot_row.addWidget(self.btn_stop)

        self.btn_copy = QPushButton("Yanıtı Kopyala")
        set_btn_icon(self.btn_copy, "copy", "#c0caf5", 13)
        self.btn_copy.setStyleSheet("background: #24283b; border: 1px solid #414868; font-size: 11px; padding: 4px 10px;")
        self.btn_copy.clicked.connect(self._copy_result)
        bot_row.addWidget(self.btn_copy)

        layout.addLayout(bot_row)

    def refresh_port(self, port: int):
        self.gateway_port = port

    def capture_selection_or_clipboard(self):
        cb = QApplication.clipboard()
        text = ""
        if cb.supportsSelection():
            text = (cb.text(QClipboard.Mode.Selection) or "").strip()
        if not text:
            text = (cb.text(QClipboard.Mode.Clipboard) or "").strip()
        if text:
            self.txt_source.setPlainText(text)
        self._update_model_label()

    def _update_model_label(self):
        m = self.active_model_func()
        self.lbl_model.setText(m if m else "Model Otomatik Yüklenecek")

    def open_near_cursor(self):
        self.capture_selection_or_clipboard()
        pos = QCursor.pos()
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        x = max(geo.left() + 12, min(pos.x() - self.width() // 2, geo.right() - self.width() - 12))
        y = max(geo.top() + 12, min(pos.y() - self.height() // 3, geo.bottom() - self.height() - 12))
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self.input_custom.setFocus()

    def run_custom_instruction(self):
        inst = self.input_custom.text().strip()
        if not inst:
            inst = "Aşağıdaki metni analiz et ve yardımcı ol:"
        self.run_assist(inst)

    def run_assist(self, instruction: str):
        src = self.txt_source.toPlainText().strip()
        if not src and not self.input_custom.text().strip():
            self.lbl_status.setText("Lütfen önce bir metin seçin veya yapıştırın.")
            return

        if self.worker and self.worker.isRunning():
            self.abort_stream()

        self._response_buf = ""
        self.txt_result.clear()
        self.lbl_status.setText("Yerel model yanıtlıyor...")
        self.btn_stop.show()
        for b in self._action_buttons:
            b.setEnabled(False)
        self.btn_run_custom.setEnabled(False)

        user_content = f"{instruction}\n\n{src}" if src else instruction
        msgs = [
            {"role": "system", "content": "Sen hızlı, net ve doğru yanıt veren yerel bir masaüstü metin asistanısın."},
            {"role": "user", "content": user_content},
        ]
        m_id = self.active_model_func() or ""
        self.worker = QuickAssistStreamWorker(self.gateway_port, m_id, msgs)
        self.worker.chunk_received.connect(self._on_chunk)
        self.worker.finished_ok.connect(self._on_done)
        self.worker.error_occurred.connect(self._on_err)
        self.worker.start()

    def _on_chunk(self, chunk: str):
        self._response_buf += chunk
        self.txt_result.setPlainText(self._response_buf)
        sb = self.txt_result.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _on_done(self, ttft: float, speed: float, tokens: int):
        self.lbl_status.setText(f"TTFT: {ttft*1000:.0f} ms  •  {speed:.1f} t/s  •  {tokens} token")
        self._reset_controls()

    def _on_err(self, err: str):
        self.lbl_status.setText(f"Hata: {err[:90]}")
        self._reset_controls()

    def _reset_controls(self):
        self.btn_stop.hide()
        for b in self._action_buttons:
            b.setEnabled(True)
        self.btn_run_custom.setEnabled(True)

    def abort_stream(self):
        if self.worker:
            self.worker.abort()
            self.worker.wait(300)
            self.worker = None
        self.lbl_status.setText("Durduruldu")
        self._reset_controls()

    def _copy_result(self):
        txt = self.txt_result.toPlainText().strip()
        if not txt:
            return
        QApplication.clipboard().setText(txt)
        self.btn_copy.setText("Kopyalandı")
        set_btn_icon(self.btn_copy, "check", "#9ece6a", 13)
        QTimer.singleShot(1400, lambda: (self.btn_copy.setText("Yanıtı Kopyala"), set_btn_icon(self.btn_copy, "copy", "#c0caf5", 13)))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            if self.worker and self.worker.isRunning():
                self.abort_stream()
            else:
                self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.abort_stream()
        super().closeEvent(event)
