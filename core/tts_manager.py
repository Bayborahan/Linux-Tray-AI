import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import requests
from PyQt6.QtCore import QThread, pyqtSignal
from core.engine_updater import get_clean_host_env

PIPER_DIR = os.path.expanduser("~/.local/share/tray-ai/piper")
PIPER_VOICES_DIR = os.path.join(PIPER_DIR, "voices")
os.makedirs(PIPER_VOICES_DIR, exist_ok=True)

TTS_AUDIO_TMP = "/tmp/tray_ai_tts.wav"

PIPER_RELEASE_URLS = {
    "x86_64": "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_linux_x86_64.tar.gz",
    "aarch64": "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_linux_aarch64.tar.gz",
}

PIPER_VOICE_CATALOG = {
    "tr": {
        "name": "tr_TR-dfki-medium",
        "label": "Türkçe (DFKI Medium)",
        "onnx_url": "https://huggingface.co/rhasspy/piper-voices/resolve/main/tr/tr_TR/dfki/medium/tr_TR-dfki-medium.onnx",
        "json_url": "https://huggingface.co/rhasspy/piper-voices/resolve/main/tr/tr_TR/dfki/medium/tr_TR-dfki-medium.onnx.json",
    },
    "en": {
        "name": "en_US-lessac-medium",
        "label": "English (Lessac Medium)",
        "onnx_url": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx",
        "json_url": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json",
    },
}


def find_piper_binary() -> str:
    local_bin = os.path.join(PIPER_DIR, "piper", "piper")
    if os.path.isfile(local_bin) and os.access(local_bin, os.X_OK):
        return local_bin
    alt_bin = os.path.join(PIPER_DIR, "piper")
    if os.path.isfile(alt_bin) and os.access(alt_bin, os.X_OK):
        return alt_bin
    return shutil.which("piper") or ""


def get_voice_onnx_path(lang: str = "tr") -> str:
    key = "en" if lang == "en" else "tr"
    meta = PIPER_VOICE_CATALOG[key]
    return os.path.join(PIPER_VOICES_DIR, f"{meta['name']}.onnx")


def is_piper_ready(lang: str = "tr") -> bool:
    onnx = get_voice_onnx_path(lang)
    return bool(find_piper_binary() and os.path.isfile(onnx) and os.path.isfile(onnx + ".json"))


def clean_text_for_speech(text: str) -> str:
    """Strips markdown formatting, code fences, and URLs for natural speech synthesis."""
    t = re.sub(r"```.*?```", " kod bloğu ", text or "", flags=re.DOTALL)
    t = re.sub(r"`([^`]+)`", r"\1", t)
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"[*_#>\[\]()~]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:1800]


def _pick_audio_player() -> list:
    if shutil.which("paplay"):
        return ["paplay"]
    if shutil.which("pw-play"):
        return ["pw-play"]
    if shutil.which("aplay"):
        return ["aplay", "-q"]
    return []


class PiperDownloadWorker(QThread):
    progress = pyqtSignal(int, str)
    finished_ok = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self, lang: str = "tr"):
        super().__init__()
        self.lang = "en" if lang == "en" else "tr"

    def _download_file(self, url: str, dest: str, start_pct: int, span_pct: int, label: str):
        r = requests.get(url, stream=True, timeout=45, allow_redirects=True)
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        done = 0
        part = dest + ".part"
        with open(part, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 128):
                if chunk:
                    f.write(chunk)
                    done += len(chunk)
                    if total > 0:
                        pct = start_pct + int((done / total) * span_pct)
                        self.progress.emit(min(99, pct), f"{label} ({done // (1024*1024)} / {max(1, total // (1024*1024))} MB)")
        os.replace(part, dest)

    def run(self):
        tmp_dir = None
        try:
            os.makedirs(PIPER_VOICES_DIR, exist_ok=True)
            if not find_piper_binary():
                arch = platform.machine().lower()
                arch_key = "aarch64" if ("aarch64" in arch or "arm64" in arch) else "x86_64"
                bin_url = PIPER_RELEASE_URLS[arch_key]
                tmp_dir = tempfile.mkdtemp(prefix="tray_ai_piper_")
                tar_path = os.path.join(tmp_dir, "piper.tar.gz")
                self.progress.emit(5, "Piper TTS motoru indiriliyor...")
                self._download_file(bin_url, tar_path, 5, 40, "Piper motoru")
                self.progress.emit(48, "Piper TTS arşivi açılıyor...")
                with tarfile.open(tar_path, "r:gz") as tf:
                    tf.extractall(PIPER_DIR)
                pbin = find_piper_binary()
                if pbin:
                    os.chmod(pbin, 0o755)

            meta = PIPER_VOICE_CATALOG[self.lang]
            onnx_dest = get_voice_onnx_path(self.lang)
            json_dest = onnx_dest + ".json"

            if not os.path.isfile(onnx_dest):
                self.progress.emit(52, f"{meta['label']} ses modeli indiriliyor...")
                self._download_file(meta["onnx_url"], onnx_dest, 52, 42, meta["label"])

            if not os.path.isfile(json_dest):
                self.progress.emit(95, "Ses yapılandırması indiriliyor...")
                self._download_file(meta["json_url"], json_dest, 95, 4, "Ses config")

            self.progress.emit(100, f"Piper TTS ({meta['label']}) hazır!")
            self.finished_ok.emit(onnx_dest)
        except Exception as e:
            self.error.emit(str(e))
        finally:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)


class TTSWorker(QThread):
    started_speaking = pyqtSignal()
    finished_speaking = pyqtSignal()
    error = pyqtSignal(str)

    def __init__(self, text: str, lang: str = "tr"):
        super().__init__()
        self.text = clean_text_for_speech(text)
        self.lang = "en" if lang == "en" else "tr"
        self._proc = None
        self._aborted = False

    def stop_speaking(self):
        self._aborted = True
        try:
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=1.0)
                except Exception:
                    self._proc.kill()
        except Exception:
            pass

    def run(self):
        if not self.text:
            self.finished_speaking.emit()
            return

        env = get_clean_host_env()
        piper_bin = find_piper_binary()
        onnx_path = get_voice_onnx_path(self.lang)
        player = _pick_audio_player()

        try:
            if piper_bin and os.path.isfile(onnx_path) and os.path.isfile(onnx_path + ".json") and player:
                piper_dir = os.path.dirname(piper_bin)
                piper_env = dict(env)
                existing_ld = piper_env.get("LD_LIBRARY_PATH", "")
                piper_env["LD_LIBRARY_PATH"] = f"{piper_dir}:{existing_ld}" if existing_ld else piper_dir

                self._proc = subprocess.Popen(
                    [piper_bin, "--model", onnx_path, "--output_file", TTS_AUDIO_TMP],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                    env=piper_env,
                )
                _, err_out = self._proc.communicate(input=self.text + "\n", timeout=60)
                if self._aborted:
                    self.finished_speaking.emit()
                    return
                if self._proc.returncode != 0 or not os.path.isfile(TTS_AUDIO_TMP):
                    self.error.emit(f"Piper TTS sentez hatası: {(err_out or '')[:180]}")
                    return

                self.started_speaking.emit()
                self._proc = subprocess.Popen(player + [TTS_AUDIO_TMP], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
                self._proc.wait(timeout=180)
                self.finished_speaking.emit()
                return

            # Graceful fallback to espeak-ng if installed on system
            espeak_bin = shutil.which("espeak-ng") or shutil.which("espeak")
            if espeak_bin:
                self.started_speaking.emit()
                self._proc = subprocess.Popen(
                    [espeak_bin, "-v", "tr" if self.lang == "tr" else "en", self.text],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                )
                self._proc.wait(timeout=180)
                self.finished_speaking.emit()
                return

            self.error.emit("Sesli yanıt için Piper TTS modeli indirilmemiş.")
        except Exception as e:
            if not self._aborted:
                self.error.emit(f"TTS hatası: {e}")
        finally:
            self._proc = None
