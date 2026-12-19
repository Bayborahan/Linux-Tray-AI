import json
import os
import subprocess
import time
import requests
from PyQt6.QtCore import Qt, QPoint, QSize, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QListWidget, QListWidgetItem, QMenu,
    QFileDialog, QMessageBox
)
from core.gguf_parser import is_secondary_gguf_shard, strip_shard_suffix, parse_gguf_shard_info
from ui.widgets import FastScannerThread
from ui.icons import svg_icon, set_btn_icon


class ModelBenchmarkWorker(QThread):
    finished_bench = pyqtSignal(str, float, float, int)  # model_path, ttft_ms, tps, tokens
    error_occurred = pyqtSignal(str)

    def __init__(self, port: int, model_path: str, model_id: str):
        super().__init__()
        self.port = port
        self.model_path = model_path
        self.model_id = model_id or "default"

    def run(self):
        url = f"http://127.0.0.1:{self.port}/v1/chat/completions"
        payload = {
            "model": self.model_id,
            "messages": [
                {"role": "system", "content": "Kısa ve net cevap ver."},
                {"role": "user", "content": "Linux çekirdeğinin bellek yönetimi nasıl çalışır? 5 kısa maddede özetle."}
            ],
            "stream": True,
            "temperature": 0.0,
            "max_tokens": 128,
        }
        start_t = time.time()
        first_t = None
        tokens = 0
        try:
            resp = requests.post(url, json=payload, stream=True, timeout=120)
            if resp.status_code != 200:
                self.error_occurred.emit(f"HTTP {resp.status_code}: {resp.text[:160]}")
                return
            for line in resp.iter_lines():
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
                    if delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning"):
                        if first_t is None:
                            first_t = time.time()
                        tokens += 1
                except Exception:
                    pass
            end_t = time.time()
            ttft_ms = ((first_t - start_t) * 1000.0) if first_t else 0.0
            dur = max(0.01, end_t - (first_t or start_t))
            tps = (tokens / dur) if tokens > 0 else 0.0
            self.finished_bench.emit(self.model_path, round(ttft_ms, 1), round(tps, 1), tokens)
        except Exception as e:
            self.error_occurred.emit(str(e))


class ModelsTabMixin:
    def init_tab_models(self):
        tab = QWidget()
        l = QVBoxLayout(tab)
        l.setSpacing(6)

        top_btn = QHBoxLayout()
        self.btn_select_dir = QPushButton()
        set_btn_icon(self.btn_select_dir, "folder", "#7aa2f7", 15)
        self.btn_select_dir.clicked.connect(self.choose_model_folder)
        self.btn_rescan = QPushButton()
        set_btn_icon(self.btn_rescan, "refresh", "#7dcfff", 15)
        self.btn_rescan.clicked.connect(self.force_rescan_models)
        self.lbl_folder = QLabel()
        top_btn.addWidget(self.btn_select_dir)
        top_btn.addWidget(self.btn_rescan)
        top_btn.addWidget(self.lbl_folder)
        top_btn.addStretch()

        self.btn_benchmark = QPushButton("Hız Testi")
        set_btn_icon(self.btn_benchmark, "gauge", "#73daca", 15)
        self.btn_benchmark.setToolTip("Aktif yüklü modelde hızlı TTFT ve token/sn benchmark testi çalıştırır")
        self.btn_benchmark.clicked.connect(self.run_active_model_benchmark)
        top_btn.addWidget(self.btn_benchmark)

        self.btn_open_folder = QPushButton("Klasörü Aç")
        set_btn_icon(self.btn_open_folder, "folder-open", "#e0af68", 15)
        self.btn_open_folder.setToolTip("Model klasörünü dosya yöneticisinde açar")
        self.btn_open_folder.clicked.connect(self.open_root_folder_in_file_manager)
        top_btn.addWidget(self.btn_open_folder)
        l.addLayout(top_btn)

        filter_bar = QHBoxLayout()
        self.input_model_search = QLineEdit()
        self.input_model_search.setClearButtonEnabled(True)
        self.input_model_search.setPlaceholderText("Yerel modellerde ara (isim, mimari, quant)...")
        self.input_model_search.textChanged.connect(self.refresh_model_list_view)
        filter_bar.addWidget(self.input_model_search, 2)

        self.cb_model_filter = QComboBox()
        self.cb_model_filter.addItems([
            "Tüm Modeller",
            "MTP Destekliler",
            "YaRN Destekliler",
            "Düşünen (Reasoning)",
            "Araç / Ajan (Tools)",
            "MoE Modeller",
            "Görsel (Vision)",
            "Favoriler"
        ])
        self.cb_model_filter.currentIndexChanged.connect(self.refresh_model_list_view)
        filter_bar.addWidget(self.cb_model_filter, 1)

        self.cb_model_sort = QComboBox()
        self.cb_model_sort.addItems([
            "İsme Göre (A-Z)",
            "Boyuta Göre (Küçükten Büyüğe)",
            "Boyuta Göre (Büyükten Küçüğe)",
            "Bağlama Göre (Max Ctx)"
        ])
        self.cb_model_sort.currentIndexChanged.connect(self.refresh_model_list_view)
        filter_bar.addWidget(self.cb_model_sort, 1)
        l.addLayout(filter_bar)

        self.lbl_models_summary = QLabel("Toplam: 0 model")
        self.lbl_models_summary.setStyleSheet("color: #7aa2f7; font-size: 11px;")
        l.addWidget(self.lbl_models_summary)

        self.list_models = QListWidget()
        self.list_models.setWordWrap(True)
        self.list_models.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_models.itemClicked.connect(self.on_model_selected)
        self.list_models.itemDoubleClicked.connect(self.on_model_double_clicked)
        l.addWidget(self.list_models, 1)
        self.tabs.addTab(tab, svg_icon("layers", "#7aa2f7", 14), "Modeller")

    def on_model_double_clicked(self, item):
        self.on_model_selected(item)
        self.load_selected_model()

    def open_model_in_file_manager(self):
        if not self.selected_model_path or not os.path.exists(self.selected_model_path):
            QMessageBox.information(self, "Linux Tray AI", "Lütfen önce listeden bir model seçin.")
            return
        folder = os.path.dirname(self.selected_model_path)
        subprocess.Popen(["xdg-open", folder])

    def open_root_folder_in_file_manager(self):
        folder = self.cfg.get("last_folder", "")
        if folder and os.path.isdir(folder):
            subprocess.Popen(["xdg-open", folder])
        elif self.selected_model_path and os.path.exists(self.selected_model_path):
            subprocess.Popen(["xdg-open", os.path.dirname(self.selected_model_path)])

    def delete_model_by_path(self, target_path):
        if not target_path or not os.path.exists(target_path):
            return

        shard_info = parse_gguf_shard_info(target_path)
        files_to_remove = [p for p in shard_info["shard_paths"] if os.path.exists(p)]
        m_name = strip_shard_suffix(os.path.basename(target_path))
        if len(files_to_remove) > 1:
            msg = f"<b>{m_name}</b> modeli ({len(files_to_remove)} parça dosya, toplam {shard_info['total_size_gb']} GB) diskten kalıcı olarak silinecek!\n\nEmin misiniz?"
        else:
            msg = f"<b>{m_name}</b> dosyası diskten kalıcı olarak silinecek!\n\nEmin misiniz?"

        ans = QMessageBox.question(
            self,
            "Modeli Silmeyi Onayla",
            msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if ans == QMessageBox.StandardButton.Yes:
            if self.server_mgr.is_running() and self.running_model_path == target_path:
                self.unload_current_model()

            try:
                for fpath in files_to_remove:
                    if os.path.exists(fpath):
                        os.remove(fpath)
                if hasattr(self, "cache_mgr"):
                    with self.cache_mgr._get_conn() as conn:
                        for fpath in files_to_remove:
                            conn.execute("DELETE FROM models WHERE path = ?", (fpath,))

                if target_path in self.loaded_models:
                    del self.loaded_models[target_path]

                if self.selected_model_path == target_path:
                    self.selected_model_path = None
                    self.active_model_info = None
                    self._refresh_model_action_ui()

                self.refresh_model_list_view()
                QMessageBox.information(self, "Silindi", f"'{m_name}' başarıyla diskten silindi.")
            except Exception as e:
                QMessageBox.critical(self, "Hata", f"Dosya silinemedi:\n{e}")

    def delete_selected_model_file(self):
        if not self.selected_model_path or not os.path.exists(self.selected_model_path):
            QMessageBox.information(self, "Linux Tray AI", "Lütfen önce silmek istediğiniz modeli seçin.")
            return
        self.delete_model_by_path(self.selected_model_path)

    def choose_model_folder(self):
        start_dir = self.cfg.get("last_folder", "") or os.path.expanduser("~")
        folder = QFileDialog.getExistingDirectory(self, "GGUF Folder", start_dir)
        if folder:
            self.cfg["last_folder"] = folder
            self.save_app_config()
            self.lbl_folder.setText(f".../{os.path.basename(folder)}")
            self.load_from_sqlite_instant(folder)

    def force_rescan_models(self):
        folder = self.cfg.get("last_folder", "")
        if not folder or not os.path.isdir(folder):
            return
        if os.path.exists(self.cache_mgr.db_path):
            os.remove(self.cache_mgr.db_path)
            self.cache_mgr._init_db()
        self.load_from_sqlite_instant(folder)

    def load_from_sqlite_instant(self, folder):
        self.list_models.clear()
        self.loaded_models.clear()
        cached_models = self.cache_mgr.get_all_by_folder(folder)
        for m in cached_models:
            p = m["path"]
            if os.path.exists(p) and "mmproj" not in os.path.basename(p).lower() and not is_secondary_gguf_shard(p):
                self.loaded_models[p] = m
        self.refresh_model_list_view()

        self.scanner_thread = FastScannerThread(folder, self.cache_mgr)
        self.scanner_thread.new_model_found.connect(self.on_bg_model_found)
        self.scanner_thread.start()

    def on_bg_model_found(self, info):
        p = info["path"]
        if not is_secondary_gguf_shard(p) and "mmproj" not in os.path.basename(p).lower():
            prev = self.loaded_models.get(p)
            if prev is None or prev.get("size_gb") != info.get("size_gb"):
                self.loaded_models[p] = info
                self.refresh_model_list_view()

    def toggle_favorite_model(self, model_path):
        favs = list(self.cfg.get("favorite_models", []))
        if model_path in favs:
            favs.remove(model_path)
        else:
            favs.append(model_path)
        self.cfg["favorite_models"] = favs
        self.save_app_config()
        self.refresh_model_list_view()

    def run_active_model_benchmark(self):
        if not self.server_mgr.is_running() or getattr(self, "_is_model_loading", False):
            QMessageBox.information(
                self,
                "Hız Testi (Benchmark)",
                "Hız testi yapabilmek için lütfen önce bir modeli belleğe yükleyin."
            )
            return
        if getattr(self, "_bench_worker", None) and self._bench_worker.isRunning():
            return

        m_path = getattr(self, "running_model_path", None) or getattr(self, "selected_model_path", "")
        m_id = self.get_current_active_model_id() or "default"
        self.btn_benchmark.setEnabled(False)
        self.btn_benchmark.setText("Ölçülüyor...")
        set_btn_icon(self.btn_benchmark, "clock", "#e0af68", 14)

        self._bench_worker = ModelBenchmarkWorker(self.upstream_port, m_path, m_id)
        self._bench_worker.finished_bench.connect(self._on_benchmark_finished)
        self._bench_worker.error_occurred.connect(self._on_benchmark_error)
        self._bench_worker.start()

    def _on_benchmark_finished(self, model_path, ttft_ms, tps, tokens):
        self.btn_benchmark.setEnabled(True)
        self.btn_benchmark.setText("Hız Testi")
        set_btn_icon(self.btn_benchmark, "gauge", "#73daca", 15)
        if hasattr(self, "touch_model_activity"):
            self.touch_model_activity()

        if model_path:
            benches = dict(self.cfg.get("model_benchmarks", {}))
            benches[model_path] = {"ttft_ms": ttft_ms, "tps": tps, "tokens": tokens, "ts": int(time.time())}
            self.cfg["model_benchmarks"] = benches
            self.save_app_config()
            self.refresh_model_list_view()

        m_name = strip_shard_suffix(os.path.basename(model_path)) if model_path else "Aktif Model"
        self.txt_logs.appendPlainText(
            f"[Benchmark] {m_name} -> TTFT: {ttft_ms:.0f} ms | Hız: {tps:.1f} token/sn ({tokens} token)"
        )
        QMessageBox.information(
            self,
            "Linux Tray AI — Hız Testi Sonucu",
            f"<b>Model:</b> {m_name}<br>"
            f"<b>İlk Token Süresi (TTFT):</b> {ttft_ms:.0f} ms<br>"
            f"<b>Üretim Hızı:</b> {tps:.1f} token/sn ({tokens} token)<br><br>"
            f"Sonuç model kartına kaydedildi."
        )

    def _on_benchmark_error(self, err):
        self.btn_benchmark.setEnabled(True)
        self.btn_benchmark.setText("Hız Testi")
        set_btn_icon(self.btn_benchmark, "gauge", "#73daca", 15)
        QMessageBox.warning(self, "Hız Testi Hatası", f"Benchmark tamamlanamadı:\n{err}")

    def refresh_model_list_view(self):
        self.list_models.clear()
        search_txt = self.input_model_search.text().strip().lower() if hasattr(self, "input_model_search") else ""
        filter_idx = self.cb_model_filter.currentIndex() if hasattr(self, "cb_model_filter") else 0
        sort_idx = self.cb_model_sort.currentIndex() if hasattr(self, "cb_model_sort") else 0
        fav_set = set(self.cfg.get("favorite_models", []))

        models = list(self.loaded_models.values())

        filtered = []
        for info in models:
            extra = info.get("extra_meta", {})
            if search_txt:
                haystack = f"{info['filename']} {info['arch']} {info['quant']} {info.get('publisher', '')}".lower()
                if search_txt not in haystack:
                    continue
            if filter_idx == 1 and not info.get("has_mtp"):
                continue
            elif filter_idx == 2 and not info.get("has_yarn"):
                continue
            elif filter_idx == 3 and not info.get("has_thinking"):
                continue
            elif filter_idx == 4 and not info.get("has_tools"):
                continue
            elif filter_idx == 5 and extra.get("expert_count", 0) <= 0:
                continue
            elif filter_idx == 6 and not info.get("has_vision"):
                continue
            elif filter_idx == 7 and info["path"] not in fav_set:
                continue
            filtered.append(info)

        if sort_idx == 0:
            filtered.sort(key=lambda x: (0 if x["path"] in fav_set else 1, x["filename"].lower()))
        elif sort_idx == 1:
            filtered.sort(key=lambda x: (0 if x["path"] in fav_set else 1, x["size_gb"]))
        elif sort_idx == 2:
            filtered.sort(key=lambda x: (0 if x["path"] in fav_set else 1, -x["size_gb"]))
        elif sort_idx == 3:
            filtered.sort(key=lambda x: (0 if x["path"] in fav_set else 1, -x.get("max_context", 0)))

        total_gb = round(sum(m["size_gb"] for m in filtered), 2)
        if hasattr(self, "lbl_models_summary"):
            self.lbl_models_summary.setText(
                self.t("models_summary_format").format(
                    shown=len(filtered),
                    total=len(models),
                    size=total_gb
                )
            )

        for info in filtered:
            self._insert_model_widget_item(info)

    def _insert_model_widget_item(self, info):
        extra = info.get("extra_meta", {})
        fn = info["filename"]
        quant = info.get("quant", "GGUF")

        clean_name = strip_shard_suffix(fn)
        if clean_name.lower().endswith(".gguf"):
            clean_name = clean_name[:-5]

        for q_pattern in [quant, quant.lower(), quant.upper()]:
            if q_pattern and q_pattern != "Bilinmiyor":
                clean_name = clean_name.replace(f"-{q_pattern}", "").replace(f"_{q_pattern}", "").replace(f".{q_pattern}", "")
        clean_name = clean_name.strip("-_ .")

        badges = []
        pub = info.get("publisher", "Bilinmiyor")
        if pub != "Bilinmiyor":
            badges.append(f"{pub}")
        if extra.get("is_shard") and extra.get("shard_total", 1) > 1:
            f_sh = extra.get("found_shards", 1)
            t_sh = extra.get("shard_total", 1)
            if f_sh < t_sh:
                badges.append(f"Eksik Parça ({f_sh}/{t_sh})")
            else:
                badges.append(f"{t_sh} Parça")
        if extra.get("expert_count", 0) > 0:
            badges.append(f"MoE ({extra.get('expert_used_count', 0)}/{extra.get('expert_count', 0)})")
        if info.get("has_mtp"):
            badges.append(f"MTP ({info.get('mtp_layers', 1)}L)")
        if info.get("has_yarn"):
            badges.append("YaRN")
        if info.get("has_thinking"):
            badges.append("Düşünce")
        if info.get("has_tools"):
            badges.append("Araçlar")
        if info.get("has_vision"):
            badges.append("Görsel")

        rec_t = info.get("recommended_temp", 0.70)
        badges.append(f"T:{rec_t:.2f}")

        badge_str = " • ".join(badges)
        ctx_k = f"{info['max_context'] // 1024}K" if info["max_context"] >= 1024 else str(info["max_context"])

        row_widget = QWidget()
        row_widget.setStyleSheet("background: transparent;")
        row_layout = QVBoxLayout(row_widget)
        row_layout.setContentsMargins(8, 8, 8, 8)
        row_layout.setSpacing(5)

        top_line = QHBoxLayout()
        top_line.setSpacing(6)
        top_line.setContentsMargins(0, 0, 0, 0)

        is_fav = info["path"] in set(self.cfg.get("favorite_models", []))
        btn_fav = QPushButton()
        btn_fav.setFixedSize(22, 22)
        btn_fav.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_fav.setToolTip("Favorilerden Çıkar" if is_fav else "Favorilere Ekle")
        set_btn_icon(btn_fav, "star-filled" if is_fav else "star", "#e0af68" if is_fav else "#565f89", 13)
        btn_fav.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0px; } QPushButton:hover { background: rgba(224,175,104,0.14); border-radius: 4px; }")
        btn_fav.clicked.connect(lambda _, p=info["path"]: self.toggle_favorite_model(p))
        top_line.addWidget(btn_fav)

        lbl_name = QLabel(f"<b>{clean_name}</b>")
        lbl_name.setStyleSheet("font-size: 13px; color: #c0caf5; font-weight: bold;")
        top_line.addWidget(lbl_name)

        q_up = str(quant).upper()
        if "Q8" in q_up:
            q_bg, q_fg = "#e0af68", "#15161e"
        elif any(k in q_up for k in ["Q5", "Q6"]):
            q_bg, q_fg = "#7aa2f7", "#15161e"
        elif any(k in q_up for k in ["F16", "BF16", "F32"]):
            q_bg, q_fg = "#bb9af7", "#15161e"
        elif any(k in q_up for k in ["Q1", "TQ1", "TQ2", "IQ1"]):
            q_bg, q_fg = "#73daca", "#15161e"
        else:
            q_bg, q_fg = "#2ac3de", "#15161e"

        lbl_quant = QLabel(f" {quant} ")
        lbl_quant.setStyleSheet(
            f"background: {q_bg}; color: {q_fg}; font-weight: bold; font-size: 10px; "
            "border-radius: 4px; padding: 1px 5px;"
        )
        top_line.addWidget(lbl_quant)

        lbl_format = QLabel(" GGUF ")
        lbl_format.setStyleSheet(
            "background: #1f2335; color: #7aa2f7; font-weight: bold; font-size: 10px; "
            "border-radius: 4px; padding: 1px 5px; border: 1px solid #3b4261;"
        )
        top_line.addWidget(lbl_format)

        bench_data = self.cfg.get("model_benchmarks", {}).get(info["path"])
        if bench_data:
            lbl_bench = QLabel(f" {bench_data.get('tps', 0):.1f} t/s • {bench_data.get('ttft_ms', 0):.0f}ms ")
            lbl_bench.setToolTip(f"Kayıtlı Hız Testi: {bench_data.get('tps', 0):.1f} token/sn, TTFT {bench_data.get('ttft_ms', 0):.0f} ms")
            lbl_bench.setStyleSheet(
                "background: #1b3b2b; color: #73daca; font-weight: bold; font-size: 10px; "
                "border-radius: 4px; padding: 1px 5px; border: 1px solid #2c5f47;"
            )
            top_line.addWidget(lbl_bench)
        top_line.addStretch()

        lbl_size = QLabel(f"<b>{info['size_gb']} GB</b>")
        lbl_size.setStyleSheet("color: #73daca; font-size: 11px; font-weight: bold; padding-right: 6px;")
        top_line.addWidget(lbl_size)

        btn_dots = QPushButton()
        btn_dots.setFixedSize(26, 26)
        btn_dots.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_dots.setToolTip("Model İşlemleri")
        set_btn_icon(btn_dots, "more", "#a9b1d6", 15)
        btn_dots.setStyleSheet("""
            QPushButton {
                background: #1f2335;
                border: 1px solid #3b4261;
                border-radius: 13px;
                padding: 0px;
            }
            QPushButton:hover {
                background: #3b4261;
                border-color: #7aa2f7;
            }
        """)

        def show_item_menu(m_path=info["path"]):
            menu = QMenu(row_widget)
            act_load = menu.addAction(svg_icon("rocket", "#9ece6a", 15), "Modeli Yükle")
            fav_now = m_path in set(self.cfg.get("favorite_models", []))
            act_fav = menu.addAction(
                svg_icon("star-filled" if fav_now else "star", "#e0af68", 15),
                "Favorilerden Çıkar" if fav_now else "Favorilere Ekle"
            )
            act_bench = menu.addAction(svg_icon("gauge", "#73daca", 15), "Hız Testi Yap (Aktif Model)")
            act_folder = menu.addAction(svg_icon("folder-open", "#e0af68", 15), "Klasörde Göster")
            act_inspect = menu.addAction(svg_icon("search", "#7dcfff", 15), "Metadata İncele")
            menu.addSeparator()
            act_del = menu.addAction(svg_icon("clean", "#f7768e", 15), "Diskten Kalıcı Olarak Sil")

            chosen = menu.exec(btn_dots.mapToGlobal(QPoint(0, btn_dots.height())))
            if chosen == act_load:
                self.select_and_apply_model(m_path)
                self.load_selected_model()
            elif chosen == act_fav:
                self.toggle_favorite_model(m_path)
            elif chosen == act_bench:
                self.run_active_model_benchmark()
            elif chosen == act_folder:
                subprocess.Popen(["xdg-open", os.path.dirname(m_path)])
            elif chosen == act_inspect:
                self.select_and_apply_model(m_path)
                self.open_metadata_inspector()
            elif chosen == act_del:
                self.delete_model_by_path(m_path)

        btn_dots.clicked.connect(lambda _, p=info["path"]: show_item_menu(p))
        top_line.addWidget(btn_dots)

        row_layout.addLayout(top_line)

        bottom_str = f"{info['total_layers']} Katman • Ctx: {ctx_k}"
        if badge_str:
            bottom_str += f" • {badge_str}"

        lbl_meta = QLabel(bottom_str)
        lbl_meta.setStyleSheet("color: #9aa5ce; font-size: 11px;")
        lbl_meta.setWordWrap(False)
        row_layout.addWidget(lbl_meta)

        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, info["path"])
        item.setSizeHint(QSize(row_widget.sizeHint().width(), 64))

        self.list_models.addItem(item)
        self.list_models.setItemWidget(item, row_widget)
