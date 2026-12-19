import json
import time
import base64
import os
import platform
import re
import shlex
import shutil
import subprocess
import requests
from PyQt6.QtCore import QThread, pyqtSignal, Qt, QTimer, QSize
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox,
    QPushButton, QLineEdit, QScrollArea, QMessageBox,
    QFileDialog, QFrame, QComboBox, QWidget, QPlainTextEdit,
    QInputDialog, QApplication
)
from PyQt6.QtGui import QPixmap
from ui.styles import DARK_STYLE
from ui.icons import set_btn_icon, svg_icon, svg_label, svg_pixmap
from core.engine_updater import get_clean_host_env


def _detect_host_context(cwd=None) -> str:
    """Collects lightweight, static Linux host info so the SysAdmin agent knows the distro/pkg manager."""
    distro = "Linux"
    try:
        if os.path.exists("/etc/os-release"):
            with open("/etc/os-release", "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if line.startswith("PRETTY_NAME="):
                        distro = line.split("=", 1)[1].strip().strip('"').strip("'")
                        break
    except Exception:
        pass

    kernel = platform.release() or "unknown"
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or "user"
    work_dir = cwd or os.path.expanduser("~")
    pkg_mgr = next((pm for pm in ("apt", "dnf", "pacman", "zypper", "apk") if shutil.which(pm)), "unknown")
    return f"Sistem: {distro} | Çekirdek: {kernel} | Kullanıcı: {user} | Çalışma Dizini: {work_dir} | Paket Yöneticisi: {pkg_mgr}"


def build_sysadmin_prompt(cwd=None) -> str:
    ctx = _detect_host_context(cwd)
    return (
        "Sen Linux masaüstü ortamına entegre, deneyimli ve dikkatli bir Sistem Yöneticisi Asistanısın (Linux SysAdmin Copilot).\n"
        f"Ortam Bilgisi: {ctx}\n\n"
        "DAVRANIŞ KURALLARI (KESİNLİKLE UY):\n"
        "1. SELAMLAMA VE SOHBET KURALI: Kullanıcı sadece selamlaşıyorsa ('merhaba', 'selam', 'nasılsın', 'günaydın', 'teşekkürler' vb.) "
        "veya sistemde inceleme/işlem gerektirmeyen genel bir soru soruyorsa ASLA ```bash``` bloğu yazma ve HİÇBİR komut çalıştırma! "
        "Yalnızca doğal, kısa ve yardımcı bir yanıt vererek nasıl destek olabileceğini sor.\n"
        "2. YALNIZCA İSTENDİĞİNDE KOMUT ÖNER: Sadece kullanıcı sistem durumu, donanım, disk, bellek, ağ, servis, paket, log, dosya işlemi "
        "veya bir hata giderme talep ettiğinde amaca yönelik tek bir ```bash ... ``` bloğu ver.\n"
        "3. YETKİ VE ROOT (SUDO) İŞLEMLERİ: Paket kurma/güncelleme, servis yönetimi, güvenlik duvarı, sürücü veya sistem yapılandırması gibi "
        "yönetici (root) yetkisi gerektiren durumlarda komutu normal şekilde `sudo ...` ile önerebilirsin. Arayüz bu tür komutlarda kullanıcıdan "
        "açık onay ve sistem parolası (Linux Polkit / parola penceresi) isteyerek komutu güvenli biçimde çalıştıracaktır.\n"
        "4. ETKİLEŞİMSİZ VE TEMİZ KOMUTLAR: Sayfalayıcıda takılmaması için `--no-pager`, `-n 40` gibi bayraklar kullan. Kullanıcı istemeden tüm "
        "sistemi tarayan uzun komut zincirleri yazma.\n"
        "5. KISA AÇIKLAMA: Komut önerirken önce tek cümleyle ne yapacağını açıkla, ardından ```bash ... ``` bloğunu ver. Çıktı döndüğünde "
        "sonucu anlaşılır Türkçe ile özetle."
    )


PERSONAS = {
    "sysadmin": build_sysadmin_prompt(),
    "coder": "You are an expert senior software engineer specializing in Linux, C, Python, and system architecture. Provide clean, production-ready code with concise explanations.",
    "general": "You are a helpful, concise, and highly intelligent AI assistant.",
    "reasoning": "You are a deep logical reasoning engine. Think carefully step by step before answering.",
    "concise": "Answer directly and concisely without unnecessary introductory or concluding remarks."
}

MAX_AUTO_STEPS = 4

_GREETING_WORDS = {
    "merhaba", "mrb", "selam", "selamlar", "slm", "hey", "hi", "hello", "hola",
    "günaydın", "gunaydin", "tünaydın", "tunaydin", "iyi", "akşamlar", "aksamlar",
    "geceler", "günler", "gunler", "nasılsın", "nasilsin", "nasılsınız", "nasilsiniz",
    "naber", "ne", "haber", "teşekkürler", "tesekkurler", "teşekkür", "tesekkur",
    "sağol", "sagol", "eyvallah", "tamam", "ok", "okay", "peki", "olur",
    "görüşürüz", "gorusuruz", "hoşçakal", "hoscakal", "bay", "bye", "thanks", "thank", "you"
}


def is_casual_greeting(text: str) -> bool:
    """Returns True for short casual greetings/pleasantries so autonomous terminal execution never triggers."""
    cleaned = re.sub(r"[^\w\sçğıöşüÇĞİÖŞÜ]", " ", (text or "").lower()).strip()
    words = [w for w in cleaned.split() if w]
    if not words or len(words) > 4:
        return False
    return all(w in _GREETING_WORDS for w in words)


# Strict allowlist for autonomous read-only system inspection commands
_SHELL_METACHARS = (";", "&&", "||", "|", ">", "<", "`", "$(", "\n", "\r", "&")
_SAFE_DIRECT_CMDS = {
    "uname", "uptime", "free", "df", "lsblk", "lscpu", "lspci", "lsusb",
    "sensors", "ps", "hostnamectl", "timedatectl", "lsb_release", "whoami", "id", "pwd",
    "date", "nproc", "nvidia-smi", "rocm-smi", "vulkaninfo", "glxinfo",
    "ls", "stat", "which", "lsmod", "vmstat", "iostat", "mpstat", "ss",
    "findmnt", "inxi", "fastfetch", "neofetch", "du", "wc"
}
_SAFE_READ_PATHS = (
    "/proc/", "/sys/", "/etc/os-release", "/etc/lsb-release",
    "/etc/hostname", "/etc/fstab", "/etc/hosts"
)

_DANGEROUS_PATTERNS = [
    re.compile(r"\brm\s+-[^\n]*r[^\n]*f[^\n]*\s+/(?:\*|\s|$)", re.IGNORECASE),
    re.compile(r"\brm\s+-[^\n]*f[^\n]*r[^\n]*\s+/(?:\*|\s|$)", re.IGNORECASE),
    re.compile(r"\bmkfs(?:\.[a-z0-9]+)?\b", re.IGNORECASE),
    re.compile(r"\bdd\b[^\n]*\bof=/dev/", re.IGNORECASE),
    re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"),
    re.compile(r"\bchmod\s+-R\s+777\s+/(?:\s|$)", re.IGNORECASE),
    re.compile(r">\s*/dev/(?:sd|nvme|vd|hd)", re.IGNORECASE),
    re.compile(r"\b(?:wipefs|shred|shutdown|reboot|poweroff)\b", re.IGNORECASE),
    re.compile(r"\bsystemctl\s+(?:poweroff|reboot|halt)\b", re.IGNORECASE),
]


def is_root_command(command: str) -> bool:
    """Detects whether the command explicitly requests sudo/pkexec elevation."""
    return bool(re.search(r"(?:^|[;&|\s])(?:sudo|pkexec)\b", (command or "").strip()))


def is_dangerous_command(command: str) -> bool:
    """Detects high-risk destructive or power-state commands requiring explicit warning confirmation."""
    cmd = (command or "").strip()
    return any(pat.search(cmd) for pat in _DANGEROUS_PATTERNS)


def strip_leading_sudo(command: str) -> str:
    """Removes redundant sudo/pkexec prefixes before running inside an elevated root shell."""
    cmd = (command or "").strip()
    # Replace sudo/pkexec at start or immediately after && / || / ;
    cmd = re.sub(r"(^|&&|\|\||;)\s*(?:sudo(?:\s+-[A-Za-z]+)*|pkexec)\s+", r"\1 ", cmd)
    return cmd.strip()


def is_safe_readonly_command(command: str) -> bool:
    """
    Returns True ONLY for single, non-chained, read-only diagnostic commands.
    Prevents shell injection / destructive commands from auto-executing without approval.
    """
    cmd = (command or "").strip()
    if not cmd or any(tok in cmd for tok in _SHELL_METACHARS):
        return False

    try:
        parts = shlex.split(cmd)
    except ValueError:
        return False

    if not parts:
        return False

    exe = os.path.basename(parts[0]).lower()
    args = parts[1:]

    if exe in _SAFE_DIRECT_CMDS:
        return True

    if exe == "systemctl" and args and args[0] in ("status", "is-active", "is-enabled", "list-units", "list-timers", "list-failed", "--failed"):
        return True

    if exe == "journalctl":
        forbidden = {"--vacuum-size", "--vacuum-time", "--vacuum-files", "--rotate", "--flush", "--sync"}
        return not any(a in forbidden for a in args)

    if exe == "ip" and args and args[0] in ("a", "addr", "address", "r", "route", "link", "neigh"):
        return not any(a in ("add", "del", "delete", "set", "flush", "replace", "change") for a in args[1:])

    if exe == "nmcli" and args and args[0] in ("general", "device", "dev", "connection", "con", "radio"):
        return not any(a in ("up", "down", "add", "delete", "del", "modify", "mod", "connect", "disconnect", "on", "off") for a in args[1:])

    if exe == "swapon" and args and all(a in ("--show", "-s", "--bytes") for a in args):
        return True

    if exe == "dmesg":
        forbidden = {"-c", "-C", "--clear", "--read-clear", "-n", "--console-level", "-D", "-E"}
        return not any(a in forbidden for a in args)

    if exe == "dpkg" and args and args[0] in ("-l", "--list", "-s", "--status", "-L", "--listfiles"):
        return True

    if exe == "apt" and args and args[0] in ("list", "show", "policy", "search"):
        return True

    if exe == "rpm" and args and any(a.startswith("-q") for a in args):
        return True

    if exe == "pacman" and args and any(a.startswith("-Q") for a in args):
        return True

    if exe in ("flatpak", "snap") and args and args[0] in ("list", "info"):
        return True

    if exe == "top" and "-b" in args and any(a in ("-n1", "-n", "1") for a in args):
        return True

    if exe in ("cat", "head", "tail"):
        file_args = [a for a in args if not a.startswith("-")]
        if not file_args:
            return False
        return all(any(os.path.normpath(fa).startswith(p) for p in _SAFE_READ_PATHS) for fa in file_args)

    return False


def format_output_for_model(text: str, limit: int = 4500) -> str:
    """Preserves both head and tail when truncating long command output for the LLM."""
    if not text or len(text) <= limit:
        return text
    head_len = int(limit * 0.6)
    tail_len = limit - head_len - 60
    omitted = len(text) - head_len - tail_len
    return f"{text[:head_len]}\n\n... [{omitted} karakter kısaltıldı] ...\n\n{text[-tail_len:]}"


_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
_DOC_EXTS = (
    ".txt", ".log", ".md", ".py", ".js", ".ts", ".tsx", ".jsx", ".c", ".cpp", ".h", ".hpp",
    ".rs", ".go", ".java", ".sh", ".bash", ".zsh", ".json", ".yaml", ".yml", ".toml",
    ".ini", ".conf", ".cfg", ".xml", ".html", ".css", ".sql", ".csv", ".service",
    ".desktop", ".env", ".pdf", ".diff", ".patch"
)


def is_supported_doc_file(path: str) -> bool:
    low = os.path.basename(path or "").lower()
    if low in ("makefile", "dockerfile", "cmakelists.txt", "hosts", "fstab"):
        return True
    return low.endswith(_DOC_EXTS)


def extract_document_text(file_path: str, max_chars: int = 24000) -> tuple:
    """
    Reads local text/code/log or PDF files for chat context injection.
    Returns (content_text, line_count, ext_tag).
    """
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".pdf":
        raw_text = ""
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            try:
                raw_text = subprocess.check_output(
                    [pdftotext, "-layout", file_path, "-"],
                    stderr=subprocess.DEVNULL,
                    text=True,
                    env=get_clean_host_env(),
                    timeout=20,
                )
            except Exception:
                raw_text = ""
        if not raw_text:
            try:
                import pypdf
                reader = pypdf.PdfReader(file_path)
                raw_text = "\n\n".join((p.extract_text() or "") for p in reader.pages)
            except Exception:
                pass
        if not raw_text.strip():
            raise ValueError("PDF içeriği okunamadı (metin katmanı yok veya pdftotext eksik).")
        lines = raw_text.count("\n") + 1
        return format_output_for_model(raw_text.strip(), limit=max_chars), lines, "text"

    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        raw_text = f.read()
    lines = raw_text.count("\n") + 1
    lang_tag = ext.lstrip(".") or "text"
    return format_output_for_model(raw_text, limit=max_chars), lines, lang_tag


class ChatInputEdit(QPlainTextEdit):
    """Multi-line chat input: Enter sends, Shift+Enter inserts a newline, height grows automatically."""
    submit_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPlaceholderText("Mesaj yazın (Enter: Gönder, Shift+Enter: Yeni Satır)...")
        self.setFixedHeight(38)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("""
            QPlainTextEdit {
                background-color: #24283b;
                border: 1px solid #414868;
                border-radius: 6px;
                padding: 7px 10px;
                color: #c0caf5;
                font-size: 13px;
            }
            QPlainTextEdit:focus {
                border: 1px solid #7aa2f7;
                background-color: #1f2335;
            }
        """)
        self.textChanged.connect(self._adjust_height)

    def _adjust_height(self):
        doc_lines = max(1, self.document().blockCount())
        target_h = min(120, max(38, 18 + doc_lines * 20))
        if self.height() != target_h:
            self.setFixedHeight(target_h)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
            else:
                self.submit_requested.emit()
                event.accept()
            return
        super().keyPressEvent(event)


class CommandExecWorker(QThread):
    finished_output = pyqtSignal(str, int)

    def __init__(self, command, use_root=False, sudo_pwd=None, cwd=None, timeout=120):
        super().__init__()
        self.command = command
        self.use_root = use_root
        self.sudo_pwd = sudo_pwd
        self.cwd = cwd or os.path.expanduser("~")
        self.timeout = timeout
        self._proc = None
        self._aborted = False

    def terminate_process(self):
        self._aborted = True
        try:
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=1.5)
                except Exception:
                    self._proc.kill()
        except Exception:
            pass

    def run(self):
        try:
            env = get_clean_host_env()
            env["DEBIAN_FRONTEND"] = "noninteractive"
            env["SYSTEMD_PAGER"] = "cat"
            env["PAGER"] = "cat"
            run_cwd = self.cwd if (self.cwd and os.path.isdir(self.cwd)) else os.path.expanduser("~")

            if self.use_root:
                inner_cmd = strip_leading_sudo(self.command)
                wrapped_cmd = f"cd {shlex.quote(run_cwd)} && {inner_cmd}"
                has_gui = bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))
                pkexec_bin = shutil.which("pkexec")

                if pkexec_bin and has_gui and self.sudo_pwd is None:
                    self._proc = subprocess.Popen(
                        [
                            pkexec_bin, "env",
                            "DEBIAN_FRONTEND=noninteractive",
                            "SYSTEMD_PAGER=cat",
                            "PAGER=cat",
                            "/bin/bash", "-c", wrapped_cmd,
                        ],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        env=env,
                        cwd=run_cwd,
                    )
                    out, _ = self._proc.communicate(timeout=self.timeout)
                    ret = self._proc.returncode
                    if ret == 126:
                        self.finished_output.emit("Yönetici kimlik doğrulaması kullanıcı tarafından iptal edildi.", 126)
                        return
                elif self.sudo_pwd is not None:
                    self._proc = subprocess.Popen(
                        [
                            "sudo", "-S", "-p", "", "env",
                            "DEBIAN_FRONTEND=noninteractive",
                            "SYSTEMD_PAGER=cat",
                            "PAGER=cat",
                            "/bin/bash", "-c", wrapped_cmd,
                        ],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        env=env,
                        cwd=run_cwd,
                    )
                    out, _ = self._proc.communicate(input=self.sudo_pwd + "\n", timeout=self.timeout)
                    ret = self._proc.returncode
                else:
                    self.finished_output.emit("Root yetkisi için pkexec veya parola bulunamadı.", -1)
                    return
            else:
                self._proc = subprocess.Popen(
                    ["/bin/bash", "-c", self.command],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    env=env,
                    cwd=run_cwd,
                )
                out, _ = self._proc.communicate(timeout=self.timeout)
                ret = self._proc.returncode

            if self._aborted:
                self.finished_output.emit("Komut kullanıcı tarafından durduruldu.", -1)
                return

            clean_out = out.strip() if out else "[Komut başarıyla çalıştı (Çıktı yok)]"
            self.finished_output.emit(clean_out, ret)
        except subprocess.TimeoutExpired:
            self.terminate_process()
            self.finished_output.emit(f"Komut zaman aşımına uğradı ({self.timeout}s) ve durduruldu.", -1)
        except Exception as e:
            self.finished_output.emit(f"Komut çalıştırma hatası: {e}", -1)


class TerminalActionWidget(QFrame):
    def __init__(self, command, chat_dialog_ref, auto_exec=False, parent=None):
        super().__init__(parent)
        self.command = command.strip()
        self.chat_dialog = chat_dialog_ref
        self.is_sudo = is_root_command(self.command)
        self.is_dangerous = is_dangerous_command(self.command)
        self.output_text = ""
        self.worker = None

        border_accent = "#f7768e" if self.is_dangerous else ("#ff9e64" if self.is_sudo else "#7aa2f7")
        self.setStyleSheet(f"""
            QFrame#termCard {{
                background-color: #0f111a;
                border: 1px solid #292e42;
                border-left: 3px solid {border_accent};
                border-radius: 8px;
                margin-top: 6px;
            }}
        """)
        self.setObjectName("termCard")

        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(6)

        h_top = QHBoxLayout()
        h_top.setSpacing(5)
        h_top.addWidget(svg_label("terminal", "#7dcfff", 13))
        lbl_head = QLabel("<b>Terminal Önerisi:</b> <code>bash</code>")
        lbl_head.setStyleSheet("color: #7dcfff; font-size: 11px;")
        h_top.addWidget(lbl_head)
        h_top.addStretch()

        if self.is_dangerous:
            badge_frame = QFrame()
            badge_frame.setStyleSheet("background: #3b1b24; border: 1px solid #f7768e; border-radius: 4px;")
            bh = QHBoxLayout(badge_frame)
            bh.setContentsMargins(5, 1, 6, 1)
            bh.setSpacing(4)
            bh.addWidget(svg_label("shield-alert", "#f7768e", 11))
            lbl_d = QLabel("Kritik / Riskli Komut")
            lbl_d.setStyleSheet("color: #f7768e; font-size: 10px; font-weight: bold; border: none; background: transparent;")
            bh.addWidget(lbl_d)
            h_top.addWidget(badge_frame)
        elif self.is_sudo:
            badge_frame = QFrame()
            badge_frame.setStyleSheet("background: #3d2f1f; border: 1px solid #ff9e64; border-radius: 4px;")
            bh = QHBoxLayout(badge_frame)
            bh.setContentsMargins(5, 1, 6, 1)
            bh.setSpacing(4)
            bh.addWidget(svg_label("shield", "#ff9e64", 11))
            lbl_s = QLabel("Yönetici Yetkisi (Root)")
            lbl_s.setStyleSheet("color: #ff9e64; font-size: 10px; font-weight: bold; border: none; background: transparent;")
            bh.addWidget(lbl_s)
            h_top.addWidget(badge_frame)
        elif not is_safe_readonly_command(self.command):
            badge_frame = QFrame()
            badge_frame.setStyleSheet("background: #24283b; border: 1px solid #414868; border-radius: 4px;")
            bh = QHBoxLayout(badge_frame)
            bh.setContentsMargins(5, 1, 6, 1)
            bh.setSpacing(4)
            bh.addWidget(svg_label("lock", "#e0af68", 11))
            lbl_m = QLabel("Manuel Onay")
            lbl_m.setStyleSheet("color: #e0af68; font-size: 10px; font-weight: bold; border: none; background: transparent;")
            bh.addWidget(lbl_m)
            h_top.addWidget(badge_frame)

        v.addLayout(h_top)

        self.lbl_cmd = QLabel(f"$ {self.command}")
        self.lbl_cmd.setWordWrap(True)
        self.lbl_cmd.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_cmd.setStyleSheet("""
            background: #16161e;
            color: #73daca;
            font-family: 'Ubuntu Mono', monospace;
            font-size: 12px;
            padding: 6px 8px;
            border-radius: 5px;
            border: 1px solid #292e42;
        """)
        v.addWidget(self.lbl_cmd)

        self.txt_term_out = QPlainTextEdit()
        self.txt_term_out.setReadOnly(True)
        self.txt_term_out.setFixedHeight(150)
        self.txt_term_out.setStyleSheet("""
            QPlainTextEdit {
                background-color: #090a10;
                color: #9ece6a;
                font-family: 'Ubuntu Mono', 'Courier New', monospace;
                font-size: 11px;
                border: 1px solid #1a1e2d;
                border-radius: 5px;
                padding: 6px;
            }
        """)
        self.txt_term_out.hide()
        v.addWidget(self.txt_term_out)

        h_btns = QHBoxLayout()
        h_btns.setSpacing(6)

        run_label = "Yönetici Yetkisiyle Çalıştır" if self.is_sudo else "Komutu Çalıştır"
        self.btn_run = QPushButton(run_label)
        set_btn_icon(self.btn_run, "shield" if self.is_sudo else "play", "#15161e", 13)
        self.btn_run.setAutoDefault(False)
        self.btn_run.setDefault(False)
        self.btn_run.setCursor(Qt.CursorShape.PointingHandCursor)
        run_bg = "#ff9e64" if self.is_sudo else "#7aa2f7"
        run_hv = "#ffb482" if self.is_sudo else "#89b4fa"
        self.btn_run.setStyleSheet(f"""
            QPushButton {{
                background: {run_bg};
                color: #15161e;
                font-weight: bold;
                font-size: 11px;
                padding: 5px 12px;
                border-radius: 5px;
            }}
            QPushButton:hover {{
                background: {run_hv};
            }}
        """)
        self.btn_run.clicked.connect(lambda: self.run_command(force_root=self.is_sudo))
        h_btns.addWidget(self.btn_run)

        self.btn_run_root = None
        if not self.is_sudo and not is_safe_readonly_command(self.command):
            self.btn_run_root = QPushButton("Root ile")
            set_btn_icon(self.btn_run_root, "shield", "#ff9e64", 12)
            self.btn_run_root.setAutoDefault(False)
            self.btn_run_root.setDefault(False)
            self.btn_run_root.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_run_root.setToolTip("Komutu yönetici (Polkit / sudo) yetkisiyle çalıştır")
            self.btn_run_root.setStyleSheet("""
                QPushButton {
                    background: #24283b;
                    color: #ff9e64;
                    border: 1px solid #ff9e64;
                    font-weight: bold;
                    font-size: 11px;
                    padding: 5px 9px;
                    border-radius: 5px;
                }
                QPushButton:hover {
                    background: #3d2f1f;
                }
            """)
            self.btn_run_root.clicked.connect(lambda: self.run_command(force_root=True))
            h_btns.addWidget(self.btn_run_root)

        self.btn_stop_cmd = QPushButton("Durdur")
        set_btn_icon(self.btn_stop_cmd, "stop", "#15161e", 12)
        self.btn_stop_cmd.setAutoDefault(False)
        self.btn_stop_cmd.setDefault(False)
        self.btn_stop_cmd.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop_cmd.setStyleSheet("background: #f7768e; color: #15161e; font-weight: bold; font-size: 11px; padding: 5px 10px; border-radius: 5px;")
        self.btn_stop_cmd.clicked.connect(self.stop_running_command)
        self.btn_stop_cmd.hide()
        h_btns.addWidget(self.btn_stop_cmd)

        self.btn_copy = QPushButton("Kopyala")
        set_btn_icon(self.btn_copy, "copy", "#c0caf5", 13)
        self.btn_copy.setAutoDefault(False)
        self.btn_copy.setDefault(False)
        self.btn_copy.setStyleSheet("background: #1f2335; border: 1px solid #3b4261; font-size: 11px; padding: 5px 10px; border-radius: 5px;")
        self.btn_copy.clicked.connect(lambda: (
            self.chat_dialog.copy_to_clip(self.command),
            self.btn_copy.setText("Kopyalandı"),
            set_btn_icon(self.btn_copy, "check", "#9ece6a", 13),
            QTimer.singleShot(1500, lambda: (self.btn_copy.setText("Kopyala"), set_btn_icon(self.btn_copy, "copy", "#c0caf5", 13)))
        ))
        h_btns.addWidget(self.btn_copy)

        self.btn_feed_model = QPushButton("Çıktıyı Modele Gönder")
        set_btn_icon(self.btn_feed_model, "upload", "#15161e", 13)
        self.btn_feed_model.setAutoDefault(False)
        self.btn_feed_model.setDefault(False)
        self.btn_feed_model.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_feed_model.setStyleSheet("""
            QPushButton {
                background: #bb9af7;
                color: #15161e;
                font-weight: bold;
                font-size: 11px;
                padding: 5px 12px;
                border-radius: 5px;
            }
            QPushButton:hover {
                background: #cbb0f9;
            }
        """)
        self.btn_feed_model.clicked.connect(self.feed_output_to_model)
        self.btn_feed_model.hide()
        h_btns.addWidget(self.btn_feed_model)

        h_btns.addStretch()
        v.addLayout(h_btns)

        if auto_exec and is_safe_readonly_command(self.command):
            QTimer.singleShot(120, self.auto_run_and_feed)

    def stop_running_command(self):
        if self.worker and self.worker.isRunning():
            self.worker.terminate_process()
            self.btn_stop_cmd.setEnabled(False)

    def _maybe_update_session_cwd(self):
        """Tracks simple 'cd <path>' commands across the chat session."""
        cmd = self.command.strip()
        if cmd.startswith("cd ") and not any(tok in cmd for tok in _SHELL_METACHARS):
            try:
                parts = shlex.split(cmd)
                if len(parts) == 2:
                    target = os.path.expanduser(parts[1])
                    if not os.path.isabs(target):
                        target = os.path.normpath(os.path.join(self.chat_dialog.session_cwd, target))
                    if os.path.isdir(target):
                        self.chat_dialog.session_cwd = target
                        self.chat_dialog.refresh_sysadmin_context()
            except Exception:
                pass

    def auto_run_and_feed(self):
        self.btn_run.setText("Otonom Çalıştırılıyor...")
        set_btn_icon(self.btn_run, "zap", "#15161e", 13)
        self.btn_run.setEnabled(False)
        self.btn_stop_cmd.show()
        self.txt_term_out.show()
        self.txt_term_out.setPlainText("Otonom ajan güvenli okuma komutunu yürütüyor...")

        def _on_done(out, ret):
            self.output_text = out
            self.txt_term_out.setPlainText(out)
            self.btn_stop_cmd.hide()
            self.btn_run.setText("Tamamlandı" if ret == 0 else f"Kod: {ret}")
            set_btn_icon(self.btn_run, "check" if ret == 0 else "alert", "#9ece6a" if ret == 0 else "#e0af68", 13)
            self.btn_run.setStyleSheet("background: #24283b; color: #9ece6a; font-size: 11px; font-weight: bold; padding: 5px 10px; border-radius: 5px;")
            self.btn_feed_model.setText("Otonom İletildi")
            set_btn_icon(self.btn_feed_model, "check", "#15161e", 13)
            self.btn_feed_model.setEnabled(False)
            self.btn_feed_model.show()
            QTimer.singleShot(350, self.feed_output_to_model)

        self.worker = CommandExecWorker(
            self.command,
            use_root=False,
            cwd=getattr(self.chat_dialog, "session_cwd", None),
            timeout=30,
        )
        self.worker.finished_output.connect(_on_done)
        self.worker.start()

    def run_command(self, force_root=False):
        use_root = bool(force_root or self.is_sudo)

        if self.is_dangerous:
            ans = QMessageBox.warning(
                self,
                "Kritik Komut Onayı",
                f"Bu komut sistem dosyalarını, diskleri veya güç durumunu etkileyebilir:\n\n{self.command}\n\n"
                f"Yine de çalıştırmak istediğinizden emin misiniz?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        sudo_pwd = None
        if use_root:
            has_pkexec = bool(shutil.which("pkexec") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")))
            if not has_pkexec:
                pwd, ok = QInputDialog.getText(
                    self,
                    "Yönetici (Sudo) Parolası Gerekli",
                    f"<b>'{self.command}'</b> komutunu root yetkisiyle çalıştırmak için parolanızı girin:",
                    QLineEdit.EchoMode.Password,
                )
                if not ok or not pwd:
                    return
                sudo_pwd = pwd

        self.btn_run.setEnabled(False)
        if self.btn_run_root:
            self.btn_run_root.setEnabled(False)
        self.btn_run.setText("Parola / Çalıştırılıyor..." if use_root else "Çalıştırılıyor...")
        set_btn_icon(self.btn_run, "clock", "#15161e", 13)
        self.btn_stop_cmd.setEnabled(True)
        self.btn_stop_cmd.show()
        self.txt_term_out.show()
        self.txt_term_out.setPlainText(
            "Sistem yönetici parolası bekleniyor ve komut yürütülüyor..."
            if use_root else "Komut yürütülüyor, lütfen bekleyin..."
        )

        self.worker = CommandExecWorker(
            self.command,
            use_root=use_root,
            sudo_pwd=sudo_pwd,
            cwd=getattr(self.chat_dialog, "session_cwd", None),
            timeout=120,
        )
        self.worker.finished_output.connect(self.on_command_finished)
        self.worker.start()

    def on_command_finished(self, out, ret_code):
        self.output_text = out
        self.txt_term_out.setPlainText(out)
        self.btn_stop_cmd.hide()
        if ret_code == 0:
            self._maybe_update_session_cwd()
            self.btn_run.setText("Tamamlandı")
            set_btn_icon(self.btn_run, "check", "#9ece6a", 13)
            self.btn_run.setStyleSheet("background: #24283b; color: #9ece6a; font-size: 11px; font-weight: bold; padding: 5px 10px; border-radius: 5px;")
        elif ret_code == 126:
            self.btn_run.setEnabled(True)
            if self.btn_run_root:
                self.btn_run_root.setEnabled(True)
            self.btn_run.setText("İptal Edildi — Tekrar Dene")
            set_btn_icon(self.btn_run, "shield", "#e0af68", 13)
            self.btn_run.setStyleSheet("background: #24283b; color: #e0af68; border: 1px solid #e0af68; font-size: 11px; font-weight: bold; padding: 5px 10px; border-radius: 5px;")
        else:
            self.btn_run.setEnabled(True)
            if self.btn_run_root:
                self.btn_run_root.setEnabled(True)
            self.btn_run.setText(f"Hata (Kod: {ret_code})")
            set_btn_icon(self.btn_run, "alert", "#f7768e", 13)
            self.btn_run.setStyleSheet("background: #24283b; color: #f7768e; border: 1px solid #f7768e; font-size: 11px; font-weight: bold; padding: 5px 10px; border-radius: 5px;")
        self.btn_feed_model.show()
        QTimer.singleShot(20, self.chat_dialog.scroll_to_bottom)

    def feed_output_to_model(self):
        if not self.output_text:
            return
        formatted = format_output_for_model(self.output_text, limit=4500)
        prompt_text = (
            f"Çalıştırılan Komut: `{self.command}`\n\n"
            f"Terminal Çıktısı:\n```text\n{formatted}\n```\n\n"
            f"Lütfen yukarıdaki terminal çıktısını analiz et ve kullanıcıya net, anlaşılır Türkçe bir özet sun. "
            f"Gereksiz ek komut çalıştırma; yalnızca sorun hâlâ çözülmediyse bir sonraki adımı öner."
        )
        self.btn_feed_model.setEnabled(False)
        self.btn_feed_model.setText("İletildi")
        set_btn_icon(self.btn_feed_model, "check", "#15161e", 13)
        self.chat_dialog.send_automated_prompt(
            prompt_text,
            visible_title=f"'{self.command}' çıktısı analiz ediliyor...",
            is_terminal_feed=True,
        )


class UserBubble(QFrame):
    def __init__(self, text, img_path=None, is_terminal_feed=False, doc_name=None, parent=None):
        super().__init__(parent)
        self.setStyleSheet("""
            QFrame#userBubble {
                background-color: #24283b;
                border: 1px solid #3b4261;
                border-radius: 14px;
                border-bottom-right-radius: 3px;
            }
        """)
        self.setObjectName("userBubble")
        self.setMaximumWidth(560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(5)

        h_sender = QHBoxLayout()
        h_sender.setSpacing(5)
        h_sender.addWidget(svg_label("terminal" if is_terminal_feed else "user", "#73daca" if is_terminal_feed else "#7dcfff", 13))
        lbl_sender = QLabel("Terminal Çıktısı" if is_terminal_feed else "Sen")
        lbl_sender.setStyleSheet(f"color: {'#73daca' if is_terminal_feed else '#7dcfff'}; font-weight: bold; font-size: 11px;")
        h_sender.addWidget(lbl_sender)
        h_sender.addStretch()
        layout.addLayout(h_sender)

        if doc_name:
            doc_chip = QFrame()
            doc_chip.setStyleSheet("background: #1a1e2e; border: 1px solid #3b4261; border-radius: 5px;")
            dh = QHBoxLayout(doc_chip)
            dh.setContentsMargins(6, 3, 8, 3)
            dh.setSpacing(5)
            dh.addWidget(svg_label("file-text", "#bb9af7", 12))
            lbl_d = QLabel(f"Ekli Dosya: <b>{doc_name}</b>")
            lbl_d.setStyleSheet("color: #bb9af7; font-size: 11px; border: none; background: transparent;")
            dh.addWidget(lbl_d)
            dh.addStretch()
            layout.addWidget(doc_chip)

        if img_path and os.path.exists(img_path):
            lbl_img = QLabel()
            pix = QPixmap(img_path)
            if not pix.isNull():
                scaled = pix.scaledToWidth(240, Qt.TransformationMode.SmoothTransformation)
                lbl_img.setPixmap(scaled)
                lbl_img.setStyleSheet("border-radius: 6px; margin: 4px 0;")
                layout.addWidget(lbl_img)

        self.lbl_text = QLabel(text)
        self.lbl_text.setWordWrap(True)
        self.lbl_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_text.setStyleSheet("color: #c0caf5; font-size: 13px; line-height: 1.4;")
        layout.addWidget(self.lbl_text)


class AssistantBubble(QFrame):
    def __init__(self, model_name, chat_dialog_ref, parent=None):
        super().__init__(parent)
        self.chat_dialog = chat_dialog_ref
        self.setStyleSheet("""
            QFrame#aiBubble {
                background-color: #1f2335;
                border: 1px solid #292e42;
                border-left: 3px solid #bb9af7;
                border-radius: 14px;
                border-bottom-left-radius: 3px;
            }
        """)
        self.setObjectName("aiBubble")
        self.setMaximumWidth(620)

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(14, 10, 14, 10)
        self.layout.setSpacing(6)

        h_head = QHBoxLayout()
        h_head.setSpacing(6)
        h_head.addWidget(svg_label("bot", "#bb9af7", 14))
        lbl_sender = QLabel(f"{model_name}")
        lbl_sender.setStyleSheet("color: #bb9af7; font-weight: bold; font-size: 12px;")
        h_head.addWidget(lbl_sender)
        h_head.addStretch()

        self.btn_copy_ans = QPushButton("Kopyala")
        set_btn_icon(self.btn_copy_ans, "copy", "#9aa5ce", 12)
        self.btn_copy_ans.setAutoDefault(False)
        self.btn_copy_ans.setDefault(False)
        self.btn_copy_ans.setFixedHeight(22)
        self.btn_copy_ans.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_ans.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: 1px solid #3b4261;
                color: #9aa5ce;
                font-size: 10px;
                padding: 1px 7px;
                border-radius: 4px;
            }
            QPushButton:hover {
                background: #292e42;
                color: #7dcfff;
                border-color: #7aa2f7;
            }
        """)
        self.btn_copy_ans.clicked.connect(self._copy_full_response)
        self.btn_copy_ans.hide()
        h_head.addWidget(self.btn_copy_ans)
        self.layout.addLayout(h_head)

        # Collapsible Reasoning Box
        self.thinking_frame = QFrame()
        self.thinking_frame.setStyleSheet("""
            QFrame {
                background-color: #161822;
                border: 1px dashed #414868;
                border-left: 2px solid #e0af68;
                border-radius: 8px;
                padding: 4px;
            }
        """)
        v_think = QVBoxLayout(self.thinking_frame)
        v_think.setContentsMargins(8, 6, 8, 6)
        v_think.setSpacing(4)

        self._thinking_collapsed = False
        self.btn_toggle_think = QPushButton("Düşünce Süreci (Reasoning)")
        set_btn_icon(self.btn_toggle_think, "chevron-down", "#e0af68", 13)
        self.btn_toggle_think.setAutoDefault(False)
        self.btn_toggle_think.setDefault(False)
        self.btn_toggle_think.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_think.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: none;
                color: #e0af68;
                font-weight: bold;
                font-size: 11px;
                text-align: left;
                padding: 0px;
            }
            QPushButton:hover {
                color: #f0c47e;
            }
        """)
        self.btn_toggle_think.clicked.connect(self.toggle_thinking_visibility)
        v_think.addWidget(self.btn_toggle_think)

        self.lbl_think_text = QLabel()
        self.lbl_think_text.setWordWrap(True)
        self.lbl_think_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_think_text.setStyleSheet("color: #7a829e; font-style: italic; font-size: 12px; line-height: 1.35; border: none;")
        v_think.addWidget(self.lbl_think_text)
        self.thinking_frame.hide()
        self.layout.addWidget(self.thinking_frame)

        self.lbl_response = QLabel("...")
        self.lbl_response.setWordWrap(True)
        self.lbl_response.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_response.setStyleSheet("color: #c0caf5; font-size: 13px; line-height: 1.45;")
        self.layout.addWidget(self.lbl_response)

        self.stats_row = QWidget()
        self.stats_row.setStyleSheet("background: transparent;")
        h_stats = QHBoxLayout(self.stats_row)
        h_stats.setContentsMargins(0, 4, 0, 0)
        h_stats.setSpacing(4)
        h_stats.addWidget(svg_label("zap", "#73daca", 12))
        self.lbl_stats = QLabel()
        self.lbl_stats.setStyleSheet("color: #73daca; font-weight: bold; font-size: 11px;")
        h_stats.addWidget(self.lbl_stats)
        h_stats.addStretch()
        self.stats_row.hide()
        self.layout.addWidget(self.stats_row)

        self.thinking_buffer = ""
        self.response_buffer = ""
        self.has_term_injected = False

    def toggle_thinking_visibility(self):
        self._thinking_collapsed = not self._thinking_collapsed
        if self._thinking_collapsed:
            self.lbl_think_text.hide()
            self.btn_toggle_think.setText(f"Düşünce Süreci ({len(self.thinking_buffer)} karakter — göstermek için tıklayın)")
            set_btn_icon(self.btn_toggle_think, "chevron-right", "#e0af68", 13)
        else:
            self.lbl_think_text.show()
            self.btn_toggle_think.setText("Düşünce Süreci (Reasoning)")
            set_btn_icon(self.btn_toggle_think, "chevron-down", "#e0af68", 13)

    def _copy_full_response(self):
        if self.response_buffer:
            self.chat_dialog.copy_to_clip(self.response_buffer)
            self.btn_copy_ans.setText("Kopyalandı")
            set_btn_icon(self.btn_copy_ans, "check", "#9ece6a", 12)
            QTimer.singleShot(1500, lambda: (self.btn_copy_ans.setText("Kopyala"), set_btn_icon(self.btn_copy_ans, "copy", "#9aa5ce", 12)))

    def append_thinking(self, chunk):
        if not self.thinking_frame.isVisible():
            self.thinking_frame.show()
        self.thinking_buffer += chunk
        self.lbl_think_text.setText(self.thinking_buffer)

    def append_response(self, chunk):
        if self.lbl_response.text() == "...":
            self.response_buffer = ""
        self.response_buffer += chunk
        self.lbl_response.setText(self.response_buffer)

    def finalize_markdown(self, suppress_auto_run=False):
        if self.response_buffer:
            self.lbl_response.setTextFormat(Qt.TextFormat.MarkdownText)
            self.lbl_response.setText(self.response_buffer)
            self.btn_copy_ans.show()

        if not self.has_term_injected:
            self.has_term_injected = True
            code_blocks = re.findall(r"```([a-zA-Z0-9_+-]*)\s*\n(.*?)```", self.response_buffer, re.DOTALL)
            non_bash_blocks = []

            can_auto_run = (
                not suppress_auto_run
                and not getattr(self.chat_dialog, "_last_user_was_greeting", False)
                and getattr(self.chat_dialog, "_auto_step_count", 0) < MAX_AUTO_STEPS
                and bool(getattr(self.chat_dialog, "chk_autopilot", None) and self.chat_dialog.chk_autopilot.isChecked())
            )
            auto_triggered_in_msg = False

            for lang, raw_code in code_blocks:
                clean_c = raw_code.strip()
                if not clean_c:
                    continue
                lang_low = (lang or "").strip().lower()
                if lang_low in ("bash", "sh"):
                    if not clean_c.startswith("#"):
                        run_auto = can_auto_run and not auto_triggered_in_msg and is_safe_readonly_command(clean_c)
                        if run_auto:
                            auto_triggered_in_msg = True
                            self.chat_dialog._auto_step_count += 1
                        term_widget = TerminalActionWidget(clean_c, self.chat_dialog, auto_exec=run_auto)
                        self.layout.addWidget(term_widget)
                else:
                    non_bash_blocks.append((lang_low or "kod", clean_c))

            if non_bash_blocks:
                code_btn_row = QHBoxLayout()
                code_btn_row.setSpacing(6)
                for idx, (lang_tag, snippet) in enumerate(non_bash_blocks, 1):
                    label = f"Kodu Kopyala ({lang_tag})" if len(non_bash_blocks) == 1 else f"Kod #{idx} ({lang_tag})"
                    btn_code = QPushButton(label)
                    set_btn_icon(btn_code, "copy", "#7dcfff", 12)
                    btn_code.setAutoDefault(False)
                    btn_code.setDefault(False)
                    btn_code.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_code.setStyleSheet("""
                        QPushButton {
                            background: #16161e;
                            border: 1px solid #3b4261;
                            color: #7dcfff;
                            font-size: 11px;
                            padding: 4px 9px;
                            border-radius: 5px;
                        }
                        QPushButton:hover {
                            background: #292e42;
                            border-color: #7aa2f7;
                        }
                    """)
                    btn_code.clicked.connect(lambda _, s=snippet, b=btn_code, orig=label: (
                        self.chat_dialog.copy_to_clip(s),
                        b.setText("Kopyalandı"),
                        set_btn_icon(b, "check", "#9ece6a", 12),
                        QTimer.singleShot(1400, lambda: (b.setText(orig), set_btn_icon(b, "copy", "#7dcfff", 12)))
                    ))
                    code_btn_row.addWidget(btn_code)
                code_btn_row.addStretch()
                self.layout.addLayout(code_btn_row)

    def set_stats(self, ttft, speed, tokens):
        self.lbl_stats.setText(f"TTFT: {ttft*1000:.0f} ms  •  Hız: {speed:.1f} t/s  •  Toplam: {tokens} token")
        self.stats_row.show()

    def set_error(self, err_msg):
        self.lbl_response.setText(f"Hata: {err_msg}")
        self.lbl_response.setStyleSheet("color: #f7768e; font-size: 12px;")


class ChatStreamWorker(QThread):
    chunk_received = pyqtSignal(str, bool)
    stats_ready = pyqtSignal(float, float, int)
    finished_ok = pyqtSignal()
    error_occurred = pyqtSignal(str)

    def __init__(self, port, model_id, messages, sampler_params=None):
        super().__init__()
        self.port = port
        self.model_id = model_id
        self.messages = list(messages)
        self.sampler_params = dict(sampler_params or {})
        self._is_aborted = False
        self._resp = None

    def abort(self):
        self._is_aborted = True
        try:
            if self._resp:
                self._resp.close()
        except Exception:
            pass

    def run(self):
        url = f"http://127.0.0.1:{self.port}/v1/chat/completions"
        payload = {
            "model": self.model_id,
            "messages": self.messages,
            "stream": True,
            "temperature": self.sampler_params.get("temperature", 0.7),
            "top_p": self.sampler_params.get("top_p", 0.9),
            "stop": ["<|im_end|>", "<end_of_turn>", "<|eot_id|>", "<|endoftext|>", "</s>", "<|turn_end|>", "<turn>"]
        }
        for key in ("top_k", "min_p", "repeat_penalty", "presence_penalty", "frequency_penalty"):
            if key in self.sampler_params:
                payload[key] = self.sampler_params[key]

        start_time = time.time()
        first_token_time = None
        token_count = 0
        in_thinking_tag = False

        try:
            self._resp = requests.post(url, json=payload, stream=True, timeout=180)
            if self._resp.status_code != 200:
                if not self._is_aborted:
                    self.error_occurred.emit(f"HTTP {self._resp.status_code}: {self._resp.text[:250]}")
                return

            for line in self._resp.iter_lines():
                if self._is_aborted:
                    break
                if not line:
                    continue

                line_str = line.decode("utf-8", errors="replace").strip()
                if line_str.startswith("data: "):
                    data_str = line_str[6:]
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk_obj = json.loads(data_str)
                        delta = chunk_obj.get("choices", [{}])[0].get("delta", {})

                        reasoning_part = delta.get("reasoning_content", "") or delta.get("reasoning", "")
                        content_part = delta.get("content", "")
                        now = time.time()

                        if reasoning_part:
                            if first_token_time is None:
                                first_token_time = now
                            token_count += 1
                            if not self._is_aborted:
                                self.chunk_received.emit(reasoning_part, True)

                        if content_part:
                            if first_token_time is None:
                                first_token_time = now
                            token_count += 1

                            if "<think>" in content_part:
                                in_thinking_tag = True
                                content_part = content_part.replace("<think>", "")
                            if "</think>" in content_part:
                                in_thinking_tag = False
                                parts = content_part.split("</think>")
                                if parts[0] and not self._is_aborted:
                                    self.chunk_received.emit(parts[0], True)
                                if len(parts) > 1 and parts[1] and not self._is_aborted:
                                    self.chunk_received.emit(parts[1], False)
                                continue

                            for st in ["<|im_end|>", "<end_of_turn>", "<|eot_id|>", "<|endoftext|>", "</s>", "<|turn_end|>", "<turn>"]:
                                content_part = content_part.replace(st, "")

                            if content_part and not self._is_aborted:
                                self.chunk_received.emit(content_part, in_thinking_tag)

                    except Exception:
                        pass

            end_time = time.time()
            ttft = (first_token_time - start_time) if first_token_time else 0.0
            gen_duration = max(0.01, end_time - (first_token_time or start_time))
            speed = (token_count / gen_duration) if token_count > 0 else 0.0

            if not self._is_aborted:
                self.stats_ready.emit(ttft, speed, token_count)
                self.finished_ok.emit()

        except Exception as e:
            if not self._is_aborted:
                self.error_occurred.emit(str(e))
        finally:
            try:
                if self._resp:
                    self._resp.close()
            except Exception:
                pass


class ChatTesterDialog(QDialog):
    def __init__(self, parent, engine_port, active_model_func, sampler_func=None):
        super().__init__(parent)
        self.engine_port = engine_port
        self.active_model_func = active_model_func
        self.sampler_func = sampler_func
        self.setWindowTitle("Linux Tray AI — Model Test Sohbeti & Terminal Copilot")
        self.resize(760, 840)
        self.setStyleSheet(DARK_STYLE)
        self.setAcceptDrops(True)

        self.messages = []
        self.worker = None
        self.current_active_bubble = None
        self.current_attached_image = None
        self.current_attached_doc = None
        self.is_generating = False
        self._last_start_time = 0.0
        self.session_cwd = os.path.expanduser("~")
        self._last_user_was_greeting = False
        self._auto_step_count = 0

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(12, 12, 12, 12)

        top_box = QHBoxLayout()
        self.model_badge_frame = QFrame()
        self.model_badge_frame.setStyleSheet(
            "QFrame#modelBadge { background: #1f2335; border: 1px solid #3b4261; border-left: 3px solid #7aa2f7; border-radius: 6px; }"
        )
        self.model_badge_frame.setObjectName("modelBadge")
        h_badge = QHBoxLayout(self.model_badge_frame)
        h_badge.setContentsMargins(9, 5, 10, 5)
        h_badge.setSpacing(6)
        self.lbl_model_icon = svg_label("bot", "#7dcfff", 15)
        self.lbl_model_badge = QLabel()
        self.lbl_model_badge.setStyleSheet("font-size: 12px; color: #7dcfff; background: transparent; border: none;")
        h_badge.addWidget(self.lbl_model_icon)
        h_badge.addWidget(self.lbl_model_badge, 1)
        top_box.addWidget(self.model_badge_frame, 1)

        btn_load_hist = QPushButton("Yükle")
        set_btn_icon(btn_load_hist, "folder-open", "#7aa2f7", 13)
        btn_load_hist.setAutoDefault(False)
        btn_load_hist.setDefault(False)
        btn_load_hist.setFixedHeight(28)
        btn_load_hist.setToolTip("Kaydedilmiş sohbet geçmişini (.json) yükle")
        btn_load_hist.setStyleSheet("background: #24283b; border: 1px solid #414868; font-size: 11px;")
        btn_load_hist.clicked.connect(self.load_chat_history)
        top_box.addWidget(btn_load_hist)

        btn_save_hist = QPushButton("Kaydet")
        set_btn_icon(btn_save_hist, "save", "#9ece6a", 13)
        btn_save_hist.setAutoDefault(False)
        btn_save_hist.setDefault(False)
        btn_save_hist.setFixedHeight(28)
        btn_save_hist.setToolTip("Sohbet oturumunu (.json) olarak kaydet")
        btn_save_hist.setStyleSheet("background: #24283b; border: 1px solid #414868; font-size: 11px;")
        btn_save_hist.clicked.connect(self.save_chat_history)
        top_box.addWidget(btn_save_hist)

        self.btn_export = QPushButton(".md")
        set_btn_icon(self.btn_export, "file-text", "#bb9af7", 13)
        self.btn_export.setAutoDefault(False)
        self.btn_export.setDefault(False)
        self.btn_export.setFixedHeight(28)
        self.btn_export.setToolTip("Sohbeti Markdown (.md) olarak dışa aktar")
        self.btn_export.setStyleSheet("background: #24283b; border: 1px solid #414868; font-size: 11px;")
        self.btn_export.clicked.connect(self.export_chat_markdown)
        top_box.addWidget(self.btn_export)

        btn_clear = QPushButton("Temizle")
        set_btn_icon(btn_clear, "eraser", "#f7768e", 13)
        btn_clear.setAutoDefault(False)
        btn_clear.setDefault(False)
        btn_clear.setFixedHeight(28)
        btn_clear.setStyleSheet("background: #24283b; border: 1px solid #414868; font-size: 11px;")
        btn_clear.clicked.connect(self.clear_chat)
        top_box.addWidget(btn_clear)
        layout.addLayout(top_box)

        persona_row = QHBoxLayout()
        persona_row.setSpacing(6)
        persona_row.addWidget(svg_label("sparkles", "#bb9af7", 14))
        lbl_p = QLabel("<b>Sistem Rolü:</b>")
        lbl_p.setStyleSheet("color: #bb9af7; font-size: 11px;")
        self.cb_persona = QComboBox()
        self.cb_persona.setIconSize(QSize(14, 14))
        self.cb_persona.addItem(svg_icon("terminal", "#7dcfff", 14), "Linux Sistem Yöneticisi (SysAdmin Copilot)", "sysadmin")
        self.cb_persona.addItem(svg_icon("bot", "#bb9af7", 14), "Genel Asistan", "general")
        self.cb_persona.addItem(svg_icon("code", "#9ece6a", 14), "Kıdemli Yazılım Uzmanı", "coder")
        self.cb_persona.addItem(svg_icon("brain", "#e0af68", 14), "Derin Akıl Yürütme (Step-by-Step)", "reasoning")
        self.cb_persona.addItem(svg_icon("zap", "#73daca", 14), "Kısa & Net (Özet)", "concise")
        self.cb_persona.currentIndexChanged.connect(self.on_persona_changed)
        persona_row.addWidget(lbl_p)
        persona_row.addWidget(self.cb_persona, 1)

        self.chk_autopilot = QCheckBox("Otonom Ajan (Sadece güvenli okuma)")
        self.chk_autopilot.setIcon(svg_icon("zap", "#9ece6a", 14))
        self.chk_autopilot.setIconSize(QSize(14, 14))
        self.chk_autopilot.setChecked(True)
        self.chk_autopilot.setStyleSheet("color: #9ece6a; font-weight: bold; font-size: 11px; margin-left: 8px;")
        self.chk_autopilot.setToolTip(
            "Yalnızca kullanıcı sistem incelemesi istediğinde güvenli salt-okunur komutları (uname, free, lspci, df vb.) otomatik çalıştırır.\n"
            "Selamlamalarda çalışmaz; sistem değişikliği veya root (sudo) komutları her zaman açık onay ve parola ister."
        )
        persona_row.addWidget(self.chk_autopilot)
        layout.addLayout(persona_row)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setStyleSheet("QScrollArea { background: #16161e; border: 1px solid #292e42; border-radius: 8px; }")

        self.chat_container = QWidget()
        self.chat_container.setStyleSheet("background: transparent;")
        self.chat_layout = QVBoxLayout(self.chat_container)
        self.chat_layout.setContentsMargins(12, 12, 12, 12)
        self.chat_layout.setSpacing(12)
        self.chat_layout.addStretch()

        self.scroll_area.setWidget(self.chat_container)
        layout.addWidget(self.scroll_area, 1)

        self.frame_img_preview = QFrame()
        self.frame_img_preview.setStyleSheet("background: #1f2335; border: 1px dashed #7aa2f7; border-radius: 6px; padding: 4px;")
        h_prev = QHBoxLayout(self.frame_img_preview)
        h_prev.setContentsMargins(6, 4, 6, 4)
        h_prev.setSpacing(8)

        self.lbl_img_thumb = QLabel()
        self.lbl_img_thumb.setFixedSize(40, 40)
        self.lbl_img_thumb.setStyleSheet("border-radius: 4px; background: #16161e;")
        h_prev.addWidget(self.lbl_img_thumb)

        self.lbl_img_info = QLabel()
        self.lbl_img_info.setStyleSheet("color: #7dcfff; font-size: 11px;")
        h_prev.addWidget(self.lbl_img_info, 1)

        self.btn_remove_img = QPushButton()
        set_btn_icon(self.btn_remove_img, "close", "#f7768e", 13)
        self.btn_remove_img.setAutoDefault(False)
        self.btn_remove_img.setDefault(False)
        self.btn_remove_img.setFixedSize(24, 24)
        self.btn_remove_img.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_remove_img.setStyleSheet("background: transparent; border: none;")
        self.btn_remove_img.clicked.connect(self.remove_attached_image)
        h_prev.addWidget(self.btn_remove_img)

        self.frame_img_preview.hide()
        layout.addWidget(self.frame_img_preview)

        self.frame_doc_preview = QFrame()
        self.frame_doc_preview.setStyleSheet("background: #1f2335; border: 1px dashed #bb9af7; border-radius: 6px; padding: 4px;")
        h_doc = QHBoxLayout(self.frame_doc_preview)
        h_doc.setContentsMargins(8, 4, 6, 4)
        h_doc.setSpacing(8)
        h_doc.addWidget(svg_label("file-text", "#bb9af7", 16))
        self.lbl_doc_info = QLabel()
        self.lbl_doc_info.setStyleSheet("color: #c0caf5; font-size: 11px;")
        h_doc.addWidget(self.lbl_doc_info, 1)
        self.btn_remove_doc = QPushButton()
        set_btn_icon(self.btn_remove_doc, "close", "#f7768e", 13)
        self.btn_remove_doc.setAutoDefault(False)
        self.btn_remove_doc.setDefault(False)
        self.btn_remove_doc.setFixedSize(24, 24)
        self.btn_remove_doc.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_remove_doc.setStyleSheet("background: transparent; border: none;")
        self.btn_remove_doc.clicked.connect(self.remove_attached_doc)
        h_doc.addWidget(self.btn_remove_doc)
        self.frame_doc_preview.hide()
        layout.addWidget(self.frame_doc_preview)

        # Alt Kontrol Çubuğu (Çok Satırlı Giriş + Birleşik Gönder/Durdur)
        bot_box = QHBoxLayout()
        bot_box.setSpacing(6)
        bot_box.setAlignment(Qt.AlignmentFlag.AlignBottom)

        self.btn_attach = QPushButton()
        set_btn_icon(self.btn_attach, "image", "#7dcfff", 18)
        self.btn_attach.setAutoDefault(False)
        self.btn_attach.setDefault(False)
        self.btn_attach.setFixedSize(38, 38)
        self.btn_attach.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_attach.setToolTip("Görsel Ekle (PNG, JPG, WEBP) veya pencereye sürükleyin")
        self.btn_attach.setStyleSheet("background: #1f2335; border: 1px solid #3b4261; border-radius: 6px;")
        self.btn_attach.clicked.connect(self.pick_image_file)
        bot_box.addWidget(self.btn_attach)

        self.btn_attach_doc = QPushButton()
        set_btn_icon(self.btn_attach_doc, "paperclip", "#bb9af7", 17)
        self.btn_attach_doc.setAutoDefault(False)
        self.btn_attach_doc.setDefault(False)
        self.btn_attach_doc.setFixedSize(38, 38)
        self.btn_attach_doc.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_attach_doc.setToolTip("Kod, Log, Metin veya PDF Dosyası Ekle / Sürükle-Bırak")
        self.btn_attach_doc.setStyleSheet("background: #1f2335; border: 1px solid #3b4261; border-radius: 6px;")
        self.btn_attach_doc.clicked.connect(self.pick_doc_file)
        bot_box.addWidget(self.btn_attach_doc)

        self.input_prompt = ChatInputEdit()
        self.input_prompt.submit_requested.connect(self.on_action_triggered)
        bot_box.addWidget(self.input_prompt, 1)

        self.btn_action = QPushButton("Gönder")
        set_btn_icon(self.btn_action, "send", "#15161e", 14)
        self.btn_action.setAutoDefault(False)
        self.btn_action.setDefault(False)
        self.btn_action.setFixedHeight(38)
        self.btn_action.setFixedWidth(100)
        self.btn_action.setStyleSheet("background: #7aa2f7; color: #15161e; font-weight: bold; font-size: 12px; border-radius: 6px;")
        self.btn_action.clicked.connect(self.on_action_triggered)
        bot_box.addWidget(self.btn_action)

        layout.addLayout(bot_box)
        self.init_system_persona()
        self.update_model_header()

    def refresh_port(self, port):
        self.engine_port = port

    def _get_sampler_params(self):
        if callable(self.sampler_func):
            try:
                return self.sampler_func() or {}
            except Exception:
                pass
        return {}

    def set_generating_state(self, generating):
        self.is_generating = generating
        if generating:
            self.btn_action.setText("Durdur")
            set_btn_icon(self.btn_action, "stop", "#15161e", 13)
            self.btn_action.setStyleSheet("background: #f7768e; color: #15161e; font-weight: bold; font-size: 12px; border-radius: 6px;")
            self.btn_action.setToolTip("Yanıt üretimini durdur (Esc)")
            self.input_prompt.setEnabled(False)
            self.btn_attach.setEnabled(False)
            self.btn_attach_doc.setEnabled(False)
        else:
            self.btn_action.setText("Gönder")
            set_btn_icon(self.btn_action, "send", "#15161e", 14)
            self.btn_action.setStyleSheet("background: #7aa2f7; color: #15161e; font-weight: bold; font-size: 12px; border-radius: 6px;")
            self.btn_action.setToolTip("Mesajı Gönder (Enter)")
            self.input_prompt.setEnabled(True)
            self.btn_attach.setEnabled(True)
            self.btn_attach_doc.setEnabled(True)
            self.input_prompt.setFocus()

    def on_action_triggered(self):
        if self.is_generating:
            if (time.time() - self._last_start_time) > 0.35:
                self.abort_generation()
        else:
            self.send_message()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.is_generating:
            self.abort_generation()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        if self.is_generating:
            self.abort_generation()
        super().closeEvent(event)

    def copy_to_clip(self, text):
        QApplication.clipboard().setText(text)

    def _resolve_persona_prompt(self, role_key):
        if role_key == "sysadmin":
            return build_sysadmin_prompt(self.session_cwd)
        return PERSONAS.get(role_key, PERSONAS["general"])

    def refresh_sysadmin_context(self):
        if self.cb_persona.currentData() == "sysadmin":
            sys_prompt = build_sysadmin_prompt(self.session_cwd)
            if self.messages and self.messages[0]["role"] == "system":
                self.messages[0]["content"] = sys_prompt

    def init_system_persona(self):
        role_key = self.cb_persona.currentData()
        sys_prompt = self._resolve_persona_prompt(role_key)
        self.messages = [{"role": "system", "content": sys_prompt}]

    def on_persona_changed(self):
        role_key = self.cb_persona.currentData()
        sys_prompt = self._resolve_persona_prompt(role_key)
        if self.messages and self.messages[0]["role"] == "system":
            self.messages[0]["content"] = sys_prompt
        else:
            self.messages.insert(0, {"role": "system", "content": sys_prompt})

    def scroll_to_bottom(self):
        vs = self.scroll_area.verticalScrollBar()
        vs.setValue(vs.maximum())

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                fpath = url.toLocalFile()
                if fpath.lower().endswith(_IMAGE_EXTS) or is_supported_doc_file(fpath):
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                fpath = url.toLocalFile()
                if fpath.lower().endswith(_IMAGE_EXTS):
                    self.attach_image(fpath)
                    event.acceptProposedAction()
                    return
                elif is_supported_doc_file(fpath):
                    self.attach_document(fpath)
                    event.acceptProposedAction()
                    return
        super().dropEvent(event)

    def pick_image_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Görsel Seç", os.path.expanduser("~"), "Görsel Dosyaları (*.png *.jpg *.jpeg *.webp *.bmp)")
        if f:
            self.attach_image(f)

    def pick_doc_file(self):
        f, _ = QFileDialog.getOpenFileName(
            self,
            "Belge, Kod veya Log Seç",
            os.path.expanduser("~"),
            "Desteklenen Dosyalar (*.pdf *.txt *.log *.md *.py *.json *.yaml *.yml *.sh *.conf *.cfg *.ini *.c *.cpp *.rs *.go *.js *.ts *.html *.css *.csv);;Tüm Dosyalar (*)"
        )
        if f:
            self.attach_document(f)

    def attach_document(self, file_path):
        if not os.path.exists(file_path):
            return
        try:
            content, lines, lang_tag = extract_document_text(file_path)
            size_kb = round(os.path.getsize(file_path) / 1024, 1)
            self.current_attached_doc = {
                "path": file_path,
                "filename": os.path.basename(file_path),
                "content": content,
                "lang_tag": lang_tag,
                "lines": lines,
                "size_kb": size_kb,
            }
            self.lbl_doc_info.setText(
                f"<b>{os.path.basename(file_path)}</b>  •  {lines} satır  •  {size_kb} KB  ({len(content)} karakter bağlama eklenecek)"
            )
            self.frame_doc_preview.show()
            self.input_prompt.setFocus()
        except Exception as e:
            QMessageBox.warning(self, "Dosya Okuma Hatası", f"Dosya okunamadı:\n{e}")

    def remove_attached_doc(self):
        self.current_attached_doc = None
        self.frame_doc_preview.hide()

    def attach_image(self, file_path):
        if not os.path.exists(file_path):
            return
        ext = os.path.splitext(file_path)[1].lower().replace(".", "")
        if ext == "jpg":
            ext = "jpeg"
        mime = f"image/{ext}" if ext in ["jpeg", "png", "webp", "bmp"] else "image/jpeg"

        try:
            with open(file_path, "rb") as img_f:
                b64_data = base64.b64encode(img_f.read()).decode("utf-8")

            self.current_attached_image = {
                "path": file_path,
                "mime": mime,
                "b64": b64_data,
                "filename": os.path.basename(file_path)
            }
            pix = QPixmap(file_path)
            self.lbl_img_thumb.setPixmap(pix.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            size_kb = round(os.path.getsize(file_path) / 1024, 1)
            self.lbl_img_info.setText(f"<b>{os.path.basename(file_path)}</b> ({size_kb} KB)")
            self.frame_img_preview.show()
            self.input_prompt.setFocus()
        except Exception as e:
            QMessageBox.warning(self, "Görsel Hatası", f"Görsel okunamadı: {e}")

    def remove_attached_image(self):
        self.current_attached_image = None
        self.frame_img_preview.hide()

    def update_model_header(self):
        m_id = self.active_model_func()
        if m_id:
            self.lbl_model_icon.setPixmap(svg_pixmap("bot", "#7dcfff", 15))
            self.lbl_model_badge.setText(f"<b>Aktif Model:</b> {m_id}")
            self.lbl_model_badge.setStyleSheet("font-size: 12px; color: #7dcfff; background: transparent; border: none;")
            if not self.is_generating:
                self.input_prompt.setEnabled(True)
                self.btn_action.setEnabled(True)
                self.btn_attach.setEnabled(True)
                self.btn_attach_doc.setEnabled(True)
        else:
            self.lbl_model_icon.setPixmap(svg_pixmap("alert", "#e0af68", 15))
            self.lbl_model_badge.setText("<b>Bellekte Model Yok</b> — Lütfen önce Modeller sekmesinden bir model yükleyin.")
            self.lbl_model_badge.setStyleSheet("font-size: 12px; color: #e0af68; background: transparent; border: none;")
            self.input_prompt.setEnabled(False)
            self.btn_action.setEnabled(False)
            self.btn_attach.setEnabled(False)
            self.btn_attach_doc.setEnabled(False)

    def _clear_chat_bubbles(self):
        while self.chat_layout.count() > 1:
            item = self.chat_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    sub = item.layout().takeAt(0)
                    if sub.widget():
                        sub.widget().deleteLater()

    def clear_chat(self):
        if self.is_generating:
            self.abort_generation()
        self._clear_chat_bubbles()
        self.remove_attached_image()
        self.remove_attached_doc()
        self.init_system_persona()
        self.update_model_header()

    def save_chat_history(self):
        if len(self.messages) <= 1:
            QMessageBox.information(self, "Bilgi", "Kaydedilecek sohbet geçmişi bulunmuyor.")
            return

        default_dir = os.path.expanduser("~/.config/tray-ai/chats")
        os.makedirs(default_dir, exist_ok=True)
        default_name = os.path.join(default_dir, f"sohbet_{time.strftime('%Y%m%d_%H%M%S')}.json")
        fpath, _ = QFileDialog.getSaveFileName(self, "Sohbet Oturumunu Kaydet", default_name, "Sohbet Geçmişi (*.json)")
        if not fpath:
            return
        try:
            payload = {
                "app": "Linux Tray AI",
                "model": self.active_model_func() or "Model",
                "persona": self.cb_persona.currentData(),
                "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "messages": self.messages
            }
            with open(fpath, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
            QMessageBox.information(self, "Linux Tray AI", f"Sohbet kaydedildi:\n{fpath}")
        except Exception as e:
            QMessageBox.critical(self, "Hata", f"Sohbet kaydedilemedi:\n{e}")

    def load_chat_history(self):
        if self.is_generating:
            self.abort_generation()

        default_dir = os.path.expanduser("~/.config/tray-ai/chats")
        if not os.path.isdir(default_dir):
            default_dir = os.path.expanduser("~")
        fpath, _ = QFileDialog.getOpenFileName(self, "Sohbet Geçmişi Yükle", default_dir, "Sohbet Geçmişi (*.json)")
        if not fpath:
            return
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            msgs = data.get("messages", [])
            if not isinstance(msgs, list) or not msgs:
                raise ValueError("Geçerli sohbet mesajı bulunamadı.")

            self._clear_chat_bubbles()
            self.remove_attached_image()
            self.messages = msgs

            persona_key = data.get("persona")
            if persona_key:
                idx = self.cb_persona.findData(persona_key)
                if idx >= 0:
                    self.cb_persona.blockSignals(True)
                    self.cb_persona.setCurrentIndex(idx)
                    self.cb_persona.blockSignals(False)

            m_id = data.get("model") or self.active_model_func() or "Model"
            for m in self.messages:
                role = m.get("role", "")
                content = m.get("content", "")
                if role == "user":
                    text = content
                    if isinstance(content, list):
                        text = " ".join(sub.get("text", "") for sub in content if sub.get("type") == "text")
                    user_row = QHBoxLayout()
                    user_row.addStretch(1)
                    user_row.addWidget(UserBubble(text, None))
                    self.chat_layout.insertLayout(self.chat_layout.count() - 1, user_row)
                elif role == "assistant":
                    ai_row = QHBoxLayout()
                    ai_b = AssistantBubble(m_id, self)
                    ai_b.append_response(str(content))
                    ai_b.finalize_markdown(suppress_auto_run=True)
                    ai_row.addWidget(ai_b)
                    ai_row.addStretch(1)
                    self.chat_layout.insertLayout(self.chat_layout.count() - 1, ai_row)

            QTimer.singleShot(30, self.scroll_to_bottom)
            self.update_model_header()
        except Exception as e:
            QMessageBox.critical(self, "Hata", f"Sohbet yüklenemedi:\n{e}")

    def export_chat_markdown(self):
        if len(self.messages) <= 1:
            QMessageBox.information(self, "Bilgi", "Kaydedilecek sohbet geçmişi bulunmuyor.")
            return

        fpath, _ = QFileDialog.getSaveFileName(self, "Sohbeti Kaydet", os.path.expanduser("~/sohbet.md"), "Markdown (*.md)")
        if not fpath:
            return

        try:
            m_id = self.active_model_func() or "Model"
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(f"# Linux Tray AI Sohbet Günlüğü\n- **Model:** {m_id}\n- **Tarih:** {time.strftime('%Y-%m-%d %H:%M:%S')}\n\n---\n\n")
                for m in self.messages:
                    role = m.get("role", "")
                    content = m.get("content", "")
                    if role == "system":
                        f.write(f"> **Sistem Rolü:** {content}\n\n")
                    elif role == "user":
                        c_text = content
                        if isinstance(content, list):
                            for sub in content:
                                if sub.get("type") == "text":
                                    c_text = sub.get("text", "")
                        f.write(f"### Kullanıcı\n{c_text}\n\n")
                    elif role == "assistant":
                        f.write(f"### Asistan ({m_id})\n{content}\n\n")
            QMessageBox.information(self, "Başarılı", f"Sohbet başarıyla kaydedildi:\n{fpath}")
        except Exception as e:
            QMessageBox.critical(self, "Hata", f"Dosya kaydedilemedi:\n{e}")

    def send_automated_prompt(self, prompt_text, visible_title=None, is_terminal_feed=False):
        if self.is_generating:
            return
        display_text = visible_title or prompt_text
        self.messages.append({"role": "user", "content": prompt_text})

        user_row = QHBoxLayout()
        user_row.addStretch(1)
        user_b = UserBubble(display_text, None, is_terminal_feed=is_terminal_feed)
        user_row.addWidget(user_b)
        self.chat_layout.insertLayout(self.chat_layout.count() - 1, user_row)

        m_id = self.active_model_func() or "Model"
        ai_row = QHBoxLayout()
        ai_b = AssistantBubble(m_id, self)
        ai_row.addWidget(ai_b)
        ai_row.addStretch(1)
        self.chat_layout.insertLayout(self.chat_layout.count() - 1, ai_row)
        self.current_active_bubble = ai_b

        QTimer.singleShot(15, self.scroll_to_bottom)
        self._last_start_time = time.time()
        self.set_generating_state(True)

        self.worker = ChatStreamWorker(self.engine_port, m_id, self.messages, sampler_params=self._get_sampler_params())
        self.worker.chunk_received.connect(self.on_chunk)
        self.worker.stats_ready.connect(self.on_stats)
        self.worker.finished_ok.connect(self.on_finish)
        self.worker.error_occurred.connect(self.on_error)
        self.worker.start()

    def send_message(self):
        if self.is_generating:
            return

        raw_text = self.input_prompt.toPlainText().strip()
        has_img = self.current_attached_image is not None
        has_doc = self.current_attached_doc is not None

        if not raw_text and not has_img and not has_doc:
            return

        m_id = self.active_model_func()
        if not m_id:
            QMessageBox.warning(self, "Model Yok", "Lütfen önce bir model yükleyin.")
            return

        if raw_text:
            text = raw_text
        elif has_doc:
            text = f"Eklediğim '{self.current_attached_doc['filename']}' dosyasını incele, özetle ve önemli noktaları / hataları belirt."
        else:
            text = "Bu görseli detaylı açıkla ve analiz et."

        self.input_prompt.clear()
        self._last_user_was_greeting = (not has_img) and (not has_doc) and is_casual_greeting(text)
        self._auto_step_count = 0

        doc_name = None
        llm_text = text
        if has_doc:
            d = self.current_attached_doc
            doc_name = d["filename"]
            llm_text = (
                f"Ekli Dosya: `{d['filename']}` ({d['lines']} satır)\n"
                f"```{d['lang_tag']}\n{d['content']}\n```\n\n"
                f"Kullanıcı İsteği: {text}"
            )
            self.remove_attached_doc()

        img_p = None
        if has_img:
            img_p = self.current_attached_image["path"]
            img_b64 = self.current_attached_image["b64"]
            img_mime = self.current_attached_image["mime"]
            content_payload = [
                {"type": "text", "text": llm_text},
                {"type": "image_url", "image_url": {"url": f"data:{img_mime};base64,{img_b64}"}}
            ]
            self.messages.append({"role": "user", "content": content_payload})
            self.remove_attached_image()
        else:
            self.messages.append({"role": "user", "content": llm_text})

        user_row = QHBoxLayout()
        user_row.addStretch(1)
        user_b = UserBubble(text, img_p, doc_name=doc_name)
        user_row.addWidget(user_b)
        self.chat_layout.insertLayout(self.chat_layout.count() - 1, user_row)

        ai_row = QHBoxLayout()
        ai_b = AssistantBubble(m_id, self)
        ai_row.addWidget(ai_b)
        ai_row.addStretch(1)
        self.chat_layout.insertLayout(self.chat_layout.count() - 1, ai_row)
        self.current_active_bubble = ai_b

        QTimer.singleShot(15, self.scroll_to_bottom)
        self._last_start_time = time.time()
        self.set_generating_state(True)

        self.worker = ChatStreamWorker(self.engine_port, m_id, self.messages, sampler_params=self._get_sampler_params())
        self.worker.chunk_received.connect(self.on_chunk)
        self.worker.stats_ready.connect(self.on_stats)
        self.worker.finished_ok.connect(self.on_finish)
        self.worker.error_occurred.connect(self.on_error)
        self.worker.start()

    def on_chunk(self, chunk, is_thinking):
        if not self.current_active_bubble or not self.is_generating:
            return
        if is_thinking:
            self.current_active_bubble.append_thinking(chunk)
        else:
            self.current_active_bubble.append_response(chunk)
        self.scroll_to_bottom()

    def on_stats(self, ttft, speed, tokens):
        if self.current_active_bubble and self.is_generating:
            self.current_active_bubble.set_stats(ttft, speed, tokens)
            self.scroll_to_bottom()

    def on_finish(self):
        if not self.is_generating:
            return
        self.is_generating = False
        self._last_start_time = 0.0
        if self.current_active_bubble:
            self.current_active_bubble.finalize_markdown()
            full_ans = self.current_active_bubble.response_buffer
            if full_ans:
                self.messages.append({"role": "assistant", "content": full_ans})
        self.set_generating_state(False)
        self.scroll_to_bottom()

    def on_error(self, err):
        if not self.is_generating:
            return
        if self.current_active_bubble:
            self.current_active_bubble.set_error(err)
        self.on_finish()

    def abort_generation(self):
        if not self.is_generating:
            return
        self.is_generating = False
        self._last_start_time = 0.0

        if self.worker:
            for sig in (self.worker.chunk_received, self.worker.stats_ready, self.worker.finished_ok, self.worker.error_occurred):
                try:
                    sig.disconnect()
                except Exception:
                    pass
            self.worker.abort()
            self.worker.wait(300)
            self.worker = None

        if self.current_active_bubble:
            self.current_active_bubble.append_response("\n\n*[Yanıt kullanıcı tarafından durduruldu]*")
            self.current_active_bubble.finalize_markdown(suppress_auto_run=True)
            full_ans = self.current_active_bubble.response_buffer
            if full_ans:
                self.messages.append({"role": "assistant", "content": full_ans})

        self.set_generating_state(False)
        self.scroll_to_bottom()
