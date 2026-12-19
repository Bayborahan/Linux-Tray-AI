import os
import requests
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QCheckBox, QPlainTextEdit, QFrame, QMessageBox, QApplication, QComboBox
)
from core.whisper_manager import AudioRecorder, TranscribeWorker, WhisperDownloadWorker, WHISPER_MODELS_DIR
from core.tts_manager import PiperDownloadWorker, TTSWorker, is_piper_ready, PIPER_VOICE_CATALOG
from ui.styles import DARK_STYLE
from ui.icons import set_btn_icon, svg_icon, svg_label


class VoiceLLMWorker(QThread):
    response_ready = pyqtSignal(str)
    error_occurred = pyqtSignal(str)

    def __init__(self, gateway_port, prompt):
        super().__init__()
        self.gateway_port = gateway_port
        self.prompt = prompt

    def run(self):
        url = f"http://127.0.0.1:{self.gateway_port}/v1/chat/completions"
        try:
            r = requests.post(
                url,
                json={"messages": [{"role": "user", "content": self.prompt}], "stream": False},
                timeout=120
            )
            if r.status_code == 200:
                ans = r.json().get("choices", [{}])[0].get("message", {}).get("content", "")
                self.response_ready.emit(ans)
            else:
                self.error_occurred.emit(f"Hata: {r.status_code} - {r.text[:250]}")
        except Exception as e:
            self.error_occurred.emit(f"Bağlantı Hatası: {e}")


class VoiceAssistantDialog(QDialog):
    def __init__(self, parent, engines_dir, gateway_port):
        super().__init__(parent)
        self.engines_dir = engines_dir
        self.gateway_port = gateway_port
        self.setWindowTitle("Linux Tray AI — Yerel Whisper Sesli Asistan")
        self.resize(520, 580)
        self.setStyleSheet(DARK_STYLE)

        self.recorder = AudioRecorder()
        self.model_path = os.path.join(WHISPER_MODELS_DIR, "ggml-base.bin")
        self.llm_worker = None
        self.trans_worker = None
        self.dl_worker = None
        self.tts_worker = None
        self.piper_dl_worker = None

        l = QVBoxLayout(self)
        l.setSpacing(10)

        top_frame = QFrame()
        top_frame.setStyleSheet("background: #1f2335; border: 1px solid #3b4261; border-radius: 8px; padding: 8px;")
        v_top = QVBoxLayout(top_frame)
        self.lbl_model_status = QLabel()
        self.lbl_model_status.setStyleSheet("font-size: 12px; color: #7dcfff;")
        v_top.addWidget(self.lbl_model_status)

        self.btn_dl_model = QPushButton("Whisper Modelini İndir (~140 MB)")
        set_btn_icon(self.btn_dl_model, "download", "#15161e", 15)
        self.btn_dl_model.setStyleSheet("background: #7aa2f7; color: #15161e; font-weight: bold;")
        self.btn_dl_model.clicked.connect(self.download_whisper_model)
        v_top.addWidget(self.btn_dl_model)
        l.addWidget(top_frame)

        mid_frame = QFrame()
        mid_frame.setStyleSheet("background: #16161e; border: 1px solid #292e42; border-radius: 8px; padding: 12px;")
        v_mid = QVBoxLayout(mid_frame)
        v_mid.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.lbl_mic_status = QLabel("Konuşmak için butona basılı tutun")
        self.lbl_mic_status.setStyleSheet("color: #a9b1d6; font-size: 13px; font-weight: bold;")
        v_mid.addWidget(self.lbl_mic_status, alignment=Qt.AlignmentFlag.AlignCenter)

        self.btn_mic = QPushButton("BAS - KONUŞ")
        set_btn_icon(self.btn_mic, "mic", "#15161e", 18)
        self.btn_mic.setFixedSize(220, 55)
        self.btn_mic.setStyleSheet("background: #7aa2f7; color: #15161e; font-size: 15px; font-weight: bold; border-radius: 27px;")
        self.btn_mic.pressed.connect(self.start_talking)
        self.btn_mic.released.connect(self.stop_talking)
        v_mid.addWidget(self.btn_mic, alignment=Qt.AlignmentFlag.AlignCenter)
        l.addWidget(mid_frame)

        opt_box = QHBoxLayout()
        self.chk_auto_ask = QCheckBox("Metni aktif LLM'e sor")
        self.chk_auto_ask.setChecked(True)
        self.chk_copy_clip = QCheckBox("Panoya Kopyala")
        self.chk_copy_clip.setChecked(True)
        self.cb_voice_lang = QComboBox()
        self.cb_voice_lang.addItem(svg_icon("globe", "#7dcfff", 13), "Türkçe (TR)", "tr")
        self.cb_voice_lang.addItem(svg_icon("globe", "#7aa2f7", 13), "English (EN)", "en")
        self.cb_voice_lang.addItem(svg_icon("globe", "#bb9af7", 13), "Otomatik", "auto")
        self.cb_voice_lang.currentIndexChanged.connect(self.check_tts_state)
        opt_box.addWidget(self.chk_auto_ask)
        opt_box.addWidget(self.chk_copy_clip)
        opt_box.addStretch()
        opt_box.addWidget(self.cb_voice_lang)
        l.addLayout(opt_box)

        # Piper TTS Offline Voice Reply Bar
        tts_frame = QFrame()
        tts_frame.setStyleSheet("background: #1f2335; border: 1px solid #292e42; border-radius: 7px;")
        h_tts = QHBoxLayout(tts_frame)
        h_tts.setContentsMargins(8, 6, 8, 6)
        h_tts.setSpacing(8)
        self.chk_tts_reply = QCheckBox("Yanıtı Sesli Oku (Yerel Piper TTS)")
        self.chk_tts_reply.setIcon(svg_icon("volume", "#73daca", 14))
        self.chk_tts_reply.setChecked(False)
        self.chk_tts_reply.setStyleSheet("color: #73daca; font-weight: bold; font-size: 11px;")
        h_tts.addWidget(self.chk_tts_reply)
        h_tts.addStretch()

        self.lbl_tts_status = QLabel("")
        self.lbl_tts_status.setStyleSheet("color: #9aa5ce; font-size: 11px;")
        h_tts.addWidget(self.lbl_tts_status)

        self.btn_dl_piper = QPushButton("Piper Sesini İndir")
        set_btn_icon(self.btn_dl_piper, "download", "#15161e", 13)
        self.btn_dl_piper.setStyleSheet("background: #bb9af7; color: #15161e; font-weight: bold; font-size: 11px; padding: 3px 9px; border-radius: 5px;")
        self.btn_dl_piper.clicked.connect(self.download_piper_voice)
        h_tts.addWidget(self.btn_dl_piper)

        self.btn_stop_tts = QPushButton("Sesi Durdur")
        set_btn_icon(self.btn_stop_tts, "volume-x", "#15161e", 13)
        self.btn_stop_tts.setStyleSheet("background: #f7768e; color: #15161e; font-weight: bold; font-size: 11px; padding: 3px 9px; border-radius: 5px;")
        self.btn_stop_tts.clicked.connect(self.stop_speaking)
        self.btn_stop_tts.hide()
        h_tts.addWidget(self.btn_stop_tts)
        l.addWidget(tts_frame)

        l.addWidget(QLabel("<b>Duyulan / Transkript:</b>"))
        self.txt_transcript = QPlainTextEdit()
        self.txt_transcript.setFixedHeight(75)
        self.txt_transcript.setPlaceholderText("Konuştuğunuz cümle burada belirecek...")
        l.addWidget(self.txt_transcript)

        l.addWidget(QLabel("<b>Yapay Zeka Cevabı:</b>"))
        self.txt_response = QPlainTextEdit()
        self.txt_response.setReadOnly(True)
        self.txt_response.setStyleSheet("background: #13141c; color: #9ece6a; font-family: sans-serif;")
        l.addWidget(self.txt_response, 1)

        self.check_model_state()
        self.check_tts_state()

    def refresh_port(self, port):
        self.gateway_port = port

    def closeEvent(self, event):
        self.recorder.stop_recording()
        self.stop_speaking()
        super().closeEvent(event)

    def _selected_tts_lang(self) -> str:
        cur = self.cb_voice_lang.currentData() or "tr"
        return "en" if cur == "en" else "tr"

    def check_tts_state(self):
        lang = self._selected_tts_lang()
        label = PIPER_VOICE_CATALOG[lang]["label"]
        if is_piper_ready(lang):
            self.lbl_tts_status.setText(f"Hazır: {label}")
            self.lbl_tts_status.setStyleSheet("color: #9ece6a; font-size: 11px; font-weight: bold;")
            self.btn_dl_piper.hide()
        else:
            self.lbl_tts_status.setText(f"{label} kurulu değil")
            self.lbl_tts_status.setStyleSheet("color: #e0af68; font-size: 11px;")
            self.btn_dl_piper.show()

    def download_piper_voice(self):
        lang = self._selected_tts_lang()
        self.btn_dl_piper.setEnabled(False)
        self.lbl_tts_status.setText("Piper TTS indiriliyor...")
        self.piper_dl_worker = PiperDownloadWorker(lang=lang)
        self.piper_dl_worker.progress.connect(lambda p, m: self.lbl_tts_status.setText(f"{m} (%{p})"))
        self.piper_dl_worker.finished_ok.connect(self._on_piper_ready)
        self.piper_dl_worker.error.connect(self._on_piper_err)
        self.piper_dl_worker.start()

    def _on_piper_ready(self, _path):
        self.btn_dl_piper.setEnabled(True)
        self.chk_tts_reply.setChecked(True)
        self.check_tts_state()
        QMessageBox.information(self, "Piper TTS", "Yerel sesli yanıt motoru ve ses modeli başarıyla kuruldu!")

    def _on_piper_err(self, err):
        self.btn_dl_piper.setEnabled(True)
        self.lbl_tts_status.setText(f"Hata: {err[:55]}")
        QMessageBox.warning(self, "Piper TTS Hatası", err)

    def stop_speaking(self):
        if self.tts_worker and self.tts_worker.isRunning():
            self.tts_worker.stop_speaking()
            self.tts_worker.wait(500)
        self.btn_stop_tts.hide()

    def speak_response(self, text: str):
        if not text or not self.chk_tts_reply.isChecked():
            return
        self.stop_speaking()
        lang = self._selected_tts_lang()
        self.tts_worker = TTSWorker(text, lang=lang)
        self.tts_worker.started_speaking.connect(lambda: self.btn_stop_tts.show())
        self.tts_worker.finished_speaking.connect(lambda: self.btn_stop_tts.hide())
        self.tts_worker.error.connect(lambda e: (self.btn_stop_tts.hide(), self.lbl_tts_status.setText(e[:60])))
        self.tts_worker.start()

    def check_model_state(self):
        if os.path.exists(self.model_path):
            self.lbl_model_status.setText(f"✓ Whisper Modeli Hazır: ggml-base.bin ({round(os.path.getsize(self.model_path)/(1024*1024))} MB)")
            self.btn_dl_model.hide()
            self.btn_mic.setEnabled(True)
        else:
            self.lbl_model_status.setText("Whisper modeli bulunamadı. Lütfen modeli indirin.")
            self.btn_dl_model.show()
            self.btn_mic.setEnabled(False)

    def download_whisper_model(self):
        self.btn_dl_model.setEnabled(False)
        self.lbl_model_status.setText("Model indiriliyor...")
        self.dl_worker = WhisperDownloadWorker(self.model_path)
        self.dl_worker.progress.connect(lambda p, m: self.lbl_model_status.setText(f"{m} (%{p})"))
        self.dl_worker.finished_ok.connect(lambda: (self.check_model_state(), QMessageBox.information(self, "Whisper", "Model hazır!")))
        self.dl_worker.error.connect(lambda e: (self.lbl_model_status.setText(f"Hata: {e}"), self.btn_dl_model.setEnabled(True)))
        self.dl_worker.start()

    def start_talking(self):
        try:
            self.recorder.start_recording()
            self.btn_mic.setText("DİNLİYOR...")
            set_btn_icon(self.btn_mic, "mic", "#15161e", 18)
            self.btn_mic.setStyleSheet("background: #f7768e; color: #15161e; font-size: 15px; font-weight: bold; border-radius: 27px;")
            self.lbl_mic_status.setText("Dinleniyor... Bıraktığınızda çözümlenecek.")
        except Exception as e:
            QMessageBox.warning(self, "Ses Hatası", str(e))

    def stop_talking(self):
        self.recorder.stop_recording()
        self.btn_mic.setText("ÇÖZÜMLENİYOR...")
        set_btn_icon(self.btn_mic, "refresh", "#15161e", 16)
        self.btn_mic.setStyleSheet("background: #e0af68; color: #15161e; font-size: 14px; font-weight: bold; border-radius: 27px;")
        self.lbl_mic_status.setText("Whisper sesi metne dönüştürüyor...")

        lang = self.cb_voice_lang.currentData() or "tr"
        self.trans_worker = TranscribeWorker(self.engines_dir, self.model_path, lang=lang)
        self.trans_worker.finished_text.connect(self.on_transcribed)
        self.trans_worker.error.connect(self.on_transcribe_error)
        self.trans_worker.start()

    def on_transcribed(self, text):
        self.btn_mic.setText("BAS - KONUŞ")
        set_btn_icon(self.btn_mic, "mic", "#15161e", 18)
        self.btn_mic.setStyleSheet("background: #7aa2f7; color: #15161e; font-size: 15px; font-weight: bold; border-radius: 27px;")
        self.lbl_mic_status.setText("Tamamlandı!")
        self.txt_transcript.setPlainText(text)

        if self.chk_copy_clip.isChecked() and text:
            QApplication.clipboard().setText(text)

        if self.chk_auto_ask.isChecked() and text:
            self.ask_llm(text)

    def on_transcribe_error(self, err):
        self.btn_mic.setText("BAS - KONUŞ")
        set_btn_icon(self.btn_mic, "mic", "#15161e", 18)
        self.btn_mic.setStyleSheet("background: #7aa2f7; color: #15161e; font-size: 15px; font-weight: bold; border-radius: 27px;")
        self.lbl_mic_status.setText(f"! {err}")

    def ask_llm(self, prompt):
        self.txt_response.setPlainText("Aktif yapay zeka modeline soruluyor...")
        self.llm_worker = VoiceLLMWorker(self.gateway_port, prompt)
        self.llm_worker.response_ready.connect(self._on_llm_response)
        self.llm_worker.error_occurred.connect(self.txt_response.setPlainText)
        self.llm_worker.start()

    def _on_llm_response(self, ans):
        self.txt_response.setPlainText(ans)
        if self.chk_tts_reply.isChecked():
            self.speak_response(ans)
