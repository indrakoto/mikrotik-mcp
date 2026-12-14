#!/usr/bin/env python3
"""
mikrotik_mcp_server.py
-----------------------
Contoh MCP (Model Context Protocol) server yang menjembatani Claude ke
perangkat MikroTik RouterOS, lewat dua jalur:

  1. SSH console  (paramiko)     -> menjalankan perintah CLI RouterOS mentah
  2. RouterOS API (librouteros)  -> query terstruktur (interface, IP, resource, log)

Konfigurasi diambil dari environment variable (lihat README.md):
  MIKROTIK_HOST          - alamat IP/hostname router
  MIKROTIK_USER          - username
  MIKROTIK_PASSWORD      - password
  MIKROTIK_SSH_PORT      - default 22
  MIKROTIK_API_PORT      - default 8728 (gunakan 8729 jika MIKROTIK_API_TLS=1)
  MIKROTIK_API_TLS       - "1" untuk pakai API-SSL (port default jadi 8729)
  MIKROTIK_ALLOW_WRITE   - "1" untuk mengizinkan perintah yang mengubah konfigurasi
                           lewat run_command. Default "0" (hanya baca/diagnostik).

PERINGATAN KEAMANAN - baca README.md sebelum memakai ini di router produksi.
"""

import os
import re
import sys
from typing import Any

import paramiko
from librouteros import connect as ros_connect
from librouteros.login import plain as ros_login_plain

from mcp.server.mcpserver import MCPServer

mcp = MCPServer("mikrotik")

# ---------------------------------------------------------------------------
# Konfigurasi
# ---------------------------------------------------------------------------

def _cfg(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(
            f"Environment variable {name} belum di-set. Lihat README.md untuk konfigurasi."
        )
    return value


def _is_write_allowed() -> bool:
    return os.environ.get("MIKROTIK_ALLOW_WRITE", "0") == "1"


# Daftar kata kunci yang menandakan perintah RouterOS BERSIFAT MENGUBAH konfigurasi.
# Ini adalah pengecekan sederhana berbasis kata kunci, BUKAN jaminan keamanan penuh -
# selalu gunakan akun read-only di router jika memungkinkan (lihat README.md).
_WRITE_KEYWORDS = re.compile(
    r"\b(add|remove|set|enable|disable|reset|export|import|restore|upgrade|"
    r"downgrade|reboot|shutdown|move|edit)\b",
    re.IGNORECASE,
)


def _looks_like_write_command(command: str) -> bool:
    return bool(_WRITE_KEYWORDS.search(command))


# ---------------------------------------------------------------------------
# Koneksi SSH (untuk console mentah)
# ---------------------------------------------------------------------------

def _ssh_connect() -> paramiko.SSHClient:
    host = _cfg("MIKROTIK_HOST")
    user = _cfg("MIKROTIK_USER")
    password = _cfg("MIKROTIK_PASSWORD")
    port = int(os.environ.get("MIKROTIK_SSH_PORT", "22"))

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        hostname=host,
        port=port,
        username=user,
        password=password,
        timeout=10,
        look_for_keys=False,
        allow_agent=False,
    )
    return client


# ---------------------------------------------------------------------------
# Koneksi RouterOS API (untuk query terstruktur)
# ---------------------------------------------------------------------------

def _api_connect():
    host = _cfg("MIKROTIK_HOST")
    user = _cfg("MIKROTIK_USER")
    password = _cfg("MIKROTIK_PASSWORD")
    use_tls = os.environ.get("MIKROTIK_API_TLS", "0") == "1"
    default_port = "8729" if use_tls else "8728"
    port = int(os.environ.get("MIKROTIK_API_PORT", default_port))

    kwargs: dict[str, Any] = dict(
        host=host,
        username=user,
        password=password,
        port=port,
        login_methods=(ros_login_plain,),
        timeout=10,
    )
    if use_tls:
        kwargs["ssl_wrapper"] = lambda sock: __import__("ssl").wrap_socket(sock)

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

@mcp.tool()
def run_command(command: str) -> str:
    """Jalankan satu perintah console RouterOS lewat SSH dan kembalikan outputnya.

    Gunakan sintaks RouterOS CLI, contoh:
      "/interface print"
      "/ip address print"
      "/system resource print"
      "/log print"

    Perintah yang terlihat mengubah konfigurasi (add/set/remove/enable/disable/dll)
    akan DITOLAK kecuali environment variable MIKROTIK_ALLOW_WRITE=1 di-set,
    sebagai pengaman supaya tool ini tidak diam-diam mengubah router.
    """
    command = command.strip()
    if not command:
        return "Error: perintah kosong."

    if _looks_like_write_command(command) and not _is_write_allowed():
        return (
            "Ditolak: perintah ini terlihat mengubah konfigurasi router "
            f"({command!r}). Set MIKROTIK_ALLOW_WRITE=1 pada server jika Anda "
            "benar-benar ingin mengizinkan perintah tulis. Lihat README.md."
        )

    try:
        client = _ssh_connect()
    except Exception as exc:  # noqa: BLE001
        return f"Gagal konek SSH ke router: {exc}"

    try:
        stdin, stdout, stderr = client.exec_command(command, timeout=15)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        result = out.strip()
        if err.strip():
            result += f"\n[stderr] {err.strip()}"
        return result or "(tidak ada output)"
    except Exception as exc:  # noqa: BLE001
        return f"Gagal menjalankan perintah: {exc}"
    finally:
        client.close()


@mcp.tool()
def list_interfaces() -> str:
    """Tampilkan daftar interface router (nama, tipe, status running/disabled)."""
    try:
        api = _api_connect()
    except Exception as exc:  # noqa: BLE001
        return f"Gagal konek ke RouterOS API: {exc}"
    try:
        rows = list(api.path("interface"))
        return _rows_to_text(rows)
    except Exception as exc:  # noqa: BLE001
        return f"Gagal mengambil data interface: {exc}"
    finally:
        api.close()


@mcp.tool()
def list_ip_addresses() -> str:
    """Tampilkan daftar alamat IP yang terpasang di tiap interface."""
    try:
        api = _api_connect()
    except Exception as exc:  # noqa: BLE001
        return f"Gagal konek ke RouterOS API: {exc}"
    try:
        rows = list(api.path("ip", "address"))
        return _rows_to_text(rows)
    except Exception as exc:  # noqa: BLE001
        return f"Gagal mengambil data IP address: {exc}"
    finally:
        api.close()


@mcp.tool()
def get_system_resource() -> str:
    """Tampilkan info resource router: versi RouterOS, CPU, memori, uptime, dll."""
    try:
        api = _api_connect()
    except Exception as exc:  # noqa: BLE001
        return f"Gagal konek ke RouterOS API: {exc}"
    try:
        rows = list(api.path("system", "resource"))
        return _rows_to_text(rows)
    except Exception as exc:  # noqa: BLE001
        return f"Gagal mengambil data system resource: {exc}"
    finally:
        api.close()


@mcp.tool()
def get_logs(topics: str = "") -> str:
    """Tampilkan isi log router (maksimal 100 entri terakhir).

    Argumen opsional `topics` untuk memfilter, mis. "error,critical" atau "dhcp".
    Kosongkan untuk menampilkan semua topik.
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
        rows = rows[-100:]
        return _rows_to_text(rows)
    except Exception as exc:  # noqa: BLE001
        return f"Gagal mengambil log: {exc}"
    finally:
        api.close()


if __name__ == "__main__":
    mcp.run()
