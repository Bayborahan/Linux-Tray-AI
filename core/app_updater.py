import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import requests
from PyQt6.QtCore import QThread, pyqtSignal

from core.version import APP_VERSION, GITHUB_API_LATEST_URL, GITHUB_RELEASES_URL
from core.engine_updater import get_clean_host_env


def parse_version(ver_str: str) -> tuple:
    """Parses semantic version strings like 'v1.2.3' or '1.2.0-rc1' into comparable int tuples."""
    cleaned = (ver_str or "").strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned)
    if not nums:
        return (0, 0, 0)
    parts = [int(n) for n in nums[:4]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer_version(latest_tag: str, current_ver: str = APP_VERSION) -> bool:
    return parse_version(latest_tag) > parse_version(current_ver)


def detect_package_format() -> str:
    """Detects whether the host Linux system uses .deb or .rpm packages."""
    if shutil.which("dpkg") or shutil.which("apt-get") or shutil.which("apt"):
        return "deb"
    if shutil.which("rpm") or shutil.which("dnf") or shutil.which("zypper"):
        return "rpm"
    return "unknown"


def is_packaged_install() -> bool:
    return bool(getattr(sys, "frozen", False) or os.path.abspath(sys.executable).startswith("/opt/linux-tray-ai"))


def select_release_package_asset(assets: list, pkg_fmt: str = None) -> dict:
    """Picks the matching .deb or .rpm asset for the current Linux CPU architecture."""
    fmt = pkg_fmt or detect_package_format()
    if fmt not in ("deb", "rpm"):
        return {}

    machine = platform.machine().lower()
    is_arm64 = ("aarch64" in machine) or ("arm64" in machine)
    ext = f".{fmt}"

    candidates = []
    for a in (assets or []):
        name = a.get("name", "")
        nl = name.lower()
        if not nl.endswith(ext):
            continue
        if any(bad in nl for bad in (".sha256", ".sig", ".asc", ".zsync")):
            continue
        asset_is_arm = any(tok in nl for tok in ("arm64", "aarch64"))
        asset_is_x64 = any(tok in nl for tok in ("amd64", "x86_64", "x64"))
        if is_arm64 and asset_is_x64 and not asset_is_arm:
            continue
        if not is_arm64 and asset_is_arm and not asset_is_x64:
            continue
        candidates.append({
            "name": name,
            "url": a.get("browser_download_url", ""),
            "size_mb": round(a.get("size", 0) / (1024 * 1024), 1),
        })

    return candidates[0] if candidates else {}


class AppUpdateChecker(QThread):
    update_checked = pyqtSignal(dict)
    error_occurred = pyqtSignal(str)

    def __init__(self, current_version: str = APP_VERSION):
        super().__init__()
        self.current_version = current_version

    def run(self):
        try:
            headers = {
                "Accept": "application/vnd.github+json",
                "User-Agent": f"Linux-Tray-AI/{self.current_version}",
            }
            resp = requests.get(GITHUB_API_LATEST_URL, headers=headers, timeout=12)
            if resp.status_code == 404:
                self.update_checked.emit({
                    "current_version": self.current_version,
                    "latest_tag": f"v{self.current_version}",
                    "latest_version": self.current_version,
                    "has_update": False,
                    "release_notes": "Henüz yayınlanmış bir GitHub sürümü bulunamadı.",
                    "html_url": GITHUB_RELEASES_URL,
                    "published_at": "",
                    "pkg_format": detect_package_format(),
                    "asset": {},
                    "is_packaged": is_packaged_install(),
                })
                return
            resp.raise_for_status()
            data = resp.json()

            latest_tag = data.get("tag_name", f"v{self.current_version}")
            latest_ver = latest_tag.lstrip("vV")
            pkg_fmt = detect_package_format()
            asset = select_release_package_asset(data.get("assets", []), pkg_fmt)

            self.update_checked.emit({
                "current_version": self.current_version,
                "latest_tag": latest_tag,
                "latest_version": latest_ver,
                "has_update": is_newer_version(latest_tag, self.current_version),
                "release_notes": (data.get("body") or "").strip(),
                "html_url": data.get("html_url") or GITHUB_RELEASES_URL,
                "published_at": (data.get("published_at") or "")[:10],
                "pkg_format": pkg_fmt,
                "asset": asset,
                "is_packaged": is_packaged_install(),
            })
        except Exception as e:
            self.error_occurred.emit(f"GitHub sürüm kontrolü başarısız: {e}")


class AppUpdateInstaller(QThread):
    progress_msg = pyqtSignal(int, str)
    finished_ok = pyqtSignal(str)
    error_occurred = pyqtSignal(str)

    def __init__(self, asset_url: str, asset_name: str, pkg_format: str = "deb"):
        super().__init__()
        self.asset_url = asset_url
        self.asset_name = asset_name
        self.pkg_format = pkg_format

    def _verify_package_magic(self, path: str):
        if not os.path.isfile(path) or os.path.getsize(path) < 4096:
            raise RuntimeError("İndirilen paket dosyası bozuk veya eksik.")
        with open(path, "rb") as f:
            magic = f.read(8)
        if self.pkg_format == "deb" and not magic.startswith(b"!<arch>\n"):
            raise RuntimeError("İndirilen dosya geçerli bir .deb paketi değil.")
        if self.pkg_format == "rpm" and not magic.startswith(b"\xed\xab\xee\xdb"):
            raise RuntimeError("İndirilen dosya geçerli bir .rpm paketi değil.")

    def run(self):
        tmp_dir = None
        try:
            if not self.asset_url:
                raise RuntimeError("Bu sistem için indirilebilir paket bağlantısı bulunamadı.")

            tmp_dir = tempfile.mkdtemp(prefix="linux_tray_ai_upd_")
            pkg_path = os.path.join(tmp_dir, self.asset_name or f"linux-tray-ai.{self.pkg_format}")

            self.progress_msg.emit(5, f"{self.asset_name} indiriliyor...")
            headers = {"User-Agent": f"Linux-Tray-AI/{APP_VERSION}"}
            resp = requests.get(self.asset_url, headers=headers, stream=True, timeout=60, allow_redirects=True)
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            downloaded = 0

            with open(pkg_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = 5 + int((downloaded / total) * 65)
                            mb_done = downloaded / (1024 * 1024)
                            mb_tot = max(0.1, total / (1024 * 1024))
                            self.progress_msg.emit(min(70, pct), f"İndiriliyor: {mb_done:.1f} / {mb_tot:.1f} MB")

            self.progress_msg.emit(74, "Paket bütünlüğü doğrulanıyor...")
            self._verify_package_magic(pkg_path)

            env = get_clean_host_env()
            pkexec_bin = shutil.which("pkexec")
            if not pkexec_bin:
                raise RuntimeError(
                    f"Otomatik kurulum için 'pkexec' bulunamadı.\n"
                    f"Paketi manuel kurabilirsiniz: {pkg_path}"
                )

            self.progress_msg.emit(80, "Yönetici parolası bekleniyor ve yeni sürüm kuruluyor...")
            if self.pkg_format == "deb":
                if shutil.which("apt-get"):
                    cmd = [
                        pkexec_bin, "env", "DEBIAN_FRONTEND=noninteractive",
                        "apt-get", "install", "-y", "--reinstall", pkg_path
                    ]
                else:
                    cmd = [pkexec_bin, "dpkg", "-i", pkg_path]
            elif self.pkg_format == "rpm":
                if shutil.which("dnf"):
                    cmd = [pkexec_bin, "dnf", "install", "-y", pkg_path]
                elif shutil.which("zypper"):
                    cmd = [pkexec_bin, "zypper", "--non-interactive", "install", "--allow-unsigned-rpm", pkg_path]
                else:
                    cmd = [pkexec_bin, "rpm", "-Uvh", "--replacepkgs", pkg_path]
            else:
                raise RuntimeError(f"Desteklenmeyen paket biçimi: {self.pkg_format}")

            proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=240)
            if proc.returncode == 126:
                raise RuntimeError("Güncelleme yönetici parolası penceresinden iptal edildi.")
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()[-400:]
                raise RuntimeError(f"Paket kurulumu başarısız (kod {proc.returncode}):\n{detail}")

            self.progress_msg.emit(100, "Yeni sürüm başarıyla kuruldu!")
            self.finished_ok.emit(self.asset_name)
        except Exception as e:
            self.error_occurred.emit(str(e))
        finally:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)
