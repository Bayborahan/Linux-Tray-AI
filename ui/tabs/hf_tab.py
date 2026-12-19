from PyQt6.QtCore import Qt, QTimer, QSize
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QListWidget, QListWidgetItem, QFrame
)
from core.hf_downloader import HFSearchWorker, HFFilesWorker
from ui.widgets import HFModelCardWidget
from ui.icons import svg_icon, set_btn_icon


class HFTabMixin:
    def init_tab_hf(self):
        tab = QWidget()
        l = QVBoxLayout(tab)
        l.setSpacing(6)

        search_row = QHBoxLayout()
        self.input_hf = QLineEdit()
        self.input_hf.setPlaceholderText("Model veya yayıncı ara (yazdıkça anında listelenir)...")
        self.input_hf.setClearButtonEnabled(True)

        self.hf_search_timer = QTimer(self)
        self.hf_search_timer.setSingleShot(True)
        self.hf_search_timer.setInterval(400)
        self.hf_search_timer.timeout.connect(self._on_hf_search_debounce_timeout)
        self.input_hf.textChanged.connect(self._on_hf_search_text_changed)
        self.input_hf.returnPressed.connect(lambda: (self.hf_search_timer.stop(), self.fetch_hf_models(mode="search")))

        self.btn_hf_search = QPushButton("Ara")
        set_btn_icon(self.btn_hf_search, "search", "#7dcfff", 14)
        self.btn_hf_search.clicked.connect(lambda: (self.hf_search_timer.stop(), self.fetch_hf_models(mode="search")))
        search_row.addWidget(self.input_hf, 1)
        search_row.addWidget(self.btn_hf_search)
        l.addLayout(search_row)

        smart_filters_row = QHBoxLayout()
        self.cb_hf_publisher = QComboBox()
        self.cb_hf_publisher.addItem("Tüm Yayıncılar (All Publishers)", "all")
        self.cb_hf_publisher.addItem("Unsloth", "unsloth")
        self.cb_hf_publisher.addItem("Bartowski", "bartowski")
        self.cb_hf_publisher.addItem("mradermacher", "mradermacher")
        self.cb_hf_publisher.addItem("TheBloke", "TheBloke")
        self.cb_hf_publisher.addItem("QuantFactory", "QuantFactory")
        self.cb_hf_publisher.addItem("city96", "city96")
        self.cb_hf_publisher.addItem("Qwen", "Qwen")
        self.cb_hf_publisher.addItem("DeepSeek", "deepseek-ai")
        self.cb_hf_publisher.addItem("Meta Llama", "meta-llama")
        self.cb_hf_publisher.addItem("Mistral AI", "mistralai")
        self.cb_hf_publisher.addItem("Google", "google")
        self.cb_hf_publisher.addItem("Microsoft", "microsoft")
        self.cb_hf_publisher.currentIndexChanged.connect(lambda: self.fetch_hf_models(mode="search"))

        self.cb_hf_scale = QComboBox()
        self.cb_hf_scale.addItem("Tüm Boyutlar", "all")
        self.cb_hf_scale.addItem("Hafif (< 8B)", "light")
        self.cb_hf_scale.addItem("Dengeli (8B - 14B)", "medium")
        self.cb_hf_scale.addItem("Güçlü (14B - 35B)", "heavy")
        self.cb_hf_scale.addItem("Ağır (> 35B)", "massive")
        self.cb_hf_scale.currentIndexChanged.connect(lambda: self.fetch_hf_models(mode="search"))

        smart_filters_row.addWidget(self.cb_hf_publisher, 1)
        smart_filters_row.addWidget(self.cb_hf_scale, 1)
        l.addLayout(smart_filters_row)

        filter_row = QHBoxLayout()
        self.btn_hf_trend = QPushButton("Trendler")
        set_btn_icon(self.btn_hf_trend, "flame", "#ff9e64", 14)
        self.btn_hf_trend.clicked.connect(lambda: self.fetch_hf_models(mode="trending"))
        self.btn_hf_dl = QPushButton("En Çok İndirilen")
        set_btn_icon(self.btn_hf_dl, "download", "#7aa2f7", 14)
        self.btn_hf_dl.clicked.connect(lambda: self.fetch_hf_models(mode="downloads"))
        self.btn_hf_likes = QPushButton("En Beğenilen")
        set_btn_icon(self.btn_hf_likes, "star", "#e0af68", 14)
        self.btn_hf_likes.clicked.connect(lambda: self.fetch_hf_models(mode="likes"))
        self.btn_hf_new = QPushButton("En Yeniler")
        set_btn_icon(self.btn_hf_new, "sparkles", "#9ece6a", 14)
        self.btn_hf_new.clicked.connect(lambda: self.fetch_hf_models(mode="recent"))
        filter_row.addWidget(self.btn_hf_trend)
        filter_row.addWidget(self.btn_hf_dl)
        filter_row.addWidget(self.btn_hf_likes)
        filter_row.addWidget(self.btn_hf_new)
        l.addLayout(filter_row)

        self.lbl_hf_models = QLabel()
        l.addWidget(self.lbl_hf_models)

        self.list_hf_models = QListWidget()
        self.list_hf_models.setWordWrap(True)
        self.list_hf_models.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_hf_models.itemClicked.connect(self.on_hf_repo_clicked)
        self.list_hf_models.verticalScrollBar().valueChanged.connect(self._on_hf_scroll)
        l.addWidget(self.list_hf_models, 3)

        h_files_top = QHBoxLayout()
        self.lbl_hf_files = QLabel("Model İçindeki Quant (.gguf) Dosyaları:")
        self.cb_hf_quant_filter = QComboBox()
        self.cb_hf_quant_filter.addItem("Tüm Quantlar", "all")
        self.cb_hf_quant_filter.addItem("Q4 (Önerilen)", "q4")
        self.cb_hf_quant_filter.addItem("Q5 / Q6 (Yüksek Kalite)", "q5_q6")
        self.cb_hf_quant_filter.addItem("Q8 (Maksimum Kalite)", "q8")
        self.cb_hf_quant_filter.addItem("IQ (Düşük Bit)", "iq")
        self.cb_hf_quant_filter.currentIndexChanged.connect(self.render_hf_files_list)
        h_files_top.addWidget(self.lbl_hf_files, 1)
        h_files_top.addWidget(self.cb_hf_quant_filter)
        l.addLayout(h_files_top)

        self.list_hf_files = QListWidget()
        self.list_hf_files.setWordWrap(True)
        self.list_hf_files.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        l.addWidget(self.list_hf_files, 2)

        self.tabs.addTab(tab, svg_icon("globe", "#7aa2f7", 14), "Hugging Face")

    def _on_hf_search_text_changed(self, text):
        self.hf_search_timer.start()

    def _on_hf_search_debounce_timeout(self):
        query = self.input_hf.text().strip()
        if len(query) >= 2:
            self.fetch_hf_models(mode="search")
        elif len(query) == 0:
            self.fetch_hf_models(mode="trending")

    def _on_hf_scroll(self, val):
        if getattr(self, "_hf_is_fetching", False) or not getattr(self, "_hf_next_url", ""):
            return
        sb = self.list_hf_models.verticalScrollBar()
        if sb.maximum() > 0 and val >= sb.maximum() * 0.80:
            self.fetch_hf_models(load_more=True)

    def fetch_hf_models(self, mode=None, load_more=False):
        if mode:
            self._hf_last_mode = mode
        else:
            mode = getattr(self, "_hf_last_mode", "trending")

        if getattr(self, "_hf_is_fetching", False):
            return

        self._hf_is_fetching = True
        query = self.input_hf.text().strip()
        author = self.cb_hf_publisher.currentData() if hasattr(self, "cb_hf_publisher") else "all"
        scale = self.cb_hf_scale.currentData() if hasattr(self, "cb_hf_scale") else "all"
        token = self.cfg.get("hf_token", "")

        if not load_more:
            self._seen_hf_ids = set()
            self._hf_next_url = ""
            self.list_hf_models.clear()
            self.list_hf_models.addItem("⏳ Hugging Face modelleri taranıyor...")

        next_url = getattr(self, "_hf_next_url", "") if load_more else ""

        self.hf_search_worker = HFSearchWorker(
            query=query,
            mode=mode,
            limit=50,
            token=token,
            author=author,
            scale_filter=scale,
            next_url=next_url
        )
        self.hf_search_worker.results_ready.connect(self.on_hf_results_ready)
        self.hf_search_worker.error_occurred.connect(self.on_hf_error)
        self.hf_search_worker.start()

    def on_hf_results_ready(self, results, next_url=""):
        self._hf_is_fetching = False
        self._hf_next_url = next_url

        if not hasattr(self, "_seen_hf_ids"):
            self._seen_hf_ids = set()

        if self.list_hf_models.count() == 1:
            first_item = self.list_hf_models.item(0)
            if not first_item.data(Qt.ItemDataRole.UserRole):
                self.list_hf_models.clear()

        if not results and self.list_hf_models.count() == 0:
            self.list_hf_models.addItem("Eşleşen model bulunamadı.")
            return

        def _fmt(n):
            if n >= 1_000_000:
                return f"{n/1_000_000:.1f}M"
            if n >= 1_000:
                return f"{n/1_000:.1f}K"
            return str(n)

        for m in results:
            full_id = m.get("id", "")
            if not full_id or full_id in self._seen_hf_ids:
                continue
            self._seen_hf_ids.add(full_id)

            if "/" in full_id:
                publisher, model_name = full_id.split("/", 1)
            else:
                publisher, model_name = "HuggingFace", full_id

            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, full_id)
            item.setSizeHint(QSize(0, 64))

            card = HFModelCardWidget(item, self.list_hf_models)
            card.setStyleSheet("""
                QFrame {
                    background: #1f2335;
                    border: 1px solid #292e42;
                    border-radius: 6px;
                }
                QFrame:hover {
                    border: 1px solid #7aa2f7;
                    background: #24283b;
                }
            """)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(10, 6, 10, 6)
            card_layout.setSpacing(3)

            caps = m.get("caps", {})
            cap_html = ""
            if caps.get("thinking"):
                cap_html += " <span style='background:#2d2042; color:#bb9af7; padding:1px 5px; border-radius:3px; font-size:10px; font-weight:bold;'>Akıl Yürütme</span>"
            if caps.get("tools"):
                cap_html += " <span style='background:#1b3242; color:#7dcfff; padding:1px 5px; border-radius:3px; font-size:10px; font-weight:bold;'>Fonksiyon</span>"
            if caps.get("vision"):
                cap_html += " <span style='background:#1f362b; color:#9ece6a; padding:1px 5px; border-radius:3px; font-size:10px; font-weight:bold;'>Görsel</span>"
            if caps.get("audio"):
                cap_html += " <span style='background:#3d2f1f; color:#ff9e64; padding:1px 5px; border-radius:3px; font-size:10px; font-weight:bold;'>Ses</span>"

            lbl_title = QLabel(f"<span style='font-size:13px; font-weight:bold; color:#c0caf5;'>{model_name}</span>{cap_html}")
            lbl_title.setStyleSheet("border: none; background: transparent;")
            lbl_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

            dl_cnt = _fmt(m.get("downloads", 0))
            likes_cnt = _fmt(m.get("likes", 0))
            scale = m.get("scale", "unknown")
            scale_str = ""
            if scale == "light":
                scale_str = " • <span style='color:#73daca;'>Hafif (&lt;8B)</span>"
            elif scale == "medium":
                scale_str = " • <span style='color:#7aa2f7;'>Dengeli (8-14B)</span>"
            elif scale == "heavy":
                scale_str = " • <span style='color:#e0af68;'>Güçlü (14-35B)</span>"
            elif scale == "massive":
                scale_str = " • <span style='color:#f7768e;'>Ağır (&gt;35B)</span>"

            meta_text = (
                f"<span style='color:#7aa2f7; font-size:11px; font-weight:bold;'>{publisher}</span>"
                f"<span style='color:#565f89; font-size:11px;'>  •  </span>"
                f"<span style='color:#9aa5ce; font-size:11px;'>İndirme: {dl_cnt}  •  Beğeni: {likes_cnt}{scale_str}</span>"
            )
            lbl_meta = QLabel(meta_text)
            lbl_meta.setStyleSheet("border: none; background: transparent;")
            lbl_meta.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

            card_layout.addWidget(lbl_title)
            card_layout.addWidget(lbl_meta)

            self.list_hf_models.addItem(item)
            self.list_hf_models.setItemWidget(item, card)

    def on_hf_error(self, err):
        self._hf_is_fetching = False
        self.list_hf_models.clear()
        self.list_hf_models.addItem(f"Hata: {err}")

    def on_hf_repo_clicked(self, item):
        repo_id = item.data(Qt.ItemDataRole.UserRole)
        if not repo_id:
            return
        self.list_hf_files.clear()
        self.list_hf_files.addItem(f"{repo_id} içindeki GGUF dosyaları ve boyutları okunuyor...")
        token = self.cfg.get("hf_token", "")
        self.hf_files_worker = HFFilesWorker(repo_id=repo_id, token=token)
        self.hf_files_worker.files_ready.connect(self.on_hf_files_ready)
        self.hf_files_worker.error_occurred.connect(lambda e: self.list_hf_files.addItem(f"Hata: {e}"))
        self.hf_files_worker.start()

    def on_hf_files_ready(self, repo_id, files):
        self._current_hf_files = files
        self.render_hf_files_list()

    def render_hf_files_list(self):
        self.list_hf_files.clear()
        files = getattr(self, "_current_hf_files", [])
        if not files:
            self.list_hf_files.addItem("Bu depoda .gguf uzantılı dosya bulunamadı.")
            return

        q_filter = self.cb_hf_quant_filter.currentData() if hasattr(self, "cb_hf_quant_filter") else "all"
        vram_tot = self.hw_info.get("total_vram_gb", 8.0)
        ram_tot = self.hw_info.get("ram_gb", 32.0)

        for f in files:
            q_name = f["quant"].upper()
            if q_filter == "q4" and not any(x in q_name for x in ["Q4_", "IQ4"]):
                continue
            elif q_filter == "q5_q6" and not any(x in q_name for x in ["Q5_", "Q6_"]):
                continue
            elif q_filter == "q8" and "Q8_" not in q_name:
                continue
            elif q_filter == "iq" and "IQ" not in q_name:
                continue

            size_gb = f.get("size_gb", 0.0)

            if size_gb <= vram_tot * 0.90:
                compat_badge = "<span style='background:#1b3b2b; color:#9ece6a; padding:2px 6px; border-radius:4px; font-size:10px; font-weight:bold; border:1px solid #9ece6a;'>GPU VRAM</span>"
                compat_tip = f"Model boyutu ({size_gb:.1f} GB), VRAM kapasitenize ({vram_tot:.1f} GB) tam sığar."
            elif size_gb <= (ram_tot * 0.85):
                compat_badge = "<span style='background:#3b361b; color:#e0af68; padding:2px 6px; border-radius:4px; font-size:10px; font-weight:bold; border:1px solid #e0af68;'>RAM Hibrit</span>"
                compat_tip = f"Model boyutu ({size_gb:.1f} GB) VRAM'i aşar ama sistem belleğinde ({ram_tot:.1f} GB RAM) rahat çalışır."
            else:
                compat_badge = "<span style='background:#3b1b24; color:#f7768e; padding:2px 6px; border-radius:4px; font-size:10px; font-weight:bold; border:1px solid #f7768e;'>Bellek Aşımı</span>"
                compat_tip = f"Model boyutu ({size_gb:.1f} GB) sistem belleğini aşabilir."

            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 58))

            row_w = QFrame()
            row_w.setFixedHeight(58)
            row_w.setStyleSheet("""
                QFrame {
                    background: #1f2335;
                    border: 1px solid #292e42;
                    border-radius: 6px;
                }
                QFrame:hover {
                    border: 1px solid #3b4261;
                    background: #24283b;
                }
            """)
            h = QHBoxLayout(row_w)
            h.setContentsMargins(10, 5, 10, 5)
            h.setSpacing(10)

            v_info = QVBoxLayout()
            v_info.setSpacing(2)
            v_info.setContentsMargins(0, 0, 0, 0)

            display_name = f.get("rel_path") or f["filename"]
            lbl_fn = QLabel(f"<span style='font-size:12px; font-weight:bold; color:#c0caf5;'>{display_name}</span>")
            lbl_fn.setStyleSheet("border: none; background: transparent;")

            sub_txt = (
                f"<span style='color:#7aa2f7; font-size:11px;'>Quant: <b>{f['quant']}</b></span>"
                f"<span style='color:#565f89; font-size:11px;'>  •  </span>"
                f"<span style='color:#73daca; font-size:11px;'>Boyut: <b>{f['size_gb']} GB</b></span>  {compat_badge}"
            )
            lbl_sub = QLabel(sub_txt)
            lbl_sub.setStyleSheet("border: none; background: transparent;")
            lbl_sub.setToolTip(compat_tip)

            v_info.addWidget(lbl_fn)
            v_info.addWidget(lbl_sub)

            btn_dl = QPushButton("İndir (4x)")
            set_btn_icon(btn_dl, "download", "#15161e", 14)
            btn_dl.setFixedSize(108, 30)
            btn_dl.setStyleSheet("""
                QPushButton {
                    background: #7aa2f7;
                    color: #15161e;
                    font-weight: bold;
                    border-radius: 4px;
                }
                QPushButton:hover {
                    background: #89b4fa;
                }
            """)
            btn_dl.clicked.connect(lambda _, file_info=f: self.start_hf_download(file_info))

            h.addLayout(v_info, 1)
            h.addWidget(btn_dl)

            self.list_hf_files.addItem(item)
            self.list_hf_files.setItemWidget(item, row_w)
