import os
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QScrollArea, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QComboBox, QSpinBox, QDoubleSpinBox,
    QSlider, QCheckBox, QLineEdit, QGroupBox, QFrame, QProgressBar,
    QFileDialog, QMessageBox
)
from core.gguf_parser import estimate_memory_usage_gb
from ui.metadata_dialog import MetadataInspectorDialog
from ui.widgets import NoWheelEventFilter
from ui.icons import svg_icon, set_btn_icon


class ConfigTabMixin:
    def init_tab_config(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tab = QWidget()
        l = QVBoxLayout(tab)
        l.setSpacing(10)

        self.lbl_model_meta_summary = QLabel()
        self.lbl_model_meta_summary.setWordWrap(True)
        self.lbl_model_meta_summary.setStyleSheet("background: #1a1e2d; border: 1px solid #292e42; border-left: 3px solid #bb9af7; color: #7dcfff; padding: 10px; border-radius: 8px; font-size: 12px;")
        l.addWidget(self.lbl_model_meta_summary)

        h_quick_actions = QHBoxLayout()
        self.btn_inspect_meta = QPushButton("GGUF Metadata && Şablon")
        set_btn_icon(self.btn_inspect_meta, "search", "#7dcfff", 15)
        self.btn_inspect_meta.setStyleSheet("background: #1f2335; border: 1px solid #3b4261; color: #7dcfff; font-weight: bold; border-radius: 6px; padding: 7px;")
        self.btn_inspect_meta.clicked.connect(self.open_metadata_inspector)

        self.btn_autotune = QPushButton("Otomatik Ayarla")
        set_btn_icon(self.btn_autotune, "zap", "#9ece6a", 15)
        self.btn_autotune.setStyleSheet("background: #1f2335; border: 1px solid #3b4261; color: #9ece6a; font-weight: bold; border-radius: 6px; padding: 7px;")
        self.btn_autotune.clicked.connect(self.autotune_for_hardware)

        self.btn_reset_meta = QPushButton("Metadataya Sıfırla")
        set_btn_icon(self.btn_reset_meta, "reset", "#e0af68", 15)
        self.btn_reset_meta.setToolTip("Bu modelin kayıtlı özel ayarlarını temizleyip GGUF metadatasına döndürür")
        self.btn_reset_meta.setStyleSheet("background: #1f2335; border: 1px solid #3b4261; color: #e0af68; font-weight: bold; border-radius: 6px; padding: 7px;")
        self.btn_reset_meta.clicked.connect(self.reset_current_model_to_metadata)

        h_quick_actions.addWidget(self.btn_inspect_meta, 1)
        h_quick_actions.addWidget(self.btn_autotune, 1)
        h_quick_actions.addWidget(self.btn_reset_meta, 1)
        l.addLayout(h_quick_actions)

        h_preset = QHBoxLayout()
        lbl_pr = QLabel("<b>Kullanım Profili:</b>")
        lbl_pr.setStyleSheet("color: #7dcfff; font-size: 12px;")
        self.cb_preset = QComboBox()
        self.cb_preset.addItem("Özel (Manuel Ayarlar)", "custom")
        self.cb_preset.addItem("Hassas Kodlama & Analiz (Deterministic)", "coding")
        self.cb_preset.addItem("Derin Akıl Yürütme (Reasoning / Qwen3 / R1)", "reasoning")
        self.cb_preset.addItem("Yaratıcı Sohbet & Rol Yapma (Creative)", "creative")
        self.cb_preset.addItem("Yapılandırılmış Çıktı & Ajan (JSON / Tool)", "json")
        self.cb_preset.currentIndexChanged.connect(self.apply_sampler_preset)
        h_preset.addWidget(lbl_pr)
        h_preset.addWidget(self.cb_preset, 1)
        l.addLayout(h_preset)

        mem_est_frame = QFrame()
        mem_est_frame.setObjectName("memEstFrame")
        mem_est_frame.setStyleSheet("""
            QFrame#memEstFrame {
                background: #1a1e2d;
                border: 1px solid #292e42;
                border-left: 3px solid #e0af68;
                border-radius: 8px;
            }
        """)
        v_est = QVBoxLayout(mem_est_frame)
        v_est.setContentsMargins(10, 8, 10, 8)
        v_est.setSpacing(6)
        self.lbl_mem_estimate = QLabel(self.t("mem_est_initial"))
        self.lbl_mem_estimate.setWordWrap(True)
        self.lbl_mem_estimate.setStyleSheet("font-size: 12px; color: #e0af68; background: transparent; border: none;")
        self.bar_mem_estimate = QProgressBar()
        self.bar_mem_estimate.setRange(0, 100)
        self.bar_mem_estimate.setValue(0)
        self.bar_mem_estimate.setFixedHeight(8)
        self.bar_mem_estimate.setTextVisible(False)
        self.bar_mem_estimate.setStyleSheet("""
            QProgressBar { background: #16161e; border: 1px solid #292e42; border-radius: 4px; }
            QProgressBar::chunk { background: #7aa2f7; border-radius: 3px; }
        """)
        v_est.addWidget(self.lbl_mem_estimate)
        v_est.addWidget(self.bar_mem_estimate)
        l.addWidget(mem_est_frame)

        self.grp_ctx = QGroupBox()
        v_ctx = QVBoxLayout(self.grp_ctx)
        h_ctx_top = QHBoxLayout()
        self.lbl_ctx_title = QLabel()
        self.spin_ctx = QSpinBox()
        self.spin_ctx.setRange(512, 1048576)
        self.spin_ctx.setSingleStep(1024)
        self.spin_ctx.setValue(8192)
        h_ctx_top.addWidget(self.lbl_ctx_title)
        h_ctx_top.addStretch()
        h_ctx_top.addWidget(self.spin_ctx)
        v_ctx.addLayout(h_ctx_top)

        self.slider_ctx = QSlider(Qt.Orientation.Horizontal)
        self.slider_ctx.setRange(512, 131072)
        self.slider_ctx.setValue(8192)
        self.slider_ctx.valueChanged.connect(self.spin_ctx.setValue)
        self.spin_ctx.valueChanged.connect(self.slider_ctx.setValue)
        v_ctx.addWidget(self.slider_ctx)

        h_ngl_top = QHBoxLayout()
        self.lbl_ngl_title = QLabel()
        self.spin_ngl = QSpinBox()
        self.spin_ngl.setRange(0, 256)
        self.spin_ngl.setValue(33)
        h_ngl_top.addWidget(self.lbl_ngl_title)
        h_ngl_top.addStretch()
        h_ngl_top.addWidget(self.spin_ngl)
        v_ctx.addLayout(h_ngl_top)

        self.slider_ngl = QSlider(Qt.Orientation.Horizontal)
        self.slider_ngl.setRange(0, 128)
        self.slider_ngl.setValue(33)
        self.slider_ngl.valueChanged.connect(self.spin_ngl.setValue)
        self.spin_ngl.valueChanged.connect(self.slider_ngl.setValue)
        v_ctx.addWidget(self.slider_ngl)

        self.chk_ctx_shift = QCheckBox("Akıllı Bağlam Kaydırma && Çökme Koruması (--context-shift)")
        self.chk_ctx_shift.setChecked(True)
        self.chk_ctx_shift.setStyleSheet("color: #9ece6a; font-weight: bold; font-size: 11px;")
        self.chk_ctx_shift.setToolTip(
            "262K veya belirlenen sınır dolduğunda motorun çökmesini/kapanmasını engeller; "
            "eski mesajları sistem yönergesini bozmadan kaydırarak (sliding window) çıkarıma kesintisiz devam eder."
        )
        v_ctx.addWidget(self.chk_ctx_shift)
        l.addWidget(self.grp_ctx)

        self.grp_kv = QGroupBox()
        grid_kv = QGridLayout(self.grp_kv)
        grid_kv.addWidget(QLabel("K Cache (-ctk):"), 0, 0)
        self.cb_cache_k = QComboBox()
        self.cb_cache_k.addItems(["f16", "bf16", "q8_0", "q5_1", "q5_0", "q4_1", "q4_0", "iq4_nl"])
        grid_kv.addWidget(self.cb_cache_k, 0, 1)

        grid_kv.addWidget(QLabel("V Cache (-ctv):"), 0, 2)
        self.cb_cache_v = QComboBox()
        self.cb_cache_v.addItems(["f16", "bf16", "q8_0", "q5_1", "q5_0", "q4_1", "q4_0", "iq4_nl"])
        grid_kv.addWidget(self.cb_cache_v, 0, 3)

        self.chk_fa = QCheckBox("Flash Attention (-fa)")
        self.chk_fa.setChecked(True)
        self.chk_offload_kv = QCheckBox()
        self.chk_offload_kv.setChecked(True)
        grid_kv.addWidget(self.chk_fa, 1, 0, 1, 2)
        grid_kv.addWidget(self.chk_offload_kv, 1, 2, 1, 2)

        self.chk_mmap = QCheckBox()
        self.chk_mmap.setChecked(True)
        self.chk_mlock = QCheckBox()
        grid_kv.addWidget(self.chk_mmap, 2, 0, 1, 2)
        grid_kv.addWidget(self.chk_mlock, 2, 2, 1, 2)

        self.chk_prompt_cache = QCheckBox("Prompt Caching (Anlık Kodlama / Snapshot)")
        self.chk_prompt_cache.setChecked(True)
        self.chk_prompt_cache.setToolTip("Cursor/Continue gibi araçlarda sistem promptunu ve kod bağlamını önbelleğe alarak ilk token gecikmesini sıfırlar.")
        grid_kv.addWidget(self.chk_prompt_cache, 3, 0, 1, 4)
        l.addWidget(self.grp_kv)

        self.grp_batch = QGroupBox()
        grid_b = QGridLayout(self.grp_batch)
        grid_b.addWidget(QLabel("CPU Threads (-t):"), 0, 0)
        self.spin_threads = QSpinBox()
        self.spin_threads.setRange(1, 128)
        self.spin_threads.setValue(max(1, (os.cpu_count() or 8) // 2))
        grid_b.addWidget(self.spin_threads, 0, 1)

        grid_b.addWidget(QLabel("Batch Threads (-tb):"), 0, 2)
        self.spin_threads_batch = QSpinBox()
        self.spin_threads_batch.setRange(1, 128)
        self.spin_threads_batch.setValue(os.cpu_count() or 8)
        grid_b.addWidget(self.spin_threads_batch, 0, 3)

        grid_b.addWidget(QLabel("Eval Batch (-b):"), 1, 0)
        self.spin_batch = QSpinBox()
        self.spin_batch.setRange(32, 16384)
        self.spin_batch.setSingleStep(256)
        self.spin_batch.setValue(2048)
        grid_b.addWidget(self.spin_batch, 1, 1)

        grid_b.addWidget(QLabel("Micro Batch (-ub):"), 1, 2)
        self.spin_ubatch = QSpinBox()
        self.spin_ubatch.setRange(32, 8192)
        self.spin_ubatch.setSingleStep(128)
        self.spin_ubatch.setValue(512)
        grid_b.addWidget(self.spin_ubatch, 1, 3)

        self.lbl_parallel = QLabel()
        grid_b.addWidget(self.lbl_parallel, 2, 0)
        self.spin_parallel = QSpinBox()
        self.spin_parallel.setRange(1, 32)
        self.spin_parallel.setValue(1)
        grid_b.addWidget(self.spin_parallel, 2, 1)

        self.chk_cont_batch = QCheckBox("Continuous Batching (-cb)")
        self.chk_cont_batch.setChecked(True)
        grid_b.addWidget(self.chk_cont_batch, 2, 2, 1, 2)

        grid_b.addWidget(QLabel("RoPE Freq Base:"), 3, 0)
        self.spin_rope_base = QDoubleSpinBox()
        self.spin_rope_base.setRange(0.0, 100000000.0)
        self.spin_rope_base.setDecimals(1)
        self.spin_rope_base.setValue(10000.0)
        grid_b.addWidget(self.spin_rope_base, 3, 1)

        grid_b.addWidget(QLabel("RoPE Scale:"), 3, 2)
        self.spin_rope_scale = QDoubleSpinBox()
        self.spin_rope_scale.setRange(0.0, 128.0)
        self.spin_rope_scale.setDecimals(2)
        self.spin_rope_scale.setValue(1.0)
        grid_b.addWidget(self.spin_rope_scale, 3, 3)
        l.addWidget(self.grp_batch)

        self.grp_spec = QGroupBox()
        v_spec = QVBoxLayout(self.grp_spec)
        h_effort = QHBoxLayout()
        self.lbl_effort = QLabel()
        self.cb_thinking_effort = QComboBox()
        eff_list = self.t("eff_items")
        if isinstance(eff_list, list):
            self.cb_thinking_effort.addItems([str(x) for x in eff_list])
        else:
            self.cb_thinking_effort.addItems(["Kapalı", "Düşük (Low)", "Orta (Medium)", "Yüksek (High)", "Özel Bütçe"])
        self.cb_thinking_effort.setEnabled(False)
        self.cb_thinking_effort.currentIndexChanged.connect(lambda idx: self.spin_thinking_tokens.setEnabled(idx == 4))
        h_effort.addWidget(self.lbl_effort)
        h_effort.addWidget(self.cb_thinking_effort)

        self.lbl_custom_budget = QLabel()
        self.spin_thinking_tokens = QSpinBox()
        self.spin_thinking_tokens.setRange(0, 65536)
        self.spin_thinking_tokens.setSingleStep(512)
        self.spin_thinking_tokens.setEnabled(False)
        h_effort.addWidget(self.lbl_custom_budget)
        h_effort.addWidget(self.spin_thinking_tokens)
        v_spec.addLayout(h_effort)

        self.chk_mtp = QCheckBox()
        self.chk_mtp.setEnabled(True)
        v_spec.addWidget(self.chk_mtp)

        h_draft = QHBoxLayout()
        self.chk_enable_draft = QCheckBox()
        self.btn_draft_pick = QPushButton()
        set_btn_icon(self.btn_draft_pick, "folder", "#7aa2f7", 14)
        self.btn_draft_pick.setEnabled(False)
        self.btn_draft_pick.clicked.connect(self.choose_draft_model)
        self.lbl_draft_file = QLabel("Yok")
        self.spin_draft_max = QSpinBox()
        self.spin_draft_max.setRange(1, 32)
        self.spin_draft_max.setValue(4)
        self.spin_draft_max.setEnabled(False)
        h_draft.addWidget(self.chk_enable_draft)
        h_draft.addWidget(self.btn_draft_pick)
        h_draft.addWidget(self.lbl_draft_file)
        h_draft.addStretch()
        h_draft.addWidget(QLabel("Draft Max:"))
        h_draft.addWidget(self.spin_draft_max)
        v_spec.addLayout(h_draft)

        self.chk_enable_draft.toggled.connect(lambda c: (self.btn_draft_pick.setEnabled(c), self.spin_draft_max.setEnabled(c)))
        l.addWidget(self.grp_spec)

        self.grp_samp = QGroupBox()
        grid_s = QGridLayout(self.grp_samp)
        self.lbl_temp_title = QLabel()
        grid_s.addWidget(self.lbl_temp_title, 0, 0)
        self.spin_temp = QDoubleSpinBox()
        self.spin_temp.setRange(0.0, 3.0)
        self.spin_temp.setSingleStep(0.05)
        self.spin_temp.setValue(0.70)
        grid_s.addWidget(self.spin_temp, 0, 1)

        grid_s.addWidget(QLabel("Top-K:"), 0, 2)
        self.spin_topk = QSpinBox()
        self.spin_topk.setRange(0, 500)
        self.spin_topk.setValue(40)
        grid_s.addWidget(self.spin_topk, 0, 3)

        grid_s.addWidget(QLabel("Top-P:"), 1, 0)
        self.spin_topp = QDoubleSpinBox()
        self.spin_topp.setRange(0.0, 1.0)
        self.spin_topp.setSingleStep(0.05)
        self.spin_topp.setValue(0.90)
        grid_s.addWidget(self.spin_topp, 1, 1)

        grid_s.addWidget(QLabel("Min-P:"), 1, 2)
        self.spin_minp = QDoubleSpinBox()
        self.spin_minp.setRange(0.0, 1.0)
        self.spin_minp.setSingleStep(0.01)
        self.spin_minp.setValue(0.05)
        grid_s.addWidget(self.spin_minp, 1, 3)

        grid_s.addWidget(QLabel("Repeat Penalty:"), 2, 0)
        self.spin_rep_pen = QDoubleSpinBox()
        self.spin_rep_pen.setRange(1.0, 2.5)
        self.spin_rep_pen.setSingleStep(0.05)
        self.spin_rep_pen.setValue(1.10)
        grid_s.addWidget(self.spin_rep_pen, 2, 1)

        grid_s.addWidget(QLabel("Repeat Last N:"), 2, 2)
        self.spin_rep_n = QSpinBox()
        self.spin_rep_n.setRange(-1, 2048)
        self.spin_rep_n.setValue(64)
        grid_s.addWidget(self.spin_rep_n, 2, 3)

        grid_s.addWidget(QLabel("Presence Pen:"), 3, 0)
        self.spin_pres_pen = QDoubleSpinBox()
        self.spin_pres_pen.setRange(-2.0, 2.0)
        self.spin_pres_pen.setSingleStep(0.1)
        self.spin_pres_pen.setValue(0.0)
        grid_s.addWidget(self.spin_pres_pen, 3, 1)

        grid_s.addWidget(QLabel("Frequency Pen:"), 3, 2)
        self.spin_freq_pen = QDoubleSpinBox()
        self.spin_freq_pen.setRange(-2.0, 2.0)
        self.spin_freq_pen.setSingleStep(0.1)
        self.spin_freq_pen.setValue(0.0)
        grid_s.addWidget(self.spin_freq_pen, 3, 3)

        grid_s.addWidget(QLabel("Mirostat:"), 4, 0)
        self.cb_mirostat = QComboBox()
        self.cb_mirostat.addItems(["0 (Off)", "1 (v1)", "2 (v2)"])
        grid_s.addWidget(self.cb_mirostat, 4, 1)

        self.lbl_seed_title = QLabel()
        grid_s.addWidget(self.lbl_seed_title, 4, 2)
        self.spin_seed = QSpinBox()
        self.spin_seed.setRange(-1, 999999999)
        self.spin_seed.setValue(-1)
        grid_s.addWidget(self.spin_seed, 4, 3)
        l.addWidget(self.grp_samp)

        self.grp_adv_samp = QGroupBox("6. Gelişmiş Samplers (DRY, XTC, Dynamic Temp, YaRN && MoE)")
        grid_as = QGridLayout(self.grp_adv_samp)

        grid_as.addWidget(QLabel("DRY Multiplier:"), 0, 0)
        self.spin_dry_mult = QDoubleSpinBox()
        self.spin_dry_mult.setRange(0.0, 5.0)
        self.spin_dry_mult.setSingleStep(0.1)
        self.spin_dry_mult.setValue(0.0)
        grid_as.addWidget(self.spin_dry_mult, 0, 1)

        grid_as.addWidget(QLabel("DRY Base:"), 0, 2)
        self.spin_dry_base = QDoubleSpinBox()
        self.spin_dry_base.setRange(1.0, 4.0)
        self.spin_dry_base.setSingleStep(0.25)
        self.spin_dry_base.setValue(1.75)
        grid_as.addWidget(self.spin_dry_base, 0, 3)

        grid_as.addWidget(QLabel("XTC Probability:"), 1, 0)
        self.spin_xtc_prob = QDoubleSpinBox()
        self.spin_xtc_prob.setRange(0.0, 1.0)
        self.spin_xtc_prob.setSingleStep(0.05)
        self.spin_xtc_prob.setValue(0.0)
        grid_as.addWidget(self.spin_xtc_prob, 1, 1)

        grid_as.addWidget(QLabel("XTC Threshold:"), 1, 2)
        self.spin_xtc_thresh = QDoubleSpinBox()
        self.spin_xtc_thresh.setRange(0.0, 1.0)
        self.spin_xtc_thresh.setSingleStep(0.05)
        self.spin_xtc_thresh.setValue(0.10)
        grid_as.addWidget(self.spin_xtc_thresh, 1, 3)

        grid_as.addWidget(QLabel("Dynatemp Range:"), 2, 0)
        self.spin_dynatemp = QDoubleSpinBox()
        self.spin_dynatemp.setRange(0.0, 2.0)
        self.spin_dynatemp.setSingleStep(0.05)
        self.spin_dynatemp.setValue(0.0)
        grid_as.addWidget(self.spin_dynatemp, 2, 1)

        grid_as.addWidget(QLabel("Typical-P:"), 2, 2)
        self.spin_typical = QDoubleSpinBox()
        self.spin_typical.setRange(0.0, 1.0)
        self.spin_typical.setSingleStep(0.05)
        self.spin_typical.setValue(1.0)
        grid_as.addWidget(self.spin_typical, 2, 3)

        grid_as.addWidget(QLabel("RoPE Scaling:"), 3, 0)
        self.cb_rope_scaling = QComboBox()
        self.cb_rope_scaling.addItems(["Auto (Varsayılan)", "none", "linear", "yarn"])
        self.cb_rope_scaling.currentIndexChanged.connect(self.on_rope_scaling_changed)
        grid_as.addWidget(self.cb_rope_scaling, 3, 1)

        grid_as.addWidget(QLabel("YaRN Ext Factor:"), 3, 2)
        self.spin_yarn_ext = QDoubleSpinBox()
        self.spin_yarn_ext.setRange(-1.0, 16.0)
        self.spin_yarn_ext.setSingleStep(0.5)
        self.spin_yarn_ext.setValue(-1.0)
        grid_as.addWidget(self.spin_yarn_ext, 3, 3)
        l.addWidget(self.grp_adv_samp)

        self.grp_cli = QGroupBox("7. Chat Template Override && Ekstra CLI Parametreleri")
        v_cli = QVBoxLayout(self.grp_cli)

        h_tpl = QHBoxLayout()
        h_tpl.addWidget(QLabel("Chat Template Şablonu:"))
        self.cb_chat_template = QComboBox()
        self.cb_chat_template.addItems([
            "Otomatik (Modelin Gömülü Jinja Şablonu)",
            "chatml", "llama3", "deepseek", "deepseek3", "qwen2", "gemma", "mistral-v3", "command-r"
        ])
        h_tpl.addWidget(self.cb_chat_template, 1)
        v_cli.addLayout(h_tpl)

        h_custom_flags = QHBoxLayout()
        h_custom_flags.addWidget(QLabel("Ekstra Özel Argümanlar:"))
        self.input_custom_flags = QLineEdit()
        self.input_custom_flags.setPlaceholderText("Örn: --override-kv llama.expert_used_count=int:4 --no-context-shift")
        h_custom_flags.addWidget(self.input_custom_flags, 1)
        v_cli.addLayout(h_custom_flags)
        l.addWidget(self.grp_cli)

        self.spin_ctx.valueChanged.connect(self.recalculate_memory_estimate)
        self.spin_ngl.valueChanged.connect(self.recalculate_memory_estimate)
        self.cb_cache_k.currentIndexChanged.connect(self.recalculate_memory_estimate)
        self.cb_cache_v.currentIndexChanged.connect(self.recalculate_memory_estimate)
        self.chk_offload_kv.toggled.connect(self.recalculate_memory_estimate)

        # Fare Tekerleği Koruma Filtresi
        self._wheel_filter = NoWheelEventFilter(self)
        wheel_widgets = [
            self.spin_ctx, self.spin_ngl, self.spin_threads, self.spin_threads_batch,
            self.spin_batch, self.spin_ubatch, self.spin_parallel, self.spin_rope_base,
            self.spin_rope_scale, self.spin_temp, self.spin_topk, self.spin_topp,
            self.spin_minp, self.spin_rep_pen, self.spin_rep_n, self.spin_pres_pen,
            self.spin_freq_pen, self.spin_seed, self.spin_dry_mult, self.spin_dry_base,
            self.spin_xtc_prob, self.spin_xtc_thresh, self.spin_dynatemp, self.spin_typical,
            self.spin_yarn_ext, self.cb_cache_k, self.cb_cache_v, self.cb_rope_scaling,
            self.cb_chat_template, self.cb_mirostat, self.cb_preset
        ]
        for w in wheel_widgets:
            if w:
                w.installEventFilter(self._wheel_filter)

        # Ayar değiştiğinde otomatik kaydet
        auto_save = lambda *args: self.save_current_model_custom_config()
        for spin in (
            self.spin_ctx, self.spin_ngl, self.spin_temp, self.spin_topp, self.spin_minp,
            self.spin_topk, self.spin_threads, self.spin_threads_batch, self.spin_batch,
            self.spin_ubatch, self.spin_parallel, self.spin_rope_base, self.spin_rope_scale,
            self.spin_rep_pen, self.spin_rep_n, self.spin_pres_pen, self.spin_freq_pen,
            self.spin_seed, self.spin_dry_mult, self.spin_dry_base, self.spin_xtc_prob,
            self.spin_xtc_thresh, self.spin_dynatemp, self.spin_typical, self.spin_yarn_ext,
            self.spin_thinking_tokens, self.spin_draft_max
        ):
            spin.valueChanged.connect(auto_save)
        for cb in (self.cb_cache_k, self.cb_cache_v, self.cb_mirostat, self.cb_chat_template, self.cb_thinking_effort):
            cb.currentIndexChanged.connect(auto_save)
        for chk in (self.chk_ctx_shift, self.chk_fa, self.chk_offload_kv, self.chk_mmap, self.chk_mlock, self.chk_prompt_cache, self.chk_cont_batch, self.chk_mtp, self.chk_enable_draft):
            chk.toggled.connect(auto_save)
        self.input_custom_flags.editingFinished.connect(auto_save)

        l.addStretch()
        scroll.setWidget(tab)
        self.tabs.addTab(scroll, svg_icon("sliders", "#7aa2f7", 14), "Model Ayarları")

    def open_metadata_inspector(self):
        if not self.active_model_info:
            QMessageBox.information(self, "Linux Tray AI", "Lütfen önce Modeller sekmesinden bir model seçin.")
            return
        dlg = MetadataInspectorDialog(self, self.active_model_info)
        dlg.exec()

    def autotune_for_hardware(self):
        if not self.active_model_info:
            QMessageBox.information(self, "Linux Tray AI", "Lütfen önce Modeller sekmesinden bir model seçin.")
            return
        info = self.active_model_info
        layers = info.get("total_layers", 32)
        max_ctx = info.get("max_context", 8192)
        size_gb = info.get("size_gb", 4.0)
        ram_gb = self.hw_info.get("ram_gb", 16.0)

        self.slider_ngl.setValue(layers)
        if ram_gb >= 64:
            self.slider_ctx.setValue(min(max_ctx, 65536 if size_gb < 35 else 32768))
            self.cb_cache_k.setCurrentText("q8_0")
            self.cb_cache_v.setCurrentText("q8_0")
        elif ram_gb >= 32:
            self.slider_ctx.setValue(min(max_ctx, 32768 if size_gb < 20 else 16384))
            self.cb_cache_k.setCurrentText("q8_0")
            self.cb_cache_v.setCurrentText("q8_0")
        else:
            self.slider_ctx.setValue(min(max_ctx, 8192))
            self.cb_cache_k.setCurrentText("q4_0")
            self.cb_cache_v.setCurrentText("q4_0")

        self.chk_fa.setChecked(True)
        self.chk_cont_batch.setChecked(True)
        self.chk_mmap.setChecked(True)
        self.recalculate_memory_estimate()

    def apply_sampler_preset(self, index):
        key = self.cb_preset.currentData()
        if key == "coding":
            self.spin_temp.setValue(0.15)
            self.spin_topp.setValue(0.80)
            self.spin_minp.setValue(0.05)
            self.spin_topk.setValue(20)
            self.spin_rep_pen.setValue(1.05)
            self.spin_dry_mult.setValue(0.0)
            self.spin_xtc_prob.setValue(0.0)
        elif key == "reasoning":
            self.spin_temp.setValue(0.60)
            self.spin_topp.setValue(0.95)
            self.spin_minp.setValue(0.00)
            self.spin_topk.setValue(20)
            self.spin_rep_pen.setValue(1.00)
            self.spin_dry_mult.setValue(0.0)
            self.spin_xtc_prob.setValue(0.0)
        elif key == "creative":
            self.spin_temp.setValue(0.85)
            self.spin_topp.setValue(0.92)
            self.spin_minp.setValue(0.07)
            self.spin_topk.setValue(40)
            self.spin_rep_pen.setValue(1.15)
            self.spin_dry_mult.setValue(0.80)
            self.spin_xtc_prob.setValue(0.10)
        elif key == "json":
            self.spin_temp.setValue(0.00)
            self.spin_topp.setValue(1.00)
            self.spin_minp.setValue(0.00)
            self.spin_topk.setValue(0)
            self.spin_rep_pen.setValue(1.00)
            self.spin_dry_mult.setValue(0.0)
            self.spin_xtc_prob.setValue(0.0)

    def recalculate_memory_estimate(self):
        if not self.active_model_info:
            return
        kv_target = self.cb_kv_placement.currentData() if hasattr(self, "cb_kv_placement") else "gpu"
        kv_on_gpu = (kv_target != "ram") and self.chk_offload_kv.isChecked()
        est = estimate_memory_usage_gb(
            self.active_model_info,
            self.spin_ctx.value(),
            self.spin_ngl.value(),
            self.cb_cache_k.currentText(),
            self.cb_cache_v.currentText(),
            kv_on_gpu=kv_on_gpu
        )
        sys_ram = max(1.0, self.hw_info.get("ram_gb", 32.0))
        pct = min(100, int((est["total_gb"] / sys_ram) * 100))
        self.bar_mem_estimate.setValue(pct)

        if pct < 75:
            status_icon = self.t("status_fits")
        elif pct < 92:
            status_icon = self.t("status_borderline")
        else:
            status_icon = self.t("status_insufficient")

        self.lbl_mem_estimate.setText(
            self.t("mem_est_format").format(
                total=est["total_gb"],
                model=self.active_model_info["size_gb"],
                kv=est["kv_gb"],
                status=status_icon,
                pct=pct
            )
        )

    def choose_draft_model(self):
        last_dir = self.cfg.get("last_folder", os.path.expanduser("~"))
        f, _ = QFileDialog.getOpenFileName(self, "Draft Model (.gguf)", last_dir, "GGUF (*.gguf)")
        if f:
            self.selected_draft_path = f
            self.lbl_draft_file.setText(os.path.basename(f))

    def on_rope_scaling_changed(self):
        if not self.active_model_info:
            return
        scaling_type = self.cb_rope_scaling.currentText().lower()
        base_ctx = self.active_model_info.get("base_context", self.active_model_info.get("max_context", 4096))
        scale = self.spin_rope_scale.value()

        is_scaling_active = ("yarn" in scaling_type or "linear" in scaling_type)

        if is_scaling_active:
            mult = max(scale, 4.0) if scale > 1.0 else 4.0
            target_max = min(1048576, max(int(base_ctx * mult), 262144))
        else:
            target_max = base_ctx
            if self.spin_ctx.value() > base_ctx:
                self.spin_ctx.setValue(base_ctx)
                self.slider_ctx.setValue(base_ctx)

        self.slider_ctx.setRange(512, target_max)
        self.spin_ctx.setRange(512, target_max)
        self.recalculate_memory_estimate()
        if hasattr(self, "save_model_full_config"):
            self.save_model_full_config()
