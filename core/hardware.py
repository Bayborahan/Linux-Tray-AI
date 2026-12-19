import psutil
import subprocess
import os
import re
import shutil
import time

_IGPU_KEYWORDS = (
    "780m", "680m", "890m", "880m", "610m", "radeon graphics",
    "igpu", "apu", "integrated", "uhd graphics", "iris", "hd graphics",
    "arc graphics", "intel graphics", "vega 8", "vega 7", "vega 6"
)

_NVIDIA_CACHE = {"ts": 0.0, "data": {}}


def _is_igpu_name(name: str) -> bool:
    low = (name or "").lower()
    return any(k in low for k in _IGPU_KEYWORDS)


def _tokenize_gpu_name(name: str) -> set:
    cleaned = re.sub(r"[^a-z0-9]+", " ", (name or "").lower())
    stop = {"corporation", "amd", "ati", "advanced", "micro", "devices", "inc", "nvidia", "intel", "vga", "compatible", "controller", "display", "graphics", "radeon", "geforce", "rev", "pci"}
    return {tok for tok in cleaned.split() if len(tok) >= 2 and tok not in stop}


def get_nvidia_vram_map():
    """Returns {gpu_index: {'used_gb': float, 'total_gb': float, 'name': str}} via nvidia-smi (cached 1.0s)."""
    now = time.time()
    if now - _NVIDIA_CACHE["ts"] < 1.0:
        return _NVIDIA_CACHE["data"]

    result = {}
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=index,name,memory.used,memory.total",
                    "--format=csv,noheader,nounits"
                ],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=2
            )
            for line in out.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 4:
                    idx = int(parts[0])
                    name = parts[1]
                    used_mb = float(parts[2])
                    tot_mb = float(parts[3])
                    result[idx] = {
                        "name": name,
                        "used_gb": round(used_mb / 1024.0, 2),
                        "total_gb": round(tot_mb / 1024.0, 2)
                    }
        except Exception:
            pass

    _NVIDIA_CACHE["ts"] = now
    _NVIDIA_CACHE["data"] = result
    return result


def get_drm_card_map():
    card_map = {}
    drm_base = "/sys/class/drm"
    if not os.path.exists(drm_base):
        return card_map

    for c in os.listdir(drm_base):
        if re.match(r"^card\d+$", c):
            try:
                c_idx = int(c.replace("card", ""))
            except ValueError:
                continue

            dev_dir = f"{drm_base}/{c}/device"
            if not os.path.exists(dev_dir):
                continue

            v_tot = 0
            g_tot = 0
            try:
                with open(f"{dev_dir}/mem_info_vram_total", "r") as f:
                    v_tot = int(f.read().strip())
            except Exception:
                pass
            try:
                with open(f"{dev_dir}/mem_info_gtt_total", "r") as f:
                    g_tot = int(f.read().strip())
            except Exception:
                pass

            pci_slot = ""
            uevent_file = f"{dev_dir}/uevent"
            if os.path.exists(uevent_file):
                try:
                    with open(uevent_file, "r") as f:
                        for line in f:
                            if line.startswith("PCI_SLOT_NAME="):
                                pci_slot = line.strip().split("=")[1]
                                break
                except Exception:
                    pass

            c_name = ""
            if pci_slot:
                try:
                    out = subprocess.check_output(["lspci", "-s", pci_slot], text=True, stderr=subprocess.DEVNULL)
                    c_name = out.strip()
                except Exception:
                    pass

            is_igpu = (v_tot > 0 and v_tot < 4 * (1024**3)) or _is_igpu_name(c_name)
            card_map[c_idx] = {
                "card_idx": c_idx,
                "pci_slot": pci_slot,
                "name": c_name,
                "is_igpu": is_igpu,
                "vram_total_gb": round(v_tot / (1024**3), 2),
                "gtt_total_gb": round(g_tot / (1024**3), 2)
            }
    return card_map


def _match_drm_card(dev_name: str, vram_gb: float, dev_idx: int, drm_cards: dict):
    """Matches a llama-server GPU entry to a Linux DRM card using name tokens, VRAM size, and iGPU heuristics."""
    if not drm_cards:
        return dev_idx, _is_igpu_name(dev_name)

    dev_tokens = _tokenize_gpu_name(dev_name)
    dev_is_igpu = _is_igpu_name(dev_name)

    best_idx = None
    best_score = -1.0

    for c_idx, c_info in drm_cards.items():
        score = 0.0
        c_tokens = _tokenize_gpu_name(c_info.get("name", ""))
        overlap = len(dev_tokens & c_tokens)
        score += overlap * 10.0

        # iGPU / dGPU alignment bonus
        if dev_is_igpu == c_info["is_igpu"]:
            score += 4.0

        # VRAM/GTT closeness bonus
        ref_gb = c_info["gtt_total_gb"] if c_info["is_igpu"] and c_info["gtt_total_gb"] > 0 else c_info["vram_total_gb"]
        if ref_gb > 0 and vram_gb > 0:
            diff = abs(ref_gb - vram_gb)
            score += max(0.0, 3.0 - diff * 0.5)

        if score > best_score:
            best_score = score
            best_idx = c_idx

    if best_idx is not None and best_score >= 4.0:
        return best_idx, (dev_is_igpu or drm_cards[best_idx]["is_igpu"])

    if dev_idx in drm_cards:
        return dev_idx, (dev_is_igpu or drm_cards[dev_idx]["is_igpu"])

    first_idx = next(iter(drm_cards.keys()))
    return first_idx, (dev_is_igpu or drm_cards[first_idx]["is_igpu"])


def get_system_hardware(engine_bin_path=None):
    ram = psutil.virtual_memory()
    total_ram_gb = round(ram.total / (1024**3), 2)

    cpu_name = "Bilinmeyen İşlemci"
    cpu_arch = os.uname().machine
    cpu_flags = []
    try:
        with open("/proc/cpuinfo", "r") as f:
            content = f.read()
            for line in content.splitlines():
                if "model name" in line and cpu_name == "Bilinmeyen İşlemci":
                    cpu_name = line.split(":")[1].strip()
                if "flags" in line and not cpu_flags:
                    flags_raw = line.split(":")[1].strip().split()
                    for flag in ["avx512f", "avx2", "avx", "fma", "f16c"]:
                        if flag in flags_raw:
                            cpu_flags.append(flag.upper().replace("AVX512F", "AVX-512"))
    except Exception:
        pass

    drm_cards = get_drm_card_map()
    nv_cards = get_nvidia_vram_map()
    gpus = []
    seen_keys = set()

    if engine_bin_path and os.path.exists(engine_bin_path):
        try:
            eng_dir = os.path.dirname(os.path.abspath(engine_bin_path))
            env = os.environ.copy()
            env["LD_LIBRARY_PATH"] = f"{eng_dir}:{env.get('LD_LIBRARY_PATH', '')}"
            out = subprocess.check_output(
                [engine_bin_path, "--list-devices"],
                stderr=subprocess.STDOUT,
                text=True,
                timeout=4,
                cwd=eng_dir,
                env=env
            )
            for line in out.splitlines():
                m = re.match(r"^\s*((?:Vulkan|ROCm|HIP|CUDA|Metal|SYCL)\d+)\s*:\s*(.+?)\s*\((\d+)\s*MiB", line, re.IGNORECASE)
                if m:
                    dev_id_str = m.group(1).strip()
                    dev_name = m.group(2).strip()
                    vram_mib = int(m.group(3))
                    vram_gb = round(vram_mib / 1024.0, 2)

                    idx_match = re.search(r"(\d+)$", dev_id_str)
                    dev_idx = int(idx_match.group(1)) if idx_match else len(gpus)
                    backend = re.sub(r"\d+$", "", dev_id_str)

                    dedup_key = f"{dev_idx}_{dev_name.lower()}"
                    if dedup_key in seen_keys or dev_id_str.lower() in seen_keys:
                        continue
                    seen_keys.add(dedup_key)
                    seen_keys.add(dev_id_str.lower())

                    is_nvidia = "nvidia" in dev_name.lower() or backend.lower() == "cuda"
                    if is_nvidia:
                        matched_drm = dev_idx
                        matched_is_igpu = False
                    else:
                        matched_drm, matched_is_igpu = _match_drm_card(dev_name, vram_gb, dev_idx, drm_cards)

                    gpus.append({
                        "id": dev_idx,
                        "drm_card": matched_drm,
                        "is_igpu": matched_is_igpu,
                        "is_nvidia": is_nvidia,
                        "backend_id": dev_id_str,
                        "name": dev_name,
                        "vram_gb": vram_gb,
                        "backend": backend
                    })
        except Exception:
            pass

    if not gpus and nv_cards:
        for idx, nfo in nv_cards.items():
            gpus.append({
                "id": idx,
                "drm_card": idx,
                "is_igpu": False,
                "is_nvidia": True,
                "backend_id": f"CUDA{idx}",
                "name": nfo["name"],
                "vram_gb": nfo["total_gb"],
                "backend": "CUDA"
            })

    if not gpus:
        for c_idx, c_info in drm_cards.items():
            is_nv = "nvidia" in (c_info.get("name", "")).lower()
            gpus.append({
                "id": c_idx,
                "drm_card": c_idx,
                "is_igpu": c_info["is_igpu"],
                "is_nvidia": is_nv,
                "backend_id": f"Device{c_idx}",
                "name": c_info["name"] or f"GPU {c_idx}",
                "vram_gb": c_info["gtt_total_gb"] if c_info["is_igpu"] and c_info["gtt_total_gb"] > 0 else c_info["vram_total_gb"],
                "backend": "GPU"
            })

    total_vram_gb = round(sum(g["vram_gb"] for g in gpus), 2)

    return {
        "cpu_name": cpu_name,
        "cpu_arch": cpu_arch,
        "cpu_flags": cpu_flags,
        "ram_gb": total_ram_gb,
        "total_vram_gb": total_vram_gb,
        "gpus": gpus
    }


def read_gpu_vram_used_gb(card_idx, is_igpu=None, is_nvidia=False, dev_name=""):
    """Reads live GPU VRAM usage in GB for NVIDIA (nvidia-smi) and AMD/Intel (Linux DRM sysfs)."""
    if is_nvidia or "nvidia" in (dev_name or "").lower():
        nv_map = get_nvidia_vram_map()
        if card_idx in nv_map:
            return nv_map[card_idx]["used_gb"]
        if dev_name:
            low_d = dev_name.lower()
            for nfo in nv_map.values():
                if nfo["name"].lower() in low_d or low_d in nfo["name"].lower():
                    return nfo["used_gb"]
        if nv_map:
            return next(iter(nv_map.values()))["used_gb"]
        return 0.0

    dev_dir = f"/sys/class/drm/card{card_idx}/device"
    vram_used_file = f"{dev_dir}/mem_info_vram_used"
    gtt_used_file = f"{dev_dir}/mem_info_gtt_used"
    vram_tot_file = f"{dev_dir}/mem_info_vram_total"

    vram_used_b = 0
    gtt_used_b = 0
    vram_tot_b = 0

    try:
        if os.path.exists(vram_used_file):
            with open(vram_used_file, "r") as f:
                vram_used_b = int(f.read().strip())
    except Exception:
        pass

    try:
        if os.path.exists(gtt_used_file):
            with open(gtt_used_file, "r") as f:
                gtt_used_b = int(f.read().strip())
    except Exception:
        pass

    try:
        if os.path.exists(vram_tot_file):
            with open(vram_tot_file, "r") as f:
                vram_tot_b = int(f.read().strip())
    except Exception:
        pass

    if is_igpu is None:
        is_igpu = (vram_tot_b > 0 and vram_tot_b < 4 * (1024**3)) or _is_igpu_name(dev_name)

    if is_igpu:
        total_used_b = vram_used_b + gtt_used_b
        return round(total_used_b / (1024**3), 2)
    return round(vram_used_b / (1024**3), 2)


def read_drm_vram_used_gb(card_idx, is_igpu=None, is_nvidia=False, dev_name=""):
    return read_gpu_vram_used_gb(card_idx, is_igpu=is_igpu, is_nvidia=is_nvidia, dev_name=dev_name)
