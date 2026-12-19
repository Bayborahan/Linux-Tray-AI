from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QLabel, QTabWidget, QWidget, QLineEdit,
    QTableWidget, QTableWidgetItem, QHeaderView, QPlainTextEdit, QPushButton
)
from ui.styles import DARK_STYLE
from ui.icons import svg_icon


class MetadataInspectorDialog(QDialog):
    def __init__(self, parent, model_info):
        super().__init__(parent)
        is_tr = getattr(parent, "current_lang", "tr") == "tr"
        extra = model_info.get("extra_meta", {})

        title_txt = (
            f"GGUF Metadata & Mimari Müfettişi — {model_info.get('filename', '')}"
            if is_tr
            else f"GGUF Metadata & Architecture Inspector — {model_info.get('filename', '')}"
        )
        self.setWindowTitle(title_txt)
        self.resize(720, 890)
        self.setStyleSheet(DARK_STYLE)

        layout = QVBoxLayout(self)

        moe_str = (
            f"{extra.get('expert_used_count', 0)} / {extra.get('expert_count', 0)} "
            + ("Aktif Uzman (MoE)" if is_tr else "Active Experts (MoE)")
            if extra.get("expert_count", 0) > 0
            else ("Dense (Standart Model)" if is_tr else "Dense (Standard Model)")
        )

        if is_tr:
            mtp_str = f"<span style='color:#9ece6a;'>✓ Var ({model_info.get('mtp_layers', 1)} Katman - {extra.get('mtp_reason', 'Aktif')})</span>" if model_info.get("has_mtp") else "<span style='color:#f7768e;'>Yok</span>"
            yarn_str = f"<span style='color:#9ece6a;'>✓ Destekleniyor ({extra.get('yarn_reason', 'Aktif')})</span>" if model_info.get("has_yarn") else "Standart RoPE"
            lbl_name, lbl_pub, lbl_arch, lbl_type = "Model Adı", "Yayıncı", "Mimari", "Tip"
            lbl_tensors, lbl_layers, lbl_emb, lbl_ffn = "Tensör Sayısı", "Katman (Blocks)", "Embedding", "FFN Boyutu"
            lbl_heads, lbl_head_dim, lbl_rope = "Attention Heads (Q / KV)", "Head Boyutu (K/V)", "RoPE Base / Scale"
            lbl_mtp, lbl_yarn, lbl_rec = "MTP (Multi-Token)", "YaRN / Uzun Bağlam", "Önerilen Sampler"
            search_ph = "Metadata anahtarı veya değeri ara (örn: rope, mtp, nextn, attention, sampling)..."
            tbl_headers = ["Metadata Anahtarı (Key)", "Değer (Value)"]
            tab1_title = f"Tüm Metadata Alanları ({len(extra.get('all_kv', {}))})"
            tab2_title = "Jinja Chat Şablonu (Template)"
            no_tpl_msg = "Bu modelde gömülü tokenizer.chat_template bulunamadı."
            btn_close_txt = "Kapat"
        else:
            mtp_str = f"<span style='color:#9ece6a;'>✓ Yes ({model_info.get('mtp_layers', 1)} Layers - {extra.get('mtp_reason', 'Active')})</span>" if model_info.get("has_mtp") else "<span style='color:#f7768e;'>None</span>"
            yarn_str = f"<span style='color:#9ece6a;'>✓ Supported ({extra.get('yarn_reason', 'Active')})</span>" if model_info.get("has_yarn") else "Standard RoPE"
            lbl_name, lbl_pub, lbl_arch, lbl_type = "Model Name", "Publisher", "Architecture", "Type"
            lbl_tensors, lbl_layers, lbl_emb, lbl_ffn = "Tensor Count", "Layers (Blocks)", "Embedding", "FFN Size"
            lbl_heads, lbl_head_dim, lbl_rope = "Attention Heads (Q / KV)", "Head Dimensions (K/V)", "RoPE Base / Scale"
            lbl_mtp, lbl_yarn, lbl_rec = "MTP (Multi-Token)", "YaRN / Long Context", "Recommended Samplers"
            search_ph = "Search metadata key or value (e.g. rope, mtp, nextn, attention, sampling)..."
            tbl_headers = ["Metadata Key", "Value"]
            tab1_title = f"All Metadata Fields ({len(extra.get('all_kv', {}))})"
            tab2_title = "Jinja Chat Template"
            no_tpl_msg = "No embedded tokenizer.chat_template found in this model."
            btn_close_txt = "Close"

        summary = QLabel(
            f"<b>{lbl_name}:</b> {extra.get('general_name') or model_info['filename']}  |  <b>{lbl_pub}:</b> {model_info.get('publisher', 'Unknown')}<br>"
            f"<b>{lbl_arch}:</b> <span style='color:#7dcfff;'>{model_info['arch'].upper()}</span>  |  "
            f"<b>{lbl_type}:</b> <span style='color:#bb9af7;'>{moe_str}</span>  |  "
            f"<b>{lbl_tensors}:</b> {extra.get('tensor_count', 0)}<br>"
            f"<b>{lbl_layers}:</b> {model_info['total_layers']}  |  "
            f"<b>{lbl_emb}:</b> {extra.get('embed_length', 0)}  |  "
            f"<b>{lbl_ffn}:</b> {extra.get('feed_forward_length', 0)}<br>"
            f"<b>{lbl_heads}:</b> {extra.get('head_count', 0)} / {extra.get('head_count_kv', 0)}  |  "
            f"<b>{lbl_head_dim}:</b> {extra.get('key_length', 128)} / {extra.get('value_length', 128)}<br>"
            f"<b>{lbl_rope}:</b> {extra.get('rope_freq_base', 10000):,.1f} / {extra.get('rope_scale', 1.0)} ({extra.get('rope_scaling_type', 'none')})<br>"
            f"<b>{lbl_mtp}:</b> {mtp_str}  |  <b>{lbl_yarn}:</b> {yarn_str}<br>"
            f"<b>{lbl_rec} ({extra.get('sampler_source', 'Profile')}):</b> "
            f"<span style='color:#e0af68;'>Temp: {model_info.get('recommended_temp', 0.7):.2f} | Top-P: {model_info.get('recommended_topp', 0.9):.2f} | Min-P: {model_info.get('recommended_minp', 0.05):.2f} | Top-K: {model_info.get('recommended_top_k', 40)}</span>"
        )
        summary.setWordWrap(True)
        summary.setStyleSheet("background: #1f2335; border: 1px solid #3b4261; padding: 10px; border-radius: 6px; font-size: 12px;")
        layout.addWidget(summary)

        tabs = QTabWidget()

        tab_kv = QWidget()
        v_kv = QVBoxLayout(tab_kv)
        search_input = QLineEdit()
        search_input.setPlaceholderText(search_ph)
        v_kv.addWidget(search_input)

        table = QTableWidget()
        table.setColumnCount(2)
        table.setHorizontalHeaderLabels(tbl_headers)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        all_kv = extra.get("all_kv", {})
        table.setRowCount(len(all_kv))
        for row_idx, (k, v) in enumerate(sorted(all_kv.items())):
            table.setItem(row_idx, 0, QTableWidgetItem(str(k)))
            table.setItem(row_idx, 1, QTableWidgetItem(str(v)))
        v_kv.addWidget(table)

        def filter_table(txt):
            t_low = txt.lower()
            for r in range(table.rowCount()):
                k_item = table.item(r, 0).text().lower()
                v_item = table.item(r, 1).text().lower()
                table.setRowHidden(r, t_low not in k_item and t_low not in v_item)

        search_input.textChanged.connect(filter_table)
        tabs.addTab(tab_kv, svg_icon("file-text", "#7aa2f7", 14), tab1_title)

        tab_tpl = QWidget()
        v_tpl = QVBoxLayout(tab_tpl)
        txt_tpl = QPlainTextEdit()
        txt_tpl.setReadOnly(True)
        txt_tpl.setStyleSheet("background: #13141c; color: #73daca; font-family: monospace; font-size: 11px;")
        txt_tpl.setPlainText(extra.get("chat_template") or no_tpl_msg)
        v_tpl.addWidget(txt_tpl)
        tabs.addTab(tab_tpl, svg_icon("chat", "#bb9af7", 14), tab2_title)

        layout.addWidget(tabs, 1)

        btn_close = QPushButton(btn_close_txt)
        btn_close.clicked.connect(self.accept)
        layout.addWidget(btn_close)
