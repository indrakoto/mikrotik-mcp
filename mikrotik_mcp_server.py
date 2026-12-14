#!/usr/bin/env python3
"""
mikrotik_mcp_server.py
----------------------
MCP (Model Context Protocol) server untuk memeriksa router MikroTik RouterOS.
Berjalan di klien MCP apa pun (Antigravity, VS Code, Claude, Cursor, dll.)
lewat transport stdio.

Jalur koneksi:
  1. SSH console  (paramiko)     -> tool run_command (HANYA BACA)
  2. RouterOS API (librouteros)  -> tool terstruktur (interface, IP, resource, log)

Konfigurasi (environment variable, atau file .env di folder ini):
  MIKROTIK_HOST          - IP/hostname router                       (wajib)
  MIKROTIK_USER          - username                                 (wajib)
  MIKROTIK_PASSWORD      - password (opsional jika memakai SSH key)
  MIKROTIK_SSH_KEY       - path private key SSH (opsional)
  MIKROTIK_SSH_PORT      - default 22
  MIKROTIK_API_PORT      - default 8728 (8729 jika MIKROTIK_API_TLS=1)
  MIKROTIK_API_TLS       - "1" untuk memakai API-SSL

KEAMANAN: server ini HANYA-BACA. run_command memakai allowlist ketat, tetapi itu
hanya lapisan tambahan. Pengaman utama adalah akun router dengan grup berhak
`read` saja (tanpa write). Lihat README.md.
"""

import os
import re
import ssl
import shlex
from pathlib import Path
from typing import Any

import paramiko
from dotenv import load_dotenv
from librouteros import connect as ros_connect
from librouteros.login import plain as ros_login_plain

from mcp.server.mcpserver import MCPServer

# Muat .env dari folder script (bukan dari cwd klien), tanpa menimpa env yang sudah ada.
load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

mcp = MCPServer("mikrotik")

MAX_OUTPUT_CHARS = 20000

# ---------------------------------------------------------------------------
# Konfigurasi
# ---------------------------------------------------------------------------

def _cfg(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None or value == "":
        raise RuntimeError(
            f"Environment variable {name} belum di-set. Lihat README.md untuk konfigurasi."
        )
    return value


# ---------------------------------------------------------------------------
# Validasi perintah (allowlist, hanya baca)
# ---------------------------------------------------------------------------

# Karakter/ekspresi yang bisa dipakai untuk menyelundupkan perintah lain.
_FORBIDDEN_CHARS = re.compile(r"[;\n\r|&`$\[\]{}()<>\\]")

# Kata kerja yang diizinkan.
_READ_VERBS = {"print", "export"}

# Kata kerja yang mengubah sesuatu. Dipakai untuk menolak singkatan (mis. "rem", "dis").
_WRITE_VERBS = (
    "add", "remove", "set", "enable", "disable", "reset", "import", "restore",
    "upgrade", "downgrade", "reboot", "shutdown", "move", "edit", "unset",
    "run", "execute", "install", "check-installation", "flash", "comment",
    "copy", "reset-configuration", "export-file", "save", "load", "fetch",
    "sniffer", "scan", "monitor", "send", "kill",
)

# Argumen yang berbahaya atau membuat perintah berjalan tanpa henti / menulis file.
_FORBIDDEN_ARGS = (
    "file=", "interval=", "follow", "follow-only", "show-sensitive", "once=no",
    "terse-file", "as-script",
)

_MENU_WORD = re.compile(r"^[a-z][a-z0-9-]*$")


def validate_read_only_command(command: str) -> str | None:
    """Kembalikan None jika perintah diizinkan, atau string alasan penolakan."""
    cmd = command.strip()
    if not cmd:
        return "perintah kosong"
    if len(cmd) > 500:
        return "perintah terlalu panjang"
    if _FORBIDDEN_CHARS.search(cmd):
        return "mengandung karakter yang tidak diizinkan (; | & $ [ ] { } dll.)"
    if cmd.startswith(":"):
        return "perintah scripting (diawali ':') tidak diizinkan"

    try:
        tokens = shlex.split(cmd.replace("/", " "))
    except ValueError as exc:
        return f"sintaks tidak valid: {exc}"
    if not tokens:
        return "perintah kosong"

    # Kasus khusus: ping dengan batas jumlah.
    if tokens[0] == "ping":
        count = None
        for t in tokens[1:]:
            if t.startswith("count="):
                try:
                    count = int(t.split("=", 1)[1])
                except ValueError:
                    return "count pada ping harus angka"
        if count is None or not (1 <= count <= 10):
            return "ping harus memakai count=1..10"
        return None

    # Cari kata kerja baca. Semua token sebelumnya harus berupa kata menu murni.
    verb_idx = None
    for i, t in enumerate(tokens):
        if t in _READ_VERBS:
            verb_idx = i
            break
    if verb_idx is None:
        return "hanya perintah 'print', 'export' dan 'ping count=N' yang diizinkan"

    for t in tokens[:verb_idx]:
        if not _MENU_WORD.match(t):
            return f"token tidak valid sebelum kata kerja: {t!r}"
        # Tolak singkatan dari kata kerja tulis (mis. "rem", "dis", "se").
        if any(w.startswith(t) for w in _WRITE_VERBS):
            return f"token {t!r} menyerupai perintah yang mengubah konfigurasi"

    for t in tokens[verb_idx + 1:]:
        low = t.lower()
        if any(low == a or low.startswith(a) for a in _FORBIDDEN_ARGS):
            return f"argumen {t!r} tidak diizinkan"
    return None


# ---------------------------------------------------------------------------
# Koneksi SSH
# ---------------------------------------------------------------------------

def _ssh_connect() -> paramiko.SSHClient:
    host = _cfg("MIKROTIK_HOST")
    user = _cfg("MIKROTIK_USER")
    port = int(os.environ.get("MIKROTIK_SSH_PORT", "22"))
    key = os.environ.get("MIKROTIK_SSH_KEY") or None
    password = os.environ.get("MIKROTIK_PASSWORD") or None
    if not key and not password:
        raise RuntimeError("Set MIKROTIK_PASSWORD atau MIKROTIK_SSH_KEY.")

    client = paramiko.SSHClient()
    client.load_system_host_keys()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        hostname=host,
        port=port,
        username=user,
        password=password,
        key_filename=key,
        timeout=10,
        look_for_keys=False,
        allow_agent=False,
    )
    return client


# ---------------------------------------------------------------------------
# Koneksi RouterOS API
# ---------------------------------------------------------------------------

def _api_connect():
    host = _cfg("MIKROTIK_HOST")
    user = _cfg("MIKROTIK_USER")
    password = _cfg("MIKROTIK_PASSWORD")
    use_tls = os.environ.get("MIKROTIK_API_TLS", "0") == "1"
    port = int(os.environ.get("MIKROTIK_API_PORT", "8729" if use_tls else "8728"))

    kwargs: dict[str, Any] = dict(
        host=host,
        username=user,
        password=password,
        port=port,
        login_method=ros_login_plain,
        timeout=10,
    )
    if use_tls:
        # Sertifikat router umumnya self-signed; verifikasi dimatikan secara eksplisit.
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        kwargs["ssl_wrapper"] = ctx.wrap_socket
    return ros_connect(**kwargs)


def _rows_to_text(rows: list[dict]) -> str:
    if not rows:
        return "(tidak ada data)"
    lines = []
    for i, row in enumerate(rows):
        lines.append(f"--- item {i} ---")
        for k, v in row.items():
            lines.append(f"  {k}: {v}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

_DANGEROUS_WRITE_VERBS = (
    "reset-configuration", "reboot", "shutdown", "flash", "upgrade", "downgrade",
)


def validate_write_command(command: str) -> str | None:
    """Validasi dasar untuk satu perintah tulis RouterOS."""
    cmd = command.strip()
    if not cmd:
        return "perintah kosong"
    if len(cmd) > 1000:
        return "perintah terlalu panjang"
    if any(ch in cmd for ch in ("\n", "\r", ";")):
        return "hanya satu perintah per pemanggilan yang diizinkan"
    low = cmd.lower()
    for verb in _DANGEROUS_WRITE_VERBS:
        if re.search(rf"(?<![a-z0-9-]){re.escape(verb)}(?![a-z0-9-])", low):
            return f"perintah berbahaya '{verb}' tidak diizinkan"
    return None


def _ssh_exec(command: str) -> str:
    try:
        client = _ssh_connect()
    except Exception as exc:  # noqa: BLE001
        return f"Gagal konek SSH ke router: {exc}"

    try:
        _stdin, stdout, stderr = client.exec_command(command.strip(), timeout=20)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        result = out.strip()
        if err.strip():
            result += f"\n[stderr] {err.strip()}"
        if len(result) > MAX_OUTPUT_CHARS:
            result = result[:MAX_OUTPUT_CHARS] + "\n... (output dipotong)"
        return result or "(tidak ada output)"
    except Exception as exc:  # noqa: BLE001
        return f"Gagal menjalankan perintah: {exc}"
    finally:
        client.close()


@mcp.tool()
def run_command(command: str) -> str:
    """Jalankan satu perintah console RouterOS (HANYA BACA) lewat SSH.

    Diizinkan: perintah `print` (mis. "/ip firewall filter print where chain=input"),
    `export` (mis. "/ip firewall export", tanpa file=), dan "/ping <host> count=N".
    Semua perintah lain ditolak.
    """
    reason = validate_read_only_command(command)
    if reason:
        return f"Ditolak (server ini hanya-baca): {reason}."
    return _ssh_exec(command)


@mcp.tool()
def run_write_command(command: str) -> str:
    """Jalankan satu perintah tulis console RouterOS lewat SSH.

    Hanya aktif jika environment variable MIKROTIK_ALLOW_WRITE=1.
    """
    if os.environ.get("MIKROTIK_ALLOW_WRITE", "0") != "1":
        return "Ditolak: MIKROTIK_ALLOW_WRITE belum diset ke 1 di .env."
    reason = validate_write_command(command)
    if reason:
        return f"Ditolak: {reason}."
    return _ssh_exec(command)


def _api_read(*path: str) -> str:
    try:
        api = _api_connect()
    except Exception as exc:  # noqa: BLE001
        return f"Gagal konek ke RouterOS API: {exc}"
    try:
        return _rows_to_text(list(api.path(*path)))
    except Exception as exc:  # noqa: BLE001
        return f"Gagal mengambil data {'/'.join(path)}: {exc}"
    finally:
        api.close()


@mcp.tool()
def list_interfaces() -> str:
    """Tampilkan daftar interface router (nama, tipe, status)."""
    return _api_read("interface")


@mcp.tool()
def list_ip_addresses() -> str:
    """Tampilkan daftar alamat IP di tiap interface."""
    return _api_read("ip", "address")


@mcp.tool()
def get_system_resource() -> str:
    """Tampilkan info resource router: versi RouterOS, CPU, memori, uptime."""
    return _api_read("system", "resource")


@mcp.tool()
def get_logs(topics: str = "") -> str:
    """Tampilkan log router (maksimal 100 entri terakhir).

    Argumen opsional `topics` untuk memfilter, mis. "error,critical" atau "dhcp".
    """
    try:
        api = _api_connect()
    except Exception as exc:  # noqa: BLE001
        return f"Gagal konek ke RouterOS API: {exc}"
    try:
        rows = list(api.path("log"))
        if topics.strip():
            wanted = {t.strip().lower() for t in topics.split(",") if t.strip()}
            rows = [
                r for r in rows
                if wanted & {t.lower() for t in str(r.get("topics", "")).split(",")}
            ]
        return _rows_to_text(rows[-100:])
    except Exception as exc:  # noqa: BLE001
        return f"Gagal mengambil log: {exc}"
    finally:
        api.close()


if __name__ == "__main__":
    mcp.run()
