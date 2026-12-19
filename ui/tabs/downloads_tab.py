import os
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel, QScrollArea, QFileDialog
from core.hf_downloader import DownloadWorker
from ui.widgets import DownloadItemWidget
from ui.icons import svg_icon, set_btn_icon


class DownloadsTabMixin:
    def init_tab_downloads(self):
        tab = QWidget()
        l = QVBoxLayout(tab)
        l.setContentsMargins(10, 10, 10, 10)
        l.setSpacing(8)
        self.lbl_dl_header = QLabel("<b>Aktif ve Tamamlanan İndirmeler</b>")
        l.addWidget(self.lbl_dl_header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        self.dl_container = QWidget()
        self.dl_layout = QVBoxLayout(self.dl_container)
        self.dl_layout.setContentsMargins(4, 4, 4, 4)
        self.dl_layout.setSpacing(6)
        self.dl_layout.addStretch()

        self.lbl_dl_empty = QLabel("Henüz aktif veya tamamlanan indirme yok.")
        self.lbl_dl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_dl_empty.setStyleSheet("color: #565f89; font-size: 13px; margin-top: 30px;")
        self.dl_layout.insertWidget(0, self.lbl_dl_empty)

        scroll.setWidget(self.dl_container)
        l.addWidget(scroll, 1)
        self.tabs.addTab(tab, svg_icon("download", "#7aa2f7", 14), "İndirilenler")
        self.restore_persisted_downloads()

    def restore_persisted_downloads(self):
        saved_dls = self.cfg.get("persistent_downloads", {})
        if not saved_dls:
            return

        for task_id, dinfo in list(saved_dls.items()):
            dest = dinfo.get("dest_path", "")
            part = dest + ".part"
            status = dinfo.get("status", "paused")

            if os.path.exists(dest) and not os.path.exists(part):
                status = "completed"

            if not os.path.exists(dest) and not os.path.exists(part):
                continue

            self.lbl_dl_empty.hide()
            pct = dinfo.get("pct", 0)
            stats = dinfo.get("stats_text", "")

            widget = DownloadItemWidget(
                task_id=task_id,
                filename=dinfo.get("filename", os.path.basename(dest)),
                repo_id=dinfo.get("repo_id", "HuggingFace"),
                parent_app=self,
                worker=None,
                initial_state="paused" if status != "completed" else "completed",
                initial_pct=pct,
                stats_text=stats
            )
            self.dl_layout.insertWidget(0, widget)
            self.active_downloads[task_id] = (None, widget)

    def update_persisted_download_state(self, task_id, status, pct=None, stats_text=None):
        if "persistent_downloads" not in self.cfg:
            self.cfg["persistent_downloads"] = {}
        if task_id in self.cfg["persistent_downloads"]:
            self.cfg["persistent_downloads"][task_id]["status"] = status
            if pct is not None:
                self.cfg["persistent_downloads"][task_id]["pct"] = pct
            if stats_text is not None:
                self.cfg["persistent_downloads"][task_id]["stats_text"] = stats_text
            self.save_app_config()

    def resume_download_task(self, task_id):
        dinfo = self.cfg.get("persistent_downloads", {}).get(task_id)
        if not dinfo:
            return

        token = self.cfg.get("hf_token", "")
        worker = DownloadWorker(
            task_id=task_id,
            url=dinfo["url"],
            dest_path=dinfo["dest_path"],
            token=token,
            expected_sha256=dinfo.get("sha256", ""),
            num_threads=4
        )

        widget = None
        if task_id in self.active_downloads:
            _, widget = self.active_downloads[task_id]
            widget.set_worker(worker)
            self.active_downloads[task_id] = (worker, widget)

        worker.progress.connect(self.on_dl_progress)
        if widget:
            worker.status_changed.connect(lambda tid, st, w=widget: self.on_dl_status_changed(tid, st, w))
        worker.finished_dl.connect(self.on_dl_finished)
        worker.error.connect(self.on_dl_error)
        worker.start()
        self.update_persisted_download_state(task_id, "downloading")

    def remove_download_task(self, task_id):
        if "persistent_downloads" in self.cfg and task_id in self.cfg["persistent_downloads"]:
            dinfo = self.cfg["persistent_downloads"].pop(task_id)
            self.save_app_config()
            part = dinfo.get("dest_path", "") + ".part"
            state_file = dinfo.get("dest_path", "") + ".state.json"
            for fpath in (part, state_file):
                if os.path.exists(fpath):
                    try:
                        os.remove(fpath)
                    except Exception:
                        pass
        if task_id in self.active_downloads:
            _, widget = self.active_downloads.pop(task_id)
            widget.deleteLater()
        if not self.active_downloads:
            self.lbl_dl_empty.show()

    def start_hf_download(self, file_info):
        target_dir = self.cfg.get("last_folder", "")
        if not target_dir or not os.path.isdir(target_dir):
            target_dir = QFileDialog.getExistingDirectory(self, "İndirilecek Model Klasörünü Seç", os.path.expanduser("~"))
            if not target_dir:
                return
            self.cfg["last_folder"] = target_dir
            self.save_app_config()
            self.lbl_folder.setText(f".../{os.path.basename(target_dir)}")

        repo_id = file_info.get("repo_id", "").strip()
        if "/" in repo_id:
            publisher, repo_name = repo_id.split("/", 1)
            model_dest_dir = os.path.join(target_dir, publisher, repo_name)
        elif repo_id:
            model_dest_dir = os.path.join(target_dir, repo_id)
        else:
            model_dest_dir = target_dir

        os.makedirs(model_dest_dir, exist_ok=True)
        dest_path = os.path.join(model_dest_dir, file_info["filename"])
        task_id = f"{file_info['repo_id']}/{file_info.get('rel_path') or file_info['filename']}"
        if task_id in self.active_downloads:
            self.tabs.setCurrentIndex(5)
            return

        self.lbl_dl_empty.hide()
        token = self.cfg.get("hf_token", "")
        sha256_val = file_info.get("sha256", "")
        worker = DownloadWorker(
            task_id=task_id,
            url=file_info["url"],
            dest_path=dest_path,
            token=token,
            expected_sha256=sha256_val,
            num_threads=4
        )
        widget = DownloadItemWidget(task_id, file_info["filename"], file_info["repo_id"], self, worker=worker)
        self.dl_layout.insertWidget(0, widget)
        self.active_downloads[task_id] = (worker, widget)

        worker.status_changed.connect(lambda tid, st, w=widget: self.on_dl_status_changed(tid, st, w))

        if "persistent_downloads" not in self.cfg:
            self.cfg["persistent_downloads"] = {}
        self.cfg["persistent_downloads"][task_id] = {
            "url": file_info["url"],
            "dest_path": dest_path,
            "filename": file_info["filename"],
            "repo_id": file_info["repo_id"],
            "sha256": sha256_val,
            "status": "downloading",
            "pct": 0,
            "stats_text": "0.0 MB / ? MB"
        }
        self.save_app_config()

        worker.progress.connect(self.on_dl_progress)
        worker.finished_dl.connect(self.on_dl_finished)
        worker.error.connect(self.on_dl_error)
        worker.start()

        self.tabs.setCurrentIndex(5)

    def on_dl_status_changed(self, task_id, status, widget):
        if status == "verifying":
            widget.lbl_state.setText("Bütünlük Doğrulanıyor (SHA-256)...")
            widget.lbl_state.setStyleSheet("color: #bb9af7; font-weight: bold; font-size: 11px;")
            widget.btn_pause.setEnabled(False)
        elif status == "completed":
            widget.lbl_state.setText("✓ Doğrulandı & Hazır")
            widget.lbl_state.setStyleSheet("color: #9ece6a; font-weight: bold; font-size: 11px;")
            widget.btn_pause.hide()
            widget.btn_cancel.setText("Kaldır")
            set_btn_icon(widget.btn_cancel, "clean", "#15161e", 13)
        elif status == "paused":
            widget.lbl_state.setText("Duraklatıldı")
            widget.lbl_state.setStyleSheet("color: #e0af68; font-size: 11px;")
        elif status == "downloading":
            widget.lbl_state.setText("4x Hızlı İndiriliyor...")
            widget.lbl_state.setStyleSheet("color: #7dcfff; font-size: 11px;")

    def on_dl_progress(self, task_id, pct, dl_mb, total_mb, speed_mb):
        if task_id in self.active_downloads:
            _, w = self.active_downloads[task_id]
            w.prog.setValue(pct)
            txt = f"{dl_mb:.1f} / {total_mb:.1f} MB ({speed_mb:.1f} MB/s)"
            w.lbl_stats.setText(txt)
            if pct % 5 == 0:
                self.update_persisted_download_state(task_id, "downloading", pct=pct, stats_text=txt)

    def on_dl_finished(self, task_id, dest_path):
        if task_id in self.active_downloads:
            _, w = self.active_downloads[task_id]
            w.prog.setValue(100)
            w.lbl_state.setText("✓ Doğrulandı & Model Listesine Eklendi")
            w.lbl_state.setStyleSheet("color: #9ece6a; font-weight: bold; font-size: 11px;")
            w.btn_pause.hide()
            w.btn_cancel.setText("Kaldır")
            set_btn_icon(w.btn_cancel, "clean", "#15161e", 13)
        self.update_persisted_download_state(task_id, "completed", pct=100)
        folder = self.cfg.get("last_folder", "")
        if folder and os.path.isdir(folder):
            self.load_from_sqlite_instant(folder)
        fn = os.path.basename(dest_path)
        self.notify_desktop(
            "Linux Tray AI — İndirme Tamamlandı",
            f"'{fn}' başarıyla indirildi ve modellere eklendi.",
            "info"
        )

    def on_dl_error(self, task_id, err_msg):
        if task_id in self.active_downloads:
            _, w = self.active_downloads[task_id]
            w._paused = True
            w.lbl_state.setText(f"Hata: {err_msg[:45]}")
            w.lbl_state.setStyleSheet("color: #f7768e; font-size: 11px;")
            w.lbl_state.setToolTip(err_msg)
            w.btn_pause.setText("Tekrar Dene")
            set_btn_icon(w.btn_pause, "play", "#9ece6a", 13)
            w.btn_pause.setEnabled(True)
        self.update_persisted_download_state(task_id, "paused")
        self.notify_desktop(
            "Linux Tray AI — İndirme Başarısız",
            f"{task_id} indirilirken hata oluştu: {err_msg}",
            "error"
        )
