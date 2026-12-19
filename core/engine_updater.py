import os
import re
import sys
import shutil
import platform
import tempfile
import zipfile
import tarfile
import requests
import subprocess
from PyQt6.QtCore import QThread, pyqtSignal


def get_clean_host_env(engines_dir=None):
    """
    Returns an environment dict completely free of PyInstaller's bundled _internal
    LD_LIBRARY_PATH / LD_PRELOAD entries so external binaries (git, cmake, g++, llama-server)
    work reliably when Linux Tray AI is installed via .deb / .rpm packages.
    """
    env = os.environ.copy()

    # PyInstaller saves the original pre-frozen LD_LIBRARY_PATH in LD_LIBRARY_PATH_ORIG
    if getattr(sys, "frozen", False):
        orig_ld = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if orig_ld is None:
            raw_ld = env.get("LD_LIBRARY_PATH", "")
            kept = [
                p for p in raw_ld.split(":")
                if p and "_internal" not in p and "/opt/linux-tray-ai" not in p and "/opt/tray-ai" not in p and "_MEI" not in p
            ]
            orig_ld = ":".join(kept)
        if orig_ld:
            env["LD_LIBRARY_PATH"] = orig_ld
        else:
            env.pop("LD_LIBRARY_PATH", None)
        env.pop("LD_PRELOAD", None)

    if engines_dir:
        cur_ld = env.get("LD_LIBRARY_PATH", "")
        sys_paths = [
            os.path.abspath(engines_dir),
            "/usr/lib/x86_64-linux-gnu",
            "/usr/lib64",
            "/usr/lib",
            "/lib/x86_64-linux-gnu",
            "/lib"
        ]
        parts = sys_paths + ([p for p in cur_ld.split(":") if p] if cur_ld else [])
        # Deduplicate preserving order
        seen = set()
        deduped = []
        for p in parts:
            if p not in seen:
                seen.add(p)
                deduped.append(p)
        env["LD_LIBRARY_PATH"] = ":".join(deduped)

    return env


def _host_arch_tokens():
    mach = platform.machine().lower()
    if mach in ("x86_64", "amd64"):
        return ("x64", "x86_64", "amd64"), ("arm64", "aarch64", "s390x", "riscv", "ppc64")
    if mach in ("aarch64", "arm64"):
        return ("arm64", "aarch64"), ("x64", "x86_64", "amd64", "s390x", "riscv")
    return (mach,), ()


def match_release_assets(assets):
    """
    Filters official llama.cpp GitHub release assets to valid Linux binary archives
    matching the host CPU architecture (ignoring .sha256, .sig, cudart, arm64-on-x64, etc.).
    """
    want_arches, reject_arches = _host_arch_tokens()
    matched = {}

    for asset in assets or []:
        raw_name = asset.get("name", "")
        aname = raw_name.lower()
        if not aname.endswith((".tar.gz", ".tgz", ".tar.xz", ".zip")):
            continue
        if not ("linux" in aname or "ubuntu" in aname):
            continue
        if any(bad in aname for bad in ("cudart", "xcframework", "macos", "win-", "debug", "opencl", "sycl", "kompute")):
            continue
        if any(bad_arch in aname for bad_arch in reject_arches):
            continue
        # If an arch tag is present, make sure it matches our host
        if want_arches and not any(a in aname for a in want_arches):
            # Allow generic linux asset only if no known arch tag appears
            if any(k in aname for k in ("x64", "x86", "arm", "aarch", "s390", "riscv")):
                continue

        size_mb = round(asset.get("size", 0) / (1024 * 1024), 2)
        url = asset.get("browser_download_url", "")
        entry = {"url": url, "size_mb": size_mb, "name": raw_name}

        # Prefer .tar.gz over .zip when both exist
        def _store(key):
            prev = matched.get(key)
            if not prev or (aname.endswith(".tar.gz") and not prev["name"].lower().endswith(".tar.gz")):
                matched[key] = entry

        if "vulkan" in aname:
            _store("vulkan")
        elif "rocm" in aname or "hip" in aname:
            _store("rocm")
        elif "cuda" in aname:
            _store("cuda")
        else:
            _store("cpu")

    return matched


def _cleanup_old_llama_libs(engines_dir):
    """Removes stale llama/ggml/mtmd .so files before installing a new engine build (preserves whisper-cli)."""
    if not os.path.isdir(engines_dir):
        return
    prefixes = ("libggml", "libllama", "libmtmd")
    for fname in os.listdir(engines_dir):
        if fname.startswith(prefixes) and ".so" in fname:
            fpath = os.path.join(engines_dir, fname)
            try:
                os.unlink(fpath)
            except Exception:
                pass


def _copy_file_or_symlink(src, dst):
    if os.path.lexists(dst):
        os.unlink(dst)
    if os.path.islink(src):
        os.symlink(os.readlink(src), dst)
    else:
        shutil.copy2(src, dst)


class EngineVersionChecker(QThread):
    version_info_ready = pyqtSignal(dict)
    error_occurred = pyqtSignal(str)

    def __init__(self, engines_dir):
        super().__init__()
        self.engines_dir = engines_dir

    def get_local_version(self, bin_name):
        bin_path = os.path.join(self.engines_dir, bin_name)
        if not os.path.exists(bin_path):
            return "Kurulu Değil"
        try:
            env = get_clean_host_env(self.engines_dir)
            out = subprocess.check_output(
                [bin_path, "--version"],
                stderr=subprocess.STDOUT,
                text=True,
                timeout=4,
                cwd=self.engines_dir,
                env=env
            )
            m_new = re.search(r"version:\s*([^\s(]+)\s*\((?:build\s*(\d+),?\s*)?(?:commit\s*)?([a-f0-9]+)\)", out)
            if m_new:
                ver_tag = m_new.group(1)
                build_num = m_new.group(2)
                commit_hash = m_new.group(3)
                if build_num and int(build_num) > 1:
                    return f"b{build_num} ({commit_hash})"
                return f"v{ver_tag} ({commit_hash})"

            m_old = re.search(r"version:\s*(\d+)\s*\(([a-f0-9]+)\)", out)
            if m_old:
                return f"b{m_old.group(1)} ({m_old.group(2)})"

            m2 = re.search(r"b(\d{4,5})", out)
            if m2:
                return f"b{m2.group(1)}"
            return "Kurulu (Aktif)"
        except Exception:
            return "Kurulu (.so kontrol)"

    def run(self):
        info = {
            "local_main": self.get_local_version("llama-server"),
            "latest_tag": "Bilinmiyor",
            "published_at": "",
            "release_notes": "",
            "assets": {},
            "has_vulkan": shutil.which("vulkaninfo") is not None or os.path.exists("/usr/lib/x86_64-linux-gnu/libvulkan.so.1") or os.path.exists("/usr/lib64/libvulkan.so.1") or os.path.exists("/usr/include/vulkan/vulkan.h"),
            "has_rocm": os.path.exists("/opt/rocm"),
            "has_cuda": shutil.which("nvcc") is not None or shutil.which("nvidia-smi") is not None,
            "can_build": all(shutil.which(cmd) is not None for cmd in ("git", "cmake")) and (shutil.which("g++") is not None or shutil.which("clang++") is not None)
        }

        try:
            headers = {"User-Agent": "LinuxTrayAI-Updater/2.1"}
            r = requests.get("https://api.github.com/repos/ggml-org/llama.cpp/releases/latest", headers=headers, timeout=12)
            if r.status_code == 200:
                data = r.json()
                info["latest_tag"] = data.get("tag_name", "Latest")
                info["published_at"] = data.get("published_at", "")[:10]
                info["release_notes"] = (data.get("body", "") or "")[:300]
                info["assets"] = match_release_assets(data.get("assets", []))
        except Exception as e:
            self.error_occurred.emit(str(e))

        self.version_info_ready.emit(info)


class EngineUpdateWorker(QThread):
    progress_msg = pyqtSignal(int, str)
    finished_ok = pyqtSignal(str)
    error_occurred = pyqtSignal(str)

    def __init__(self, engines_dir, target_type="vulkan", mode="download", asset_url="",
                 turbo_repo="https://github.com/ggml-org/llama.cpp.git", turbo_branch=""):
        super().__init__()
        self.engines_dir = os.path.abspath(engines_dir)
        self.target_type = target_type
        self.mode = mode
        self.asset_url = (asset_url or "").strip()
        self.turbo_repo = (turbo_repo or "").strip() or "https://github.com/ggml-org/llama.cpp.git"
        self.turbo_branch = (turbo_branch or "").strip()

    def run(self):
        try:
            os.makedirs(self.engines_dir, exist_ok=True)
            if self.mode == "download":
                if not self.asset_url:
                    raise RuntimeError(
                        f"GitHub Release üzerinde '{self.target_type.upper()}' için hazır Linux paketi bulunamadı.\n"
                        "Kaynak Koddan Derle (Native Build) seçeneğini kullanabilirsiniz."
                    )
                self._download_and_extract()
            else:
                self._build_from_source()
        except Exception as e:
            self.error_occurred.emit(str(e))

    def _run_checked(self, cmd, cwd=None, env=None, label="Komut"):
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True
        )
        if proc.returncode != 0:
            tail = "\n".join((proc.stdout or "").strip().splitlines()[-10:])
            raise RuntimeError(f"{label} başarısız oldu (kod {proc.returncode}):\n{tail}")
        return proc.stdout

    def _verify_installed_binary(self, bin_path):
        env = get_clean_host_env(self.engines_dir)
        proc = subprocess.run(
            [bin_path, "--version"],
            cwd=self.engines_dir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=5
        )
        if proc.returncode != 0:
            tail = "\n".join((proc.stdout or "").strip().splitlines()[-6:])
            raise RuntimeError(f"Güncellenen llama-server başlatma doğrulamasından geçemedi:\n{tail}")

    def _download_and_extract(self):
        dest_bin_name = "llama-server"
        tmp_dir = tempfile.mkdtemp(prefix="linux_tray_ai_dl_")
        try:
            ext = ".zip" if self.asset_url.lower().endswith(".zip") else ".tar.gz"
            tmp_archive = os.path.join(tmp_dir, f"llama_pkg{ext}")
            extract_dir = os.path.join(tmp_dir, "extracted")
            os.makedirs(extract_dir, exist_ok=True)

            self.progress_msg.emit(10, f"GitHub'dan {self.target_type.upper()} paketi indiriliyor...")
            headers = {"User-Agent": "LinuxTrayAI-Updater/2.1"}
            with requests.get(self.asset_url, headers=headers, stream=True, timeout=45) as r:
                r.raise_for_status()
                total = int(r.headers.get("content-length", 0))
                downloaded = 0
                with open(tmp_archive, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1024 * 512):
                        if chunk:
                            f.write(chunk)
                            downloaded += len(chunk)
                            if total > 0:
                                pct = 10 + int((downloaded / total) * 65)
                                self.progress_msg.emit(
                                    pct,
                                    f"İndiriliyor ({self.target_type.upper()})... ({downloaded // (1024*1024)} / {total // (1024*1024)} MB)"
                                )

            self.progress_msg.emit(78, "Arşiv açılıyor ve eski kütüphaneler temizleniyor...")
            if ext == ".zip":
                with zipfile.ZipFile(tmp_archive, "r") as z:
                    z.extractall(extract_dir)
            else:
                with tarfile.open(tmp_archive, "r:*") as t:
                    t.extractall(extract_dir)

            server_src = None
            so_files = []
            for root, _, files in os.walk(extract_dir):
                for file in files:
                    full_p = os.path.join(root, file)
                    if file == "llama-server" and not os.path.islink(full_p):
                        server_src = full_p
                    elif ".so" in file:
                        so_files.append((full_p, file))

            if not server_src:
                raise RuntimeError("İndirilen arşivde 'llama-server' ikili dosyası bulunamadı!")

            self.progress_msg.emit(88, "Motor ve paylaşımlı kütüphaneler yerleştiriliyor...")
            _cleanup_old_llama_libs(self.engines_dir)

            for src_so, fname in so_files:
                dst_so = os.path.join(self.engines_dir, fname)
                _copy_file_or_symlink(src_so, dst_so)

            final_bin = os.path.join(self.engines_dir, dest_bin_name)
            tmp_bin = final_bin + ".new"
            shutil.copy2(server_src, tmp_bin)
            os.chmod(tmp_bin, 0o755)
            os.replace(tmp_bin, final_bin)

            self.progress_msg.emit(95, "Güncellenen motor doğrulanıyor...")
            self._verify_installed_binary(final_bin)

            self.progress_msg.emit(100, f"{dest_bin_name} ({self.target_type.upper()}) başarıyla güncellendi!")
            self.finished_ok.emit(self.target_type)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _build_from_source(self):
        missing = [c for c in ("git", "cmake") if shutil.which(c) is None]
        if shutil.which("g++") is None and shutil.which("clang++") is None:
            missing.append("g++")
        if missing:
            raise RuntimeError(
                f"Kaynak koddan derlemek için sistemde eksik araçlar var: {', '.join(missing)}.\n"
                "Lütfen 'Hazır Paket İndir (GitHub Release Binary)' kanalını seçin veya build-essential / cmake / git kurun."
            )

        dest_bin_name = "llama-server"
        host_env = get_clean_host_env()
        tmp_dir = tempfile.mkdtemp(prefix="linux_tray_ai_build_")
        build_dir = os.path.join(tmp_dir, "src")
        try:
            repo_url = self.turbo_repo
            if os.path.isdir(repo_url):
                self.progress_msg.emit(15, f"Yerel kaynak klasörü kopyalanıyor: {repo_url}...")
                shutil.copytree(repo_url, build_dir, symlinks=True)
            else:
                self.progress_msg.emit(10, f"Kaynak kod çekiliyor ({repo_url})...")
                clone_cmd = ["git", "clone", "--depth", "1", "--tags"]
                if self.turbo_branch:
                    clone_cmd.extend(["-b", self.turbo_branch])
                clone_cmd.extend([repo_url, build_dir])
                self._run_checked(clone_cmd, env=host_env, label="git clone")

            cmake_args = [
                "cmake", "-B", "build",
                "-DBUILD_SHARED_LIBS=ON",
                "-DCMAKE_INSTALL_RPATH=$ORIGIN",
                "-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON",
                "-DLLAMA_CURL=OFF",
                "-DGGML_NATIVE=ON"
            ]
            if self.target_type == "vulkan":
                cmake_args.append("-DGGML_VULKAN=ON")
            elif self.target_type == "rocm":
                cmake_args.append("-DGGML_HIP=ON")
            elif self.target_type == "cuda":
                cmake_args.append("-DGGML_CUDA=ON")

            self.progress_msg.emit(35, f"CMake yapılandırılıyor ({self.target_type.upper()})...")
            self._run_checked(cmake_args, cwd=build_dir, env=host_env, label="cmake configure")

            cores = str(os.cpu_count() or 4)
            self.progress_msg.emit(60, f"{dest_bin_name} {cores} çekirdek ile derleniyor...")
            self._run_checked(
                ["cmake", "--build", "build", "--config", "Release", "--target", "llama-server", f"-j{cores}"],
                cwd=build_dir,
                env=host_env,
                label="cmake build"
            )

            built_bin = os.path.join(build_dir, "build", "bin", "llama-server")
            if not os.path.exists(built_bin):
                for r, _, f_list in os.walk(os.path.join(build_dir, "build")):
                    if "llama-server" in f_list and not os.path.islink(os.path.join(r, "llama-server")):
                        built_bin = os.path.join(r, "llama-server")
                        break
            if not os.path.exists(built_bin):
                raise FileNotFoundError("Derleme sonrası llama-server ikili dosyası bulunamadı!")

            self.progress_msg.emit(90, "Eski kütüphaneler temizleniyor ve yeni motor yerleştiriliyor...")
            _cleanup_old_llama_libs(self.engines_dir)

            for root, _, files in os.walk(os.path.join(build_dir, "build")):
                for file in files:
                    if ".so" in file:
                        src_so = os.path.join(root, file)
                        dst_so = os.path.join(self.engines_dir, file)
                        try:
                            _copy_file_or_symlink(src_so, dst_so)
                        except Exception:
                            pass

            final_dest = os.path.join(self.engines_dir, dest_bin_name)
            tmp_dest = final_dest + ".new"
            shutil.copy2(built_bin, tmp_dest)
            os.chmod(tmp_dest, 0o755)
            os.replace(tmp_dest, final_dest)

            self.progress_msg.emit(96, "Derlenen motor doğrulanıyor...")
            self._verify_installed_binary(final_dest)

            self.progress_msg.emit(100, f"{dest_bin_name} ({self.target_type.upper()}) başarıyla derlendi ve kuruldu!")
            self.finished_ok.emit(self.target_type)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
