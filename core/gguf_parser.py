import os
import re
import struct
from collections import Counter

# GGUF general.file_type enum -> human readable quant label
_FILE_TYPE_MAP = {
    0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0",
    8: "Q5_0", 9: "Q5_1", 10: "Q2_K", 11: "Q3_K_S", 12: "Q3_K_M",
    13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S", 17: "Q5_K_M",
    18: "Q6_K", 19: "IQ2_XXS", 20: "IQ2_XS", 21: "Q2_K_S", 22: "IQ3_XS",
    23: "IQ3_XXS", 24: "IQ1_S", 25: "IQ4_NL", 26: "IQ3_S", 27: "IQ3_M",
    28: "IQ2_S", 29: "IQ2_M", 30: "IQ4_XS", 31: "IQ1_M", 32: "BF16",
    36: "TQ1_0", 37: "TQ2_0", 38: "MXFP4", 39: "NVFP4",
    40: "Q1_0", 41: "Q1_0_G128", 42: "Q1_0_G128"
}

# Raw GGML tensor dtype_id -> quant name (covers standard + Bonsai 1-bit + future types)
_GGML_DTYPE_MAP = {
    0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 6: "Q5_0", 7: "Q5_1",
    8: "Q8_0", 9: "Q8_1", 10: "Q2_K", 11: "Q3_K", 12: "Q4_K", 13: "Q5_K",
    14: "Q6_K", 15: "Q8_K", 16: "IQ2_XXS", 17: "IQ2_XS", 18: "IQ3_XXS",
    19: "IQ1_S", 20: "IQ4_NL", 21: "IQ3_S", 22: "IQ2_S", 23: "IQ4_XS",
    24: "I8", 25: "I16", 26: "I32", 27: "I64", 28: "F64", 29: "IQ1_M",
    30: "BF16", 34: "TQ1_0", 35: "TQ2_0", 39: "MXFP4", 40: "NVFP4",
    41: "Q1_0", 42: "Q1_0_G128"
}

_THINKING_TEMPLATE_MARKERS = (
    "<think>", "</think>", "enable_thinking", "reasoning_content",
    "<|thought|>", "<|channel>thought", "<thought>", "[think]",
    "<|begin_of_thought|>", "think_start", "thinking_start",
    "reasoning_effort", "<|reasoning|>"
)

_THINKING_NAME_RE = re.compile(
    r"(?:^|[-_.\s/])(r1|qwq|thinking|reasoning|marco-o1|sky-t1|magistral|cogito|gpt-oss|o1-preview|s1)(?:$|[-_.\s/])",
    re.IGNORECASE
)

_NON_THINKING_NAME_RE = re.compile(
    r"(?:^|[-_.\s/])(non[-_]?thinking|no[-_]?think|instruct[-_]?2507|coder)(?:$|[-_.\s/])",
    re.IGNORECASE
)

_SHARD_RE = re.compile(r"^(.*)-(\d{5})-of-(\d{5})\.gguf$", re.IGNORECASE)

# GGUF scalar binary struct definitions: type_id -> (struct_fmt, byte_size)
_GGUF_SCALAR_FMTS = {
    0: ("<B", 1),   # UINT8
    1: ("<b", 1),   # INT8
    2: ("<H", 2),   # UINT16
    3: ("<h", 2),   # INT16
    4: ("<I", 4),   # UINT32
    5: ("<i", 4),   # INT32
    6: ("<f", 4),   # FLOAT32
    7: ("<?", 1),   # BOOL
    10: ("<Q", 8),  # UINT64
    11: ("<q", 8),  # INT64
    12: ("<d", 8),  # FLOAT64
}


def is_secondary_gguf_shard(filename: str) -> bool:
    """Returns True for shard 00002+, so split GGUF models are only listed once via shard 00001."""
    m = _SHARD_RE.match(os.path.basename(filename))
    if not m:
        return False
    try:
        return int(m.group(2)) > 1
    except ValueError:
        return False


def strip_shard_suffix(name: str) -> str:
    return re.sub(r"-\d{5}-of-\d{5}(?=\.gguf$|$)", "", name, flags=re.IGNORECASE)


def parse_gguf_shard_info(file_path: str) -> dict:
    """
    Detects split GGUF shards (e.g. Model-Q4_K_M-00001-of-00003.gguf),
    discovers all sibling shards, and computes total combined disk size.
    """
    fname = os.path.basename(file_path)
    folder = os.path.dirname(file_path)
    m = _SHARD_RE.match(fname)
    if not m:
        sz = os.path.getsize(file_path) if os.path.exists(file_path) else 0
        return {
            "is_shard": False,
            "shard_idx": 1,
            "shard_total": 1,
            "found_shards": 1,
            "shard_paths": [file_path],
            "total_size_bytes": sz,
            "total_size_gb": round(sz / (1024 ** 3), 2)
        }

    prefix = m.group(1)
    shard_idx = int(m.group(2))
    shard_total = int(m.group(3))

    found_paths = []
    if os.path.isdir(folder):
        prefix_low = prefix.lower()
        for entry in sorted(os.listdir(folder)):
            em = _SHARD_RE.match(entry)
            if em and em.group(1).lower() == prefix_low and int(em.group(3)) == shard_total:
                found_paths.append(os.path.join(folder, entry))

    if file_path not in found_paths and os.path.exists(file_path):
        found_paths.insert(0, file_path)

    total_bytes = sum(os.path.getsize(p) for p in found_paths if os.path.exists(p))
    return {
        "is_shard": True,
        "shard_idx": shard_idx,
        "shard_total": shard_total,
        "found_shards": len(found_paths),
        "shard_paths": found_paths,
        "total_size_bytes": total_bytes,
        "total_size_gb": round(total_bytes / (1024 ** 3), 2)
    }


def read_gguf_header_fast(file_path: str):
    """
    Pure-Python binary GGUF v1/v2/v3 header, KV, and tensor-table reader.
    Never fails on unknown/experimental GGML quantization types (e.g. Bonsai Q1_0 / Q1_0_g128, NVFP4, future types).
    Returns (kv_dict, tensors_list) where tensors_list contains (tensor_name, dtype_id).
    """
    with open(file_path, "rb") as f:
        magic = f.read(4)
        if magic != b"GGUF":
            raise ValueError("Geçersiz GGUF sihirli başlığı (magic != GGUF)")

        version = struct.unpack("<I", f.read(4))[0]
        if version not in (1, 2, 3):
            raise ValueError(f"Desteklenmeyen GGUF sürümü: {version}")

        if version == 1:
            tensor_count, kv_count = struct.unpack("<II", f.read(8))
            len_fmt, len_sz = "<I", 4
        else:
            tensor_count, kv_count = struct.unpack("<QQ", f.read(16))
            len_fmt, len_sz = "<Q", 8

        def read_len():
            raw = f.read(len_sz)
            if len(raw) < len_sz:
                raise EOFError("GGUF başlığı beklenmedik şekilde sona erdi")
            return struct.unpack(len_fmt, raw)[0]

        def read_str(max_decode=16384):
            s_len = read_len()
            if s_len <= max_decode:
                raw = f.read(s_len)
                return raw.decode("utf-8", errors="ignore").strip("\x00")
            # Decode prefix and seek past remainder for unusually huge strings
            head = f.read(max_decode)
            f.seek(s_len - max_decode, 1)
            return head.decode("utf-8", errors="ignore").strip("\x00")

        def read_value(vtype):
            if vtype in _GGUF_SCALAR_FMTS:
                fmt, sz = _GGUF_SCALAR_FMTS[vtype]
                return struct.unpack(fmt, f.read(sz))[0]
            if vtype == 8:  # STRING
                return read_str()
            if vtype == 9:  # ARRAY
                elem_type = struct.unpack("<I", f.read(4))[0]
                count = read_len()
                if elem_type in _GGUF_SCALAR_FMTS:
                    fmt, sz = _GGUF_SCALAR_FMTS[elem_type]
                    if count <= 256:
                        raw = f.read(count * sz)
                        return [struct.unpack_from(fmt, raw, i * sz)[0] for i in range(count)]
                    f.seek(count * sz, 1)
                    return f"[Array: {count} items]"
                if elem_type == 8:  # STRING array (e.g. tokenizer.ggml.tokens)
                    if count <= 16:
                        return [read_str(512) for _ in range(count)]
                    for _ in range(count):
                        sl = read_len()
                        f.seek(sl, 1)
                    return f"[Array: {count} items]"
                # Nested array fallback
                for _ in range(count):
                    read_value(elem_type)
                return f"[Array: {count} items]"
            raise ValueError(f"Bilinmeyen GGUF KV değer tipi: {vtype}")

        kv = {}
        for _ in range(kv_count):
            key = read_str(512)
            vtype = struct.unpack("<I", f.read(4))[0]
            kv[key] = read_value(vtype)

        tensors = []
        for _ in range(tensor_count):
            t_name = read_str(512)
            n_dims = struct.unpack("<I", f.read(4))[0]
            f.seek(n_dims * len_sz, 1)
            dtype_id = struct.unpack("<I", f.read(4))[0]
            f.seek(8, 1)  # uint64 offset
            tensors.append((t_name, dtype_id))

        return kv, tensors


def validate_gguf_header(file_path: str) -> tuple:
    """Validates a GGUF file header cleanly without failing on experimental quant types."""
    kv, tensors = read_gguf_header_fast(file_path)
    if len(kv) < 3:
        raise ValueError("GGUF metaveri anahtar tablosu boş veya eksik!")
    return len(kv), len(tensors)


def _as_positive_int(val):
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)) and val > 0:
        return int(val)
    if isinstance(val, list):
        nums = [int(x) for x in val if isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0]
        if nums:
            return max(nums)
    return None


def _as_float(val):
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    return None


def detect_publisher(file_path, all_kv, general_name):
    for key in [
        "general.organization", "general.author",
        "general.base_model.0.organization", "general.base_model.author",
        "quantize.author"
    ]:
        if key in all_kv and str(all_kv[key]).strip():
            return str(all_kv[key]).strip()

    if general_name and "/" in general_name:
        return general_name.split("/")[0].strip()

    path_low = file_path.lower()
    known_publishers = [
        "unsloth", "bartowski", "thebloke", "mradermacher", "lmstudio-community",
        "prism-ml", "prismml", "qwen", "deepseek-ai", "meta-llama",
        "mistralai", "google", "microsoft", "xiaomi", "zai-org", "nvidia",
        "moonshotai", "minimaxai"
    ]
    for pub in known_publishers:
        if f"/{pub}/" in path_low or f"_{pub}_" in path_low or path_low.endswith(f"-{pub}.gguf"):
            return pub.capitalize()
        if pub in os.path.basename(file_path).lower():
            return pub.capitalize()

    return "Bilinmiyor"


def infer_optimal_samplers(filename, arch, general_name, has_thinking, kv_temp, kv_topp, kv_minp, kv_topk):
    fn_low = (filename + " " + general_name).lower()
    arch_low = arch.lower()

    temp, top_p, min_p, top_k = 0.70, 0.90, 0.05, 40
    source = "Standart Profil"

    if "qwen3" in fn_low or "qwen3" in arch_low or "qwq" in fn_low:
        if has_thinking or "thinking" in fn_low or "qwq" in fn_low:
            temp, top_p, min_p, top_k = 0.60, 0.95, 0.00, 20
            source = "Qwen3 Thinking Resmi Profili"
        elif "coder" in fn_low:
            temp, top_p, min_p, top_k = 0.20, 0.80, 0.05, 20
            source = "Qwen Coder Resmi Profili"
        else:
            temp, top_p, min_p, top_k = 0.70, 0.80, 0.00, 20
            source = "Qwen3 Instruct Resmi Profili"
    elif any(k in fn_low for k in ["deepseek-r1", "r1-", "-r1", "deepseek-v3", "deepseek2"]):
        temp, top_p, min_p, top_k = 0.60, 0.95, 0.05, 40
        source = "DeepSeek R1/V3 Resmi Profili"
    elif "gemma-3" in fn_low or "gemma3" in arch_low or "gemma2" in arch_low:
        temp, top_p, min_p, top_k = 1.00, 0.95, 0.01, 64
        source = "Google Gemma-3 Resmi Profili"
    elif any(k in fn_low for k in ["coder", "codestral", "starcoder", "devstral", "qwen2.5-coder"]):
        temp, top_p, min_p, top_k = 0.20, 0.90, 0.05, 40
        source = "Kodlama (Coder) Hassas Profili"
    elif "mistral" in fn_low or "ministral" in fn_low or "nemo" in fn_low:
        temp, top_p, min_p, top_k = 0.30, 0.95, 0.05, 40
        source = "Mistral Resmi Profili"
    elif "llama-3" in fn_low or "llama3" in fn_low:
        temp, top_p, min_p, top_k = 0.60, 0.90, 0.05, 40
        source = "Llama-3 Resmi Profili"
    elif has_thinking:
        temp, top_p, min_p, top_k = 0.60, 0.95, 0.05, 40
        source = "Reasoning (Akıl Yürütme) Profili"

    if kv_temp is not None:
        temp = round(float(kv_temp), 2)
        source = "GGUF Gömülü Metadata"
    if kv_topp is not None:
        top_p = round(float(kv_topp), 2)
    if kv_minp is not None:
        min_p = round(float(kv_minp), 2)
    if kv_topk is not None:
        top_k = int(kv_topk)

    return temp, top_p, min_p, top_k, source


def _infer_quant_from_tensors(tensors):
    """Votes on dominant quantized weight dtype inside blk.* tensors (ignoring F32/F16/BF16 norms & embeddings)."""
    if not tensors:
        return None
    blk_counts = Counter()
    all_counts = Counter()
    for tname, dtype_id in tensors:
        label = _GGML_DTYPE_MAP.get(dtype_id, f"GGML_T{dtype_id}")
        all_counts[label] += 1
        tl = tname.lower()
        if tl.startswith("blk.") and "norm" not in tl and "bias" not in tl:
            if label not in ("F32",):
                blk_counts[label] += 1

    if blk_counts:
        # Prefer quantized types over F16/BF16 if a model mixes them (e.g. 1-bit Bonsai with F16 heads)
        quant_only = Counter({k: v for k, v in blk_counts.items() if k not in ("F16", "BF16", "F32")})
        if quant_only:
            return quant_only.most_common(1)[0][0]
        return blk_counts.most_common(1)[0][0]

    if all_counts:
        return all_counts.most_common(1)[0][0]
    return None


def analyze_gguf_file(file_path):
    shard_info = parse_gguf_shard_info(file_path)

    info = {
        "path": file_path,
        "filename": os.path.basename(file_path),
        "size_gb": shard_info["total_size_gb"],
        "mtime": os.path.getmtime(file_path),
        "arch": "llama",
        "quant": "Bilinmiyor",
        "publisher": "Bilinmiyor",
        "max_context": 4096,
        "base_context": 4096,
        "total_layers": 32,
        "has_mtp": False,
        "mtp_layers": 0,
        "has_yarn": False,
        "has_thinking": False,
        "has_tools": False,
        "has_vision": False,
        "recommended_temp": 0.70,
        "recommended_topp": 0.90,
        "recommended_minp": 0.05,
        "recommended_top_k": 40,
        "extra_meta": {
            "general_name": "",
            "sampler_source": "Standart Profil",
            "rope_freq_base": 10000.0,
            "rope_scale": 1.0,
            "rope_scaling_type": "none",
            "yarn_orig_ctx": 0,
            "yarn_ext_factor": 1.0,
            "embed_length": 4096,
            "feed_forward_length": 11008,
            "head_count": 32,
            "head_count_kv": 8,
            "key_length": 128,
            "value_length": 128,
            "expert_count": 0,
            "expert_used_count": 0,
            "bos_token_id": -1,
            "eos_token_id": -1,
            "chat_template": "",
            "tensor_count": 0,
            "mtp_reason": "",
            "yarn_reason": "",
            "thinking_reason": "",
            "is_shard": shard_info["is_shard"],
            "shard_total": shard_info["shard_total"],
            "found_shards": shard_info["found_shards"],
            "shard_paths": shard_info["shard_paths"],
            "all_kv": {}
        }
    }

    try:
        kv_map, tensors = read_gguf_header_fast(file_path)
        info["extra_meta"]["tensor_count"] = len(tensors)

        arch = kv_map.get("general.architecture")
        if isinstance(arch, str) and arch.strip():
            info["arch"] = arch.lower().strip()
        arch_low = info["arch"]
        arch_prefix = f"{arch_low}."

        template_parts = []
        all_kv = {}
        kv_temp = kv_topp = kv_minp = kv_topk = None
        file_type_id = None
        matched_exact = set()
        mtp_kv_layers = 0
        mtp_kv_key = ""

        def is_non_llm_prefix(k_low):
            return k_low.startswith(("clip.", "vision.", "audio.", "mmproj."))

        def match_arch_key(k_low, suffix):
            exact = (k_low == f"{arch_prefix}{suffix}")
            if exact:
                matched_exact.add(suffix)
                return True
            if suffix in matched_exact or is_non_llm_prefix(k_low):
                return False
            return k_low.endswith(f".{suffix}")

        for key, val in kv_map.items():
            k_low = key.lower()

            if val is not None:
                is_tpl = k_low == "tokenizer.chat_template" or k_low.startswith("tokenizer.chat_template.")
                if not is_tpl:
                    s_val = str(val)
                    all_kv[key] = (s_val[:400] + "... (truncated)") if len(s_val) > 400 else s_val

            if k_low == "general.name" and isinstance(val, str) and val.strip():
                info["extra_meta"]["general_name"] = val.strip()
            elif k_low == "general.file_type":
                ft = _as_positive_int(val)
                if ft is not None:
                    file_type_id = ft
            elif "original_context_length" not in k_low and match_arch_key(k_low, "context_length"):
                c_val = _as_positive_int(val)
                if c_val:
                    info["max_context"] = c_val
                    info["base_context"] = c_val
            elif match_arch_key(k_low, "block_count"):
                l_val = _as_positive_int(val)
                if l_val:
                    info["total_layers"] = l_val
            elif match_arch_key(k_low, "rope.freq_base"):
                f_val = _as_float(val)
                if f_val and f_val > 0:
                    info["extra_meta"]["rope_freq_base"] = f_val
            elif match_arch_key(k_low, "rope.scale_linear") or match_arch_key(k_low, "rope.scaling.factor"):
                f_val = _as_float(val)
                if f_val and f_val > 0:
                    info["extra_meta"]["rope_scale"] = f_val
            elif match_arch_key(k_low, "rope.scaling.type") and isinstance(val, str) and val.strip():
                sc_type = val.strip().lower()
                info["extra_meta"]["rope_scaling_type"] = sc_type
                if any(y in sc_type for y in ("yarn", "linear", "dynamic", "longrope")):
                    info["has_yarn"] = True
                    info["extra_meta"]["yarn_reason"] = f"GGUF scaling.type={sc_type}"
            elif match_arch_key(k_low, "rope.scaling.original_context_length"):
                oc_val = _as_positive_int(val)
                if oc_val:
                    info["extra_meta"]["yarn_orig_ctx"] = oc_val
                    info["has_yarn"] = True
                    info["extra_meta"]["yarn_reason"] = f"orig_ctx={oc_val:,}"
            elif match_arch_key(k_low, "embedding_length"):
                e_val = _as_positive_int(val)
                if e_val:
                    info["extra_meta"]["embed_length"] = e_val
            elif match_arch_key(k_low, "feed_forward_length"):
                ff_val = _as_positive_int(val)
                if ff_val:
                    info["extra_meta"]["feed_forward_length"] = ff_val
            elif match_arch_key(k_low, "attention.head_count"):
                h_val = _as_positive_int(val)
                if h_val:
                    info["extra_meta"]["head_count"] = h_val
            elif match_arch_key(k_low, "attention.head_count_kv"):
                hkv_val = _as_positive_int(val)
                if hkv_val:
                    info["extra_meta"]["head_count_kv"] = hkv_val
            elif match_arch_key(k_low, "attention.key_length"):
                kl_val = _as_positive_int(val)
                if kl_val:
                    info["extra_meta"]["key_length"] = kl_val
            elif match_arch_key(k_low, "attention.value_length"):
                vl_val = _as_positive_int(val)
                if vl_val:
                    info["extra_meta"]["value_length"] = vl_val
            elif match_arch_key(k_low, "expert_count"):
                ec_val = _as_positive_int(val)
                if ec_val:
                    info["extra_meta"]["expert_count"] = ec_val
            elif match_arch_key(k_low, "expert_used_count"):
                euc_val = _as_positive_int(val)
                if euc_val:
                    info["extra_meta"]["expert_used_count"] = euc_val
            elif any(m_k in k_low for m_k in ("nextn_predict_layers", "num_nextn_predict_layers", "mtp_depth", "mtp_layers", "num_mtp_layers", "mtp_num_hidden_layers")):
                m_val = _as_positive_int(val)
                if m_val:
                    mtp_kv_layers = m_val
                    mtp_kv_key = key
            elif any(k_low.endswith(s) for s in (".sampling.temp", ".sampling.temperature", "general.temperature", "temperature")):
                f_val = _as_float(val)
                if f_val is not None:
                    kv_temp = f_val
            elif any(k_low.endswith(s) for s in (".sampling.top_p", "general.top_p", "top_p")):
                f_val = _as_float(val)
                if f_val is not None:
                    kv_topp = f_val
            elif any(k_low.endswith(s) for s in (".sampling.min_p", "general.min_p", "min_p")):
                f_val = _as_float(val)
                if f_val is not None:
                    kv_minp = f_val
            elif any(k_low.endswith(s) for s in (".sampling.top_k", "general.top_k", "top_k")):
                tk_val = _as_positive_int(val)
                if tk_val is not None:
                    kv_topk = tk_val
            elif k_low == "tokenizer.chat_template" and isinstance(val, str) and val.strip():
                info["extra_meta"]["chat_template"] = val[:8000]
                template_parts.append(val.lower())
            elif k_low.startswith("tokenizer.chat_template.") and isinstance(val, str) and val.strip():
                template_parts.append(val.lower())
            elif k_low.startswith(("clip.", "vision.")):
                info["has_vision"] = True

        if "attention.key_length" not in matched_exact and info["extra_meta"]["head_count"] > 0:
            calc_dim = info["extra_meta"]["embed_length"] // info["extra_meta"]["head_count"]
            if 32 <= calc_dim <= 512:
                info["extra_meta"]["key_length"] = calc_dim
                if "attention.value_length" not in matched_exact:
                    info["extra_meta"]["value_length"] = calc_dim

        info["extra_meta"]["all_kv"] = all_kv
        info["publisher"] = detect_publisher(file_path, all_kv, info["extra_meta"]["general_name"])

        # Tensor Inspection: Vision + Genuine MTP Weights Verification
        mtp_tensor_layers = set()
        has_mtp_tensors = False
        max_blk_idx = -1
        total_layers = info["total_layers"]

        for tname_raw, _dtype_id in tensors:
            tname = tname_raw.lower()
            if "mmproj" in tname or "vision" in tname or "vpm." in tname:
                info["has_vision"] = True

            if tname.startswith("mtp.") or ".mtp." in tname or "nextn" in tname or "eh_proj" in tname or "enorm" in tname or "hnorm" in tname:
                has_mtp_tensors = True
                m_idx = re.search(r"(?:mtp|nextn|blk)\.(\d+)\.", tname)
                if m_idx:
                    mtp_tensor_layers.add(int(m_idx.group(1)))

            m_blk = re.match(r"^blk\.(\d+)\.", tname)
            if m_blk:
                b_idx = int(m_blk.group(1))
                if b_idx > max_blk_idx:
                    max_blk_idx = b_idx

        extra_mtp_blocks = max(0, (max_blk_idx + 1) - total_layers) if max_blk_idx >= total_layers else 0

        if has_mtp_tensors or extra_mtp_blocks > 0:
            info["has_mtp"] = True
            detected_l = mtp_kv_layers or extra_mtp_blocks or max(1, len(mtp_tensor_layers))
            info["mtp_layers"] = int(detected_l)
            if mtp_kv_key:
                info["extra_meta"]["mtp_reason"] = f"GGUF KV ({mtp_kv_key}={mtp_kv_layers}) + MTP Tensörleri"
            else:
                info["extra_meta"]["mtp_reason"] = f"GGUF MTP Tensörleri ({detected_l}L)"
        elif mtp_kv_layers > 0:
            info["has_mtp"] = False
            info["mtp_layers"] = 0
            info["extra_meta"]["mtp_reason"] = f"KV'de {mtp_kv_key}={mtp_kv_layers} var fakat MTP tensörleri GGUF'ta yok"

        # YaRN Detection
        rope_base = info["extra_meta"]["rope_freq_base"]
        if info["extra_meta"]["rope_scale"] > 1.0:
            info["has_yarn"] = True
            if not info["extra_meta"]["yarn_reason"]:
                info["extra_meta"]["yarn_reason"] = f"rope_scale={info['extra_meta']['rope_scale']}"
        elif arch_low in ("qwen2", "qwen2moe", "qwen3", "qwen3moe", "qwen3next", "deepseek2", "llama", "mistral", "gemma2", "gemma3") and (rope_base >= 100000.0 or info["max_context"] >= 32768):
            info["has_yarn"] = True
            if not info["extra_meta"]["yarn_reason"]:
                info["extra_meta"]["yarn_reason"] = f"Yüksek RoPE Base ({int(rope_base):,}) & YaRN Uyumlu Mimari"

        # Quant Detection: 1) Filename, 2) Dominant blk.* tensor dtype, 3) general.file_type
        fn_up = strip_shard_suffix(info["filename"]).upper()
        for q in [
            "Q8_0", "Q6_K_XL", "Q6_K_L", "Q6_K", "Q5_K_XL", "Q5_K_L", "Q5_K_M", "Q5_K_S",
            "Q4_K_XL", "Q4_K_L", "Q4_K_M", "Q4_K_S", "Q4_0", "IQ4_XS", "IQ4_NL",
            "Q3_K_XL", "Q3_K_L", "Q3_K_M", "Q3_K_S", "IQ3_M", "IQ3_S", "IQ3_XS", "IQ3_XXS",
            "Q2_K_XL", "Q2_K_L", "Q2_K", "IQ2_M", "IQ2_S", "IQ2_XS", "IQ2_XXS",
            "Q1_0_G128", "Q1_0_128", "Q1_0", "TQ1_0", "TQ2_0", "IQ1_M", "IQ1_S",
            "NVFP4", "MXFP4", "BF16", "F16", "F32"
        ]:
            if q in fn_up:
                info["quant"] = q
                break

        if info["quant"] == "Bilinmiyor":
            tensor_q = _infer_quant_from_tensors(tensors)
            if tensor_q:
                info["quant"] = tensor_q
            elif file_type_id in _FILE_TYPE_MAP:
                info["quant"] = _FILE_TYPE_MAP[file_type_id]

        # Accurate Thinking / Tools / Vision Detection
        template_str = "\n".join(template_parts)
        fn_and_name = f"{info['filename']} {info['extra_meta']['general_name']}".lower()
        explicit_non_thinking = bool(_NON_THINKING_NAME_RE.search(fn_and_name))

        if template_str:
            if any(m in template_str for m in _THINKING_TEMPLATE_MARKERS):
                info["has_thinking"] = True
                info["extra_meta"]["thinking_reason"] = "GGUF Chat Template (<think>/reasoning)"
            elif not explicit_non_thinking and _THINKING_NAME_RE.search(fn_and_name):
                info["has_thinking"] = True
                info["extra_meta"]["thinking_reason"] = "Model Adı (Reasoning Ailesi)"

            if any(w in template_str for w in ("tools", "tool_call", "<tool_call>", "function", "mcp", "tool_response")):
                info["has_tools"] = True
        else:
            if not explicit_non_thinking and _THINKING_NAME_RE.search(fn_and_name):
                info["has_thinking"] = True
                info["extra_meta"]["thinking_reason"] = "Model Adı (Reasoning Ailesi)"
            elif not explicit_non_thinking and "qwen3" in fn_and_name and "instruct" not in fn_and_name:
                info["has_thinking"] = True
                info["extra_meta"]["thinking_reason"] = "Qwen3 Hibrit Düşünce Mimarisi"

        if not info["has_vision"]:
            if re.search(r"(?:^|[-_.\s])(vl|vision|llava|pixtral|minicpm-v|qwen2\.5-vl|qwen3-vl)(?:$|[-_.\s])", fn_and_name):
                info["has_vision"] = True
            else:
                try:
                    m_dir = os.path.dirname(file_path)
                    if any("mmproj" in f.lower() and f.lower().endswith(".gguf") for f in os.listdir(m_dir)):
                        info["has_vision"] = True
                except Exception:
                    pass

        if not info["has_tools"]:
            if any(w in fn_and_name for w in ("instruct", "coder", "qwen", "llama-3", "mistral", "gemma", "hermes", "tool", "glm-4")):
                info["has_tools"] = True

        t_val, tp_val, mp_val, tk_val, s_src = infer_optimal_samplers(
            info["filename"], info["arch"], info["extra_meta"]["general_name"],
            info["has_thinking"], kv_temp, kv_topp, kv_minp, kv_topk
        )
        info["recommended_temp"] = t_val
        info["recommended_topp"] = tp_val
        info["recommended_minp"] = mp_val
        info["recommended_top_k"] = tk_val
        info["extra_meta"]["sampler_source"] = s_src

    except Exception as e:
        print(f"GGUF Okuma Hatası ({file_path}): {e}")

    return info


def estimate_memory_usage_gb(model_info, ctx_len, ngl, cache_k_type="f16", cache_v_type="f16", kv_on_gpu=True):
    if not model_info:
        return {"total_gb": 0.0, "vram_gb": 0.0, "ram_gb": 0.0, "kv_gb": 0.0}

    size_gb = model_info.get("size_gb", 4.0)
    total_layers = max(1, model_info.get("total_layers", 32))
    extra = model_info.get("extra_meta", {})
    n_head_kv = max(1, extra.get("head_count_kv", 8))
    k_dim = max(64, extra.get("key_length", 128))
    v_dim = max(64, extra.get("value_length", 128))

    bytes_per_elem = {
        "f16": 2.0, "bf16": 2.0, "q8_0": 1.05,
        "q5_1": 0.70, "q5_0": 0.65, "q4_1": 0.55, "q4_0": 0.52, "iq4_nl": 0.52
    }
    b_k = bytes_per_elem.get(cache_k_type, 2.0)
    b_v = bytes_per_elem.get(cache_v_type, 2.0)

    kv_bytes = ctx_len * total_layers * n_head_kv * ((k_dim * b_k) + (v_dim * b_v))
    kv_gb = round(kv_bytes / (1024**3), 2)
    compute_gb = 0.35 + (ctx_len / 65536.0) * 0.45

    gpu_ratio = min(1.0, max(0.0, ngl / float(total_layers)))
    vram_model = size_gb * gpu_ratio
    ram_model = size_gb * (1.0 - gpu_ratio)

    kv_to_gpu = kv_on_gpu and gpu_ratio > 0
    vram_total = round(vram_model + (kv_gb if kv_to_gpu else 0.0) + (compute_gb if gpu_ratio > 0 else 0.0), 2)
    ram_total = round(ram_model + (0.0 if kv_to_gpu else kv_gb) + (0.0 if gpu_ratio > 0 else compute_gb), 2)
    total_gb = round(size_gb + kv_gb + compute_gb, 2)

    return {
        "total_gb": total_gb,
        "vram_gb": vram_total,
        "ram_gb": ram_total,
        "kv_gb": kv_gb
    }
