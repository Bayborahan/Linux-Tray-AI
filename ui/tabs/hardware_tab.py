import os
import psutil
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QScrollArea, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QComboBox, QDoubleSpinBox, QSlider,
    QGroupBox, QFrame, QProgressBar
)
from core.hardware import get_system_hardware, read_gpu_vram_used_gb
from ui.icons import svg_icon


class HardwareTabMixin:
    def init_tab_hardware(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tab = QWidget()
        l = QVBoxLayout(tab)
        l.setSpacing(10)

        engine_bin = os.path.join(self.user_engines_dir, "llama-server")
        if not os.path.exists(engine_bin):
            engine_bin = os.path.join(self.base_dir, "engines", "llama-server")
        self.hw_info = get_system_hardware(engine_bin)

        cpu_card = QFrame()
        cpu_card.setStyleSheet("background: #1f2335; border: 1px solid #292e42; border-radius: 8px; padding: 8px;")
        v_cpu = QVBoxLayout(cpu_card)
        self.lbl_hw_cpu_ok = QLabel()
        lbl_c2 = QLabel(f"{self.hw_info['cpu_name']}")
        lbl_c2.setWordWrap(True)
        badges = " ".join([f"<span style='background:#292e42; padding:2px 6px; border-radius:4px; font-size:11px;'>{b}</span>" for b in [self.hw_info["cpu_arch"]] + self.hw_info["cpu_flags"]])
        self.lbl_hw_isa = QLabel(badges)
        self.lbl_hw_isa.setWordWrap(True)
        v_cpu.addWidget(self.lbl_hw_cpu_ok)
        v_cpu.addWidget(lbl_c2)
        v_cpu.addWidget(self.lbl_hw_isa)
        l.addWidget(cpu_card)

        mem_card = QFrame()
        mem_card.setStyleSheet("background: #1f2335; border: 1px solid #292e42; border-radius: 8px; padding: 8px;")
        h_mem = QHBoxLayout(mem_card)
        self.lbl_hw_ram = QLabel()
        self.lbl_hw_vram = QLabel()
        h_mem.addWidget(self.lbl_hw_ram)
        h_mem.addWidget(self.lbl_hw_vram)
        l.addWidget(mem_card)

        self.grp_gpus = QGroupBox()
        v_gpus = QVBoxLayout(self.grp_gpus)
        v_gpus.setSpacing(8)
        v_gpus.setContentsMargins(10, 12, 10, 10)

        grid_ctrl = QGridLayout()
        grid_ctrl.setSpacing(10)
        grid_ctrl.setContentsMargins(0, 0, 0, 0)

        v_box_split = QVBoxLayout()
        v_box_split.setSpacing(3)
        self.lbl_hw_split = QLabel("Dağıtım Stratejisi:")
        self.lbl_hw_split.setStyleSheet("font-size: 11px; color: #a9b1d6; font-weight: bold;")
        self.cb_split_mode = QComboBox()
        self.cb_split_mode.addItem("Katman Bölme (Layer Split)", "layer")
        self.cb_split_mode.addItem("Satır Bölme (Row Split / Tensor Parallel)", "row")
        self.cb_split_mode.addItem("Tek GPU (Single GPU)", "none")
        self.cb_split_mode.currentIndexChanged.connect(self._update_multi_gpu_preview)
        v_box_split.addWidget(self.lbl_hw_split)
        v_box_split.addWidget(self.cb_split_mode)
        grid_ctrl.addLayout(v_box_split, 0, 0)

        v_box_main = QVBoxLayout()
        v_box_main.setSpacing(3)
        lbl_main = QLabel("Birincil Kart (--main-gpu):")
        lbl_main.setStyleSheet("font-size: 11px; color: #bb9af7; font-weight: bold;")
        self.cb_main_gpu = QComboBox()
        for g in self.hw_info.get("gpus", []):
            label = f"GPU {g['id']}: {g['name'][:20]}"
            if g.get("is_igpu"):
                label += " (iGPU)"
            self.cb_main_gpu.addItem(label, str(g["id"]))

        saved_main_gid = str(self.cfg.get("main_gpu_id", "0"))
        idx_mg = self.cb_main_gpu.findData(saved_main_gid)
        if idx_mg >= 0:
            self.cb_main_gpu.setCurrentIndex(idx_mg)
        self.cb_main_gpu.currentIndexChanged.connect(self._on_main_gpu_changed)
        v_box_main.addWidget(lbl_main)
        v_box_main.addWidget(self.cb_main_gpu)
        grid_ctrl.addLayout(v_box_main, 0, 1)

        v_box_calc = QVBoxLayout()
        v_box_calc.setSpacing(3)
        lbl_calc = QLabel("Oranlama Yöntemi:")
        lbl_calc.setStyleSheet("font-size: 11px; color: #a9b1d6; font-weight: bold;")
        self.cb_split_calc = QComboBox()
        self.cb_split_calc.addItem(svg_icon("brain", "#bb9af7", 13), "Akıllı Usable VRAM (Rezerv Düşülmüş)", "auto")
        self.cb_split_calc.addItem(svg_icon("sliders", "#7aa2f7", 13), "Manuel Oran / Katman Belirleme", "manual")
        saved_calc = self.cfg.get("split_calc_mode", "auto")
        idx_calc = self.cb_split_calc.findData(saved_calc)
        if idx_calc >= 0:
            self.cb_split_calc.setCurrentIndex(idx_calc)
        self.cb_split_calc.currentIndexChanged.connect(self._on_split_calc_changed)
        v_box_calc.addWidget(lbl_calc)
        v_box_calc.addWidget(self.cb_split_calc)
        grid_ctrl.addLayout(v_box_calc, 1, 0)

        v_box_kv = QVBoxLayout()
        v_box_kv.setSpacing(3)
        lbl_kv = QLabel("KV Cache Konumu:")
        lbl_kv.setStyleSheet("font-size: 11px; color: #7dcfff; font-weight: bold;")
        self.cb_kv_placement = QComboBox()
        self.cb_kv_placement.addItem(svg_icon("zap", "#73daca", 13), "GPU VRAM (En Hızlı)", "gpu")
        self.cb_kv_placement.addItem(svg_icon("hard-drive", "#e0af68", 13), "Sistem RAM'i (-nkvo / Devasa Bağlam)", "ram")
        saved_kv = self.cfg.get("kv_placement", "gpu")
        idx_kv = self.cb_kv_placement.findData(saved_kv)
        if idx_kv >= 0:
            self.cb_kv_placement.setCurrentIndex(idx_kv)
        self.cb_kv_placement.currentIndexChanged.connect(self._on_kv_placement_changed)
        v_box_kv.addWidget(lbl_kv)
        v_box_kv.addWidget(self.cb_kv_placement)
        grid_ctrl.addLayout(v_box_kv, 1, 1)

        v_gpus.addLayout(grid_ctrl)

        self.frame_gpu_ratio = QFrame()
        self.frame_gpu_ratio.setStyleSheet("background: #16161e; border: 1px solid #3b4261; border-radius: 6px; padding: 6px;")
        v_ratio = QVBoxLayout(self.frame_gpu_ratio)
        v_ratio.setContentsMargins(8, 6, 8, 6)
        v_ratio.setSpacing(4)

        self.lbl_gpu_ratio_title = QLabel("<b>Katman Dağıtım Matrisi:</b> Hesaplanıyor...")
        self.lbl_gpu_ratio_title.setWordWrap(True)
        self.lbl_gpu_ratio_title.setStyleSheet("color: #7dcfff; font-size: 11px;")
        v_ratio.addWidget(self.lbl_gpu_ratio_title)

        self.slider_gpu_ratio = QSlider(Qt.Orientation.Horizontal)
        self.slider_gpu_ratio.setRange(5, 95)
        saved_ratio = self.cfg.get("gpu_split_ratio", 50)
        self.slider_gpu_ratio.setValue(saved_ratio)
        self.slider_gpu_ratio.valueChanged.connect(self._on_gpu_ratio_changed)
        v_ratio.addWidget(self.slider_gpu_ratio)

        v_gpus.addWidget(self.frame_gpu_ratio)

        self.gpu_vram_widgets = {}
        self.gpu_headroom_spins = {}
        self.gpu_card_titles = {}
        saved_gpu_states = self.cfg.get("enabled_gpus", {})
        saved_headrooms = self.cfg.get("gpu_headroom", {})

        for g in self.hw_info.get("gpus", []):
            dev_id = str(g["id"])
            card_row = QFrame()
            card_row.setStyleSheet("""
                QFrame {
                    background: #1f2335;
                    border: 1px solid #292e42;
                    border-radius: 8px;
                    padding: 4px;
                }
            """)
            v_card = QVBoxLayout(card_row)
            v_card.setContentsMargins(10, 8, 10, 8)
            v_card.setSpacing(6)

            h_top = QHBoxLayout()
            lbl_title = QLabel()
            lbl_title.setWordWrap(True)
            self.gpu_card_titles[dev_id] = (lbl_title, g)

            btn_toggle = QPushButton()
            btn_toggle.setCheckable(True)
            btn_toggle.setFixedSize(85, 28)
            is_on = saved_gpu_states.get(dev_id, True)
            btn_toggle.setChecked(is_on)
            self._update_gpu_btn_style(btn_toggle, is_on)
            btn_toggle.toggled.connect(lambda checked, b=btn_toggle, d=dev_id: self._on_gpu_toggled(b, d, checked))
            self.gpu_toggles[g["id"]] = btn_toggle

            h_top.addWidget(lbl_title, 1)
            h_top.addWidget(btn_toggle)
            v_card.addLayout(h_top)

            h_res = QHBoxLayout()
            lbl_res_tag = QLabel("Masaüstü Rezervi:")
            lbl_res_tag.setStyleSheet("color: #a9b1d6; font-size: 11px;")
            h_res.addWidget(lbl_res_tag)

            spin_headroom = QDoubleSpinBox()
            spin_headroom.setRange(0.0, 32.0)
            spin_headroom.setSingleStep(0.5)
            def_hr = 4.0 if g.get("is_igpu") else 2.5
            spin_headroom.setValue(float(saved_headrooms.get(dev_id, def_hr)))
            spin_headroom.valueChanged.connect(lambda val, d=dev_id: self._on_headroom_changed(d, val))
            self.gpu_headroom_spins[dev_id] = spin_headroom
            h_res.addWidget(spin_headroom)

            h_res.addSpacing(10)
            lbl_usable = QLabel()
            lbl_usable.setStyleSheet("color: #7dcfff; font-size: 11px; font-weight: bold;")
            h_res.addWidget(lbl_usable, 1)
            v_card.addLayout(h_res)

            h_vram_txt = QHBoxLayout()
            lbl_vram_stat = QLabel(f"VRAM Kullanımı: <b>0.00 / {g['vram_gb']:.2f} GB</b> (%0.0)")
            lbl_vram_stat.setStyleSheet("color: #73daca; font-size: 11px;")
            h_vram_txt.addWidget(lbl_vram_stat)
            h_vram_txt.addStretch()
            v_card.addLayout(h_vram_txt)

            bar_vram = QProgressBar()
            bar_vram.setRange(0, 100)
            bar_vram.setValue(0)
            bar_vram.setFixedHeight(8)
            bar_vram.setTextVisible(False)
            bar_vram.setStyleSheet("""
                QProgressBar { background: #16161e; border-radius: 4px; border: 1px solid #292e42; }
                QProgressBar::chunk { background: #7aa2f7; border-radius: 3px; }
            """)
            v_card.addWidget(bar_vram)

            self.gpu_vram_widgets[g["id"]] = {
                "bar": bar_vram,
                "label": lbl_vram_stat,
                "lbl_usable": lbl_usable,
                "total_gb": max(0.5, g["vram_gb"]),
                "drm_card": g.get("drm_card", g["id"]),
                "is_igpu": g.get("is_igpu", False),
                "is_nvidia": g.get("is_nvidia", False),
                "dev_name": g.get("name", "")
            }

            v_gpus.addWidget(card_row)

        l.addWidget(self.grp_gpus)
        self._refresh_gpu_card_titles()
        self._update_multi_gpu_preview()

        self.grp_mon = QGroupBox()
        grid_mon = QGridLayout(self.grp_mon)
        grid_mon.setContentsMargins(10, 10, 10, 10)
        grid_mon.setSpacing(8)

        self.lbl_mon_ram = QLabel(f"Sistem RAM: <b>0.00 / {self.hw_info['ram_gb']} GB</b> (%0)")
        self.lbl_mon_ram.setStyleSheet("font-size: 11px; color: #c0caf5;")
        self.bar_mon_ram = QProgressBar()
        self.bar_mon_ram.setRange(0, 100)
        self.bar_mon_ram.setFixedHeight(8)
        self.bar_mon_ram.setTextVisible(False)
        self.bar_mon_ram.setStyleSheet("QProgressBar { background: #16161e; border-radius: 4px; } QProgressBar::chunk { background: #7aa2f7; border-radius: 3px; }")

        grid_mon.addWidget(self.lbl_mon_ram, 0, 0)
        grid_mon.addWidget(self.bar_mon_ram, 1, 0)

        self.lbl_mon_cpu = QLabel("İşlemci (CPU) Yükü: <b>%0.0</b>")
        self.lbl_mon_cpu.setStyleSheet("font-size: 11px; color: #c0caf5;")
        self.bar_mon_cpu = QProgressBar()
        self.bar_mon_cpu.setRange(0, 100)
        self.bar_mon_cpu.setFixedHeight(8)
        self.bar_mon_cpu.setTextVisible(False)
        self.bar_mon_cpu.setStyleSheet("QProgressBar { background: #16161e; border-radius: 4px; } QProgressBar::chunk { background: #bb9af7; border-radius: 3px; }")

        grid_mon.addWidget(self.lbl_mon_cpu, 0, 1)
        grid_mon.addWidget(self.bar_mon_cpu, 1, 1)

        l.addWidget(self.grp_mon)
        l.addStretch()
        scroll.setWidget(tab)
        self.tabs.addTab(scroll, svg_icon("cpu", "#7aa2f7", 14), "Donanım")

    def _refresh_gpu_card_titles(self):
        sel_main = str(self.cb_main_gpu.currentData()) if hasattr(self, "cb_main_gpu") else "0"
        for dev_id, (lbl, g) in getattr(self, "gpu_card_titles", {}).items():
            is_main = (dev_id == sel_main)
            main_badge = " <span style='background:#2d2042; color:#bb9af7; padding:2px 6px; border-radius:4px; font-size:10px; font-weight:bold; border:1px solid #bb9af7;'>Birincil</span>" if is_main else ""
            lbl.setText(
                f"<b>{g['name']}</b>{main_badge} "
                f"<span style='background:#24283b; color:#7aa2f7; padding:2px 6px; border-radius:4px; font-size:11px; border:1px solid #3b4261;'>{g['backend']} (ID: {g['id']})</span>"
            )

    def _on_main_gpu_changed(self):
        mid = self.cb_main_gpu.currentData()
        self.cfg["main_gpu_id"] = mid
        self.save_app_config()
        self._refresh_gpu_card_titles()
        self._update_multi_gpu_preview()

    def _on_split_calc_changed(self):
        m = self.cb_split_calc.currentData()
        self.cfg["split_calc_mode"] = m
        self.save_app_config()
        self.slider_gpu_ratio.setEnabled(m == "manual")
        self._update_multi_gpu_preview()

    def _on_kv_placement_changed(self):
        kv = self.cb_kv_placement.currentData()
        self.cfg["kv_placement"] = kv
        self.save_app_config()
        if hasattr(self, "recalculate_memory_estimate"):
            self.recalculate_memory_estimate()

    def _on_headroom_changed(self, dev_id, val):
        if "gpu_headroom" not in self.cfg:
            self.cfg["gpu_headroom"] = {}
        self.cfg["gpu_headroom"][dev_id] = val
        self.save_app_config()
        self._update_multi_gpu_preview()

    def _update_multi_gpu_preview(self):
        active_gids = [str(gid) for gid, btn in getattr(self, "gpu_toggles", {}).items() if btn.isChecked()]
        calc_mode = self.cb_split_calc.currentData() if hasattr(self, "cb_split_calc") else "auto"

        for gid, w in getattr(self, "gpu_vram_widgets", {}).items():
            tot = w["total_gb"]
            hr_spin = self.gpu_headroom_spins.get(str(gid))
            hr = hr_spin.value() if hr_spin else 2.0
            usable = max(0.1, tot - hr)
            if "lbl_usable" in w and w["lbl_usable"]:
                w["lbl_usable"].setText(f"Net Kullanılabilir: <b>{usable:.2f} GB</b>")

        if len(active_gids) < 2:
            self.frame_gpu_ratio.hide()
            return
        else:
            self.frame_gpu_ratio.show()

        total_layers = 32
        if self.active_model_info and self.active_model_info.get("total_layers"):
            total_layers = self.active_model_info["total_layers"]

        if calc_mode == "auto":
            self.slider_gpu_ratio.setEnabled(False)
            usable_map = {}
            for gid in active_gids:
                tot = self.gpu_vram_widgets.get(int(gid), {}).get("total_gb", 8.0)
                hr_spin = self.gpu_headroom_spins.get(gid)
                hr = hr_spin.value() if hr_spin else 2.0
                usable_map[gid] = max(0.2, tot - hr)

            tot_usable = sum(usable_map.values())
            pcts = {gid: (usable_map[gid] / tot_usable) for gid in active_gids}

            hud_parts = []
            for gid in active_gids:
                p = pcts[gid]
                l_cnt = max(1, round(total_layers * p))
                hud_parts.append(f"GPU {gid}: <b>%{p*100:.0f} (~{l_cnt} Katman)</b>")

            self.lbl_gpu_ratio_title.setText(
                f"<b>Akıllı Dağıtım Matrisi ({total_layers} Katman):</b> " + " ⟷ ".join(hud_parts)
            )
        else:
            self.slider_gpu_ratio.setEnabled(True)
            r0 = self.slider_gpu_ratio.value()
            r1 = 100 - r0
            l0 = max(1, round(total_layers * (r0 / 100.0)))
            l1 = max(1, total_layers - l0)
            g0_id = active_gids[0]
            g1_id = active_gids[1]
            self.lbl_gpu_ratio_title.setText(
                f"<b>Manuel Dağıtım Matrisi ({total_layers} Katman):</b> "
                f"GPU {g0_id}: <b>%{r0} (~{l0} Katman)</b> ⟷ GPU {g1_id}: <b>%{r1} (~{l1} Katman)</b>"
            )

    def _update_gpu_btn_style(self, btn, is_on):
        if is_on:
            btn.setText("ON")
            btn.setStyleSheet("background-color: #7aa2f7; color: #15161e; font-weight: bold; border-radius: 14px;")
        else:
            btn.setText("OFF")
            btn.setStyleSheet("background-color: #414868; color: #a9b1d6; font-weight: bold; border-radius: 14px;")

    def _on_gpu_ratio_changed(self, val):
        r0 = val
        r1 = 100 - val
        gpus = self.hw_info.get("gpus", [])
        g0_name = gpus[0]["name"] if len(gpus) > 0 else "GPU 0"
        g1_name = gpus[1]["name"] if len(gpus) > 1 else "GPU 1"
        self.lbl_gpu_ratio_title.setText(
            f"<b>Çoklu GPU Yük / VRAM Oranı:</b> {g0_name[:14]} (%{r0}) ⟷ {g1_name[:14]} (%{r1})"
        )
        self.cfg["gpu_split_ratio"] = val
        self.save_app_config()

    def _on_gpu_toggled(self, btn, dev_id, checked):
        self._update_gpu_btn_style(btn, checked)
        if "enabled_gpus" not in self.cfg:
            self.cfg["enabled_gpus"] = {}
        self.cfg["enabled_gpus"][dev_id] = checked
        self.save_app_config()
        self._update_multi_gpu_preview()

    def update_resource_monitor(self):
        if not self.isVisible():
            return

        mem = psutil.virtual_memory()
        used_gb = round(mem.used / (1024**3), 2)
        total_ram = self.hw_info.get("ram_gb", 32.0)
        ram_pct = min(100, int((used_gb / total_ram) * 100)) if total_ram > 0 else 0
        cpu_pct = psutil.cpu_percent(interval=None)

        if hasattr(self, "lbl_mon_ram"):
            self.lbl_mon_ram.setText(f"Sistem RAM: <b>{used_gb:.2f} / {total_ram:.2f} GB</b> (%{ram_pct})")
        if hasattr(self, "bar_mon_ram"):
            self.bar_mon_ram.setValue(ram_pct)

        if hasattr(self, "lbl_mon_cpu"):
            self.lbl_mon_cpu.setText(f"İşlemci (CPU) Yükü: <b>%{cpu_pct:.1f}</b>")
        if hasattr(self, "bar_mon_cpu"):
            self.bar_mon_cpu.setValue(int(cpu_pct))

        if hasattr(self, "gpu_vram_widgets"):
            for gid, w_dict in self.gpu_vram_widgets.items():
                c_idx = w_dict.get("drm_card", gid)
                is_ig = w_dict.get("is_igpu", None)
                is_nv = w_dict.get("is_nvidia", False)
                dev_name = w_dict.get("dev_name", "")
                live_used = read_gpu_vram_used_gb(c_idx, is_igpu=is_ig, is_nvidia=is_nv, dev_name=dev_name)
                tot = w_dict["total_gb"]
                pct_val = min(100.0, (live_used / tot) * 100.0) if tot > 0 else 0.0

                w_dict["label"].setText(
                    f"VRAM Kullanımı: <b>{live_used:.2f} / {tot:.2f} GB</b> (%{pct_val:.1f})"
                )
                bar = w_dict["bar"]
                bar.setValue(int(pct_val))

                if pct_val >= 90:
                    bar_color = "#f7768e"
                elif pct_val >= 75:
                    bar_color = "#e0af68"
                else:
                    bar_color = "#7aa2f7"

                bar.setStyleSheet(f"""
                    QProgressBar {{ background: #16161e; border-radius: 4px; border: 1px solid #292e42; }}
                    QProgressBar::chunk {{ background: {bar_color}; border-radius: 3px; }}
                """)
