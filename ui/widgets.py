import os
from PyQt6.QtCore import QObject, QEvent, QThread, pyqtSignal, Qt
from PyQt6.QtWidgets import QFrame, QVBoxLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton
from core.gguf_parser import analyze_gguf_file, is_secondary_gguf_shard, parse_gguf_shard_info
from ui.icons import set_btn_icon


class NoWheelEventFilter(QObject):
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel:
            event.ignore()
            return True
        return super().eventFilter(obj, event)


class FastScannerThread(QThread):
    new_model_found = pyqtSignal(dict)
    scan_finished = pyqtSignal()

    def __init__(self, folder_path, cache_mgr):
        super().__init__()
        self.folder_path = folder_path
        self.cache_mgr = cache_mgr

    def run(self):
        if not self.folder_path or not os.path.isdir(self.folder_path):
            self.scan_finished.emit()
            return

        for root, _, files in os.walk(self.folder_path):
            for file in sorted(files):
                f_low = file.lower()
                if f_low.endswith(".gguf") and not f_low.startswith("mmproj") and "mmproj" not in f_low:
                    if is_secondary_gguf_shard(file):
                        continue
                    full_path = os.path.join(root, file)
                    mtime = os.path.getmtime(full_path)
                    cached = self.cache_mgr.get_model(full_path, mtime)
                    if cached:
                        # Bölünmüş parça sayısı veya toplam boyut değiştiyse güncelle
                        shard_now = parse_gguf_shard_info(full_path)
                        extra_c = cached.get("extra_meta", {})
                        if (
                            shard_now["total_size_gb"] != cached.get("size_gb")
                            or shard_now["found_shards"] != extra_c.get("found_shards", 1)
                        ):
                            cached["size_gb"] = shard_now["total_size_gb"]
                            extra_c["is_shard"] = shard_now["is_shard"]
                            extra_c["shard_total"] = shard_now["shard_total"]
                            extra_c["found_shards"] = shard_now["found_shards"]
                            extra_c["shard_paths"] = shard_now["shard_paths"]
                            self.cache_mgr.save_model(cached)
                        self.new_model_found.emit(cached)
                    else:
                        info = analyze_gguf_file(full_path)
                        self.cache_mgr.save_model(info)
                        self.new_model_found.emit(info)

        self.scan_finished.emit()


class DownloadItemWidget(QFrame):
    def __init__(self, task_id, filename, repo_id, parent_app, worker=None, initial_state="downloading", initial_pct=0, stats_text=""):
        super().__init__()
        self.task_id = task_id
        self.parent_app = parent_app
        self.worker = worker
        self.setStyleSheet("background: #24283b; border: 1px solid #3b4261; border-radius: 6px; padding: 6px;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        top = QHBoxLayout()
        self.lbl_title = QLabel(f"<b>{filename}</b> <span style='color:#7aa2f7; font-size:11px;'>({repo_id})</span>")
        self.lbl_title.setWordWrap(True)
        self.lbl_stats = QLabel(stats_text or "0.0 MB / ? MB")
        self.lbl_stats.setStyleSheet("color: #73daca; font-size: 11px;")
        top.addWidget(self.lbl_title, 1)
        top.addWidget(self.lbl_stats)
        layout.addLayout(top)

        self.prog = QProgressBar()
        self.prog.setRange(0, 100)
        self.prog.setValue(initial_pct)
        self.prog.setFixedHeight(14)
        layout.addWidget(self.prog)

        btns = QHBoxLayout()
        self.lbl_state = QLabel()
        self.lbl_state.setStyleSheet("font-size: 11px;")

        self.btn_pause = QPushButton("Duraklat")
        set_btn_icon(self.btn_pause, "pause", "#e0af68", 13)
        self.btn_pause.setFixedHeight(26)
        self.btn_pause.clicked.connect(self.toggle_pause)

        self.btn_cancel = QPushButton("İptal")
        set_btn_icon(self.btn_cancel, "close", "#15161e", 13)
        self.btn_cancel.setFixedHeight(26)
        self.btn_cancel.setStyleSheet("background: #f7768e; color: #15161e; font-weight: bold;")
        self.btn_cancel.clicked.connect(self.cancel_dl)

        btns.addWidget(self.lbl_state)
        btns.addStretch()
        btns.addWidget(self.btn_pause)
        btns.addWidget(self.btn_cancel)
        layout.addLayout(btns)

        self._paused = (initial_state == "paused")
        if self._paused:
            self.lbl_state.setText("Duraklatıldı (Devam ettirilebilir)")
            self.lbl_state.setStyleSheet("color: #e0af68; font-size: 11px;")
            self.btn_pause.setText("Devam Et")
            set_btn_icon(self.btn_pause, "play", "#9ece6a", 13)
        elif initial_state == "verifying":
            self.lbl_state.setText("Bütünlük Doğrulanıyor (SHA-256)...")
            self.lbl_state.setStyleSheet("color: #bb9af7; font-weight: bold; font-size: 11px;")
            self.btn_pause.setEnabled(False)
        elif initial_state == "completed":
            self.lbl_state.setText("✓ Doğrulandı & Hazır")
            self.lbl_state.setStyleSheet("color: #9ece6a; font-weight: bold; font-size: 11px;")
            self.btn_pause.hide()
            self.btn_cancel.setText("Kaldır")
            set_btn_icon(self.btn_cancel, "clean", "#15161e", 13)
        else:
            self.lbl_state.setText("4x Hızlı İndiriliyor...")
            self.lbl_state.setStyleSheet("color: #7dcfff; font-size: 11px;")

    def set_worker(self, worker):
        self.worker = worker
        self._paused = False
        self.btn_pause.setText("Duraklat")
        set_btn_icon(self.btn_pause, "pause", "#e0af68", 13)
        self.lbl_state.setText("İndiriliyor...")
        self.lbl_state.setStyleSheet("color: #7dcfff; font-size: 11px;")

    def toggle_pause(self):
        if not self._paused:
            self._paused = True
            if self.worker:
                self.worker.pause()
            self.btn_pause.setText("Devam Et")
            set_btn_icon(self.btn_pause, "play", "#9ece6a", 13)
            self.lbl_state.setText("Duraklatıldı")
            self.lbl_state.setStyleSheet("color: #e0af68; font-size: 11px;")
            self.parent_app.update_persisted_download_state(self.task_id, "paused")
        else:
            self._paused = False
            self.btn_pause.setText("Duraklat")
            set_btn_icon(self.btn_pause, "pause", "#e0af68", 13)
            self.lbl_state.setText("İndiriliyor...")
            self.lbl_state.setStyleSheet("color: #7dcfff; font-size: 11px;")
            self.parent_app.resume_download_task(self.task_id)

    def cancel_dl(self):
        if self.worker:
            self.worker.cancel()
        self.btn_pause.setEnabled(False)
        self.btn_cancel.setEnabled(False)
        self.lbl_state.setText("İptal Edildi")
        self.lbl_state.setStyleSheet("color: #f7768e; font-size: 11px;")
        self.parent_app.remove_download_task(self.task_id)


class HFModelCardWidget(QFrame):
    def __init__(self, item, list_widget, parent=None):
        super().__init__(parent)
        self.item = item
        self.list_widget = list_widget
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        self.list_widget.setCurrentItem(self.item)
        self.list_widget.itemClicked.emit(self.item)
        super().mousePressEvent(event)
