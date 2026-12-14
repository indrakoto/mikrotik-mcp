# MikroTik MCP Server

MCP (Model Context Protocol) server yang memungkinkan asisten AI di klien MCP apa pun
(Antigravity, VS Code, Claude, Cursor, Gemini CLI, dll.) memeriksa konfigurasi router **MikroTik RouterOS** lewat tool calling.

> **Status: starter / work in progress.** Bukan produk resmi MikroTik. Default-nya
> **read-only**. Uji dulu di router lab sebelum dipakai di jaringan penting.

Diuji pada: hAP ax lite, RouterOS 7.19.6 (stable).

## Fitur

| Tool | Jalur | Fungsi |
|---|---|---|
| `run_command` | SSH (`paramiko`) | Menjalankan satu perintah CLI RouterOS (mis. `/ip firewall filter print`) |
| `list_interfaces` | RouterOS API (`librouteros`) | Daftar interface |
| `list_ip_addresses` | RouterOS API | Daftar alamat IP |
| `get_system_resource` | RouterOS API | Versi, CPU, memori, uptime |
| `get_logs` | RouterOS API | Log terbaru (maks. 100 entri) |

Tool API butuh service `api` aktif di router. Untuk pemakaian SSH saja, cukup `run_command`.

## Prinsip keamanan

1. **Pengaman utama ada di router, bukan di kode.** Pakai akun dengan grup berhak
   **read saja**. Router sendiri akan menolak perubahan, apa pun perintah yang dikirim.
2. Filter kata kunci di `run_command` hanyalah lapisan tambahan dan bisa dilewati.
3. Jangan pakai akun `admin` untuk MCP.
4. Jangan commit kredensial. Gunakan `.env` (sudah di `.gitignore`).
5. Perubahan konfigurasi harus dikonfirmasi manusia sebelum dijalankan.
6. Jangan ekspos SSH/API router ke internet. Batasi `address=` di `/ip service`.

## 1. Instalasi

```bash
git clone https://github.com/indrakoto/mikrotik-mcp.git
cd mikrotik-mcp
python3 -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## 2. Siapkan akun read-only di router

Jalankan di terminal/Winbox router (perubahan ini dilakukan manual oleh Anda):

```
/user group add name=mcp-ro policy=read,api,ssh,!write,!policy,!test,!winbox,!password,!web,!sniff,!sensitive,!romon
/user add name=mcp-bot group=mcp-ro password="<password-kuat>"
```

Pastikan SSH aktif dan sebaiknya dibatasi ke LAN:

```
/ip service enable ssh
/ip service set ssh address=192.168.88.0/24
```

## 3. Konfigurasi

Server membaca konfigurasi dari **environment variable**. Cara memberikannya ada dua:

- Lewat blok `env` di konfigurasi klien MCP (lihat bagian 5), atau
- Lewat shell untuk uji manual: salin `.env.example` menjadi `.env`, isi, lalu
  `set -a; source .env; set +a` sebelum menjalankan server/Inspector.

> Server **tidak** membaca file `.env` secara otomatis.

| Variable | Wajib | Keterangan |
|---|:---:|---|
| `MIKROTIK_HOST` | ya | IP/hostname router |
| `MIKROTIK_USER` | ya | Username (akun read-only) |
| `MIKROTIK_PASSWORD` | ya | Password |
| `MIKROTIK_SSH_PORT` | tidak | Default `22` |
| `MIKROTIK_API_PORT` | tidak | Default `8728` (`8729` jika TLS) |
| `MIKROTIK_API_TLS` | tidak | `1` untuk API-SSL |
| `MIKROTIK_ALLOW_WRITE` | tidak | `1` mengizinkan perintah tulis. Default `0` |

## 4. Uji dengan MCP Inspector (opsional)

```bash
npx @modelcontextprotocol/inspector venv/bin/python mikrotik_mcp_server.py
```

## 5. Daftarkan ke klien MCP

Server ini memakai transport **stdio** standar MCP, sehingga bisa dipakai di klien MCP
mana pun: Antigravity, VS Code (Copilot), Claude Desktop, Claude Code, Cursor, Gemini CLI,
dan lainnya. Yang berbeda hanya **lokasi file konfigurasi** dan sedikit nama key-nya.

Isi intinya sama di semua klien (`command`, `args`, `env`):

```json
{
  "mcpServers": {
    "mikrotik": {
      "command": "/path/absolut/ke/mikrotik-mcp/venv/bin/python",
      "args": ["/path/absolut/ke/mikrotik-mcp/mikrotik_mcp_server.py"],
      "env": {
        "MIKROTIK_HOST": "192.168.88.1",
        "MIKROTIK_USER": "mcp-bot",
        "MIKROTIK_PASSWORD": "ganti-dengan-password-anda"
      }
    }
  }
}
```

### Contoh per klien

| Klien | Cara mendaftarkan |
|---|---|
| **Antigravity** | Buka panel agent → *Manage MCP Servers* → *View raw config*, lalu tambahkan blok `mikrotik` di `mcpServers` |
| **VS Code** | File `.vscode/mcp.json`. Key-nya `servers` (bukan `mcpServers`), tambahkan `"type": "stdio"` |
| **Claude Desktop** | `claude_desktop_config.json`, format `mcpServers` seperti di atas |
| **Claude Code** | `claude mcp add mikrotik -e MIKROTIK_HOST=... -- /path/venv/bin/python /path/mikrotik_mcp_server.py` |
| **Cursor** | `~/.cursor/mcp.json`, format `mcpServers` |
| **Gemini CLI** | `~/.gemini/settings.json`, format `mcpServers` |

Lokasi dan sintaks dapat berubah antarversi, jadi cek dokumentasi resmi klien Anda.

Contoh VS Code (`.vscode/mcp.json`):

```json
{
  "servers": {
    "mikrotik": {
      "type": "stdio",
      "command": "/path/absolut/ke/mikrotik-mcp/venv/bin/python",
      "args": ["/path/absolut/ke/mikrotik-mcp/mikrotik_mcp_server.py"],
      "env": {
        "MIKROTIK_HOST": "192.168.88.1",
        "MIKROTIK_USER": "mcp-bot",
        "MIKROTIK_PASSWORD": "ganti-dengan-password-anda"
      }
    }
  }
}
```

File konfigurasi klien berisi password, jadi **jangan di-commit** ke repo.

## Catatan macOS

Jika koneksi ke router ditolak dengan `No route to host`, aktifkan izin
**System Settings → Privacy & Security → Local Network** untuk aplikasi yang
menjalankan server (VS Code, Antigravity, Terminal).

## Struktur repo

```
mikrotik_mcp_server.py   # kode server MCP
requirements.txt         # dependensi Python
.env.example             # contoh konfigurasi (tanpa rahasia)
.gitignore
LICENSE
README.md
```

## Lisensi

[MIT](LICENSE) © 2026 Indra Koto. Perangkat lunak disediakan "apa adanya", tanpa jaminan.
Anda bertanggung jawab atas perubahan yang terjadi pada router Anda.

## Roadmap

- [ ] Izinkan `export`/`print` yang aman, dan buat mode read-only lebih ketat
- [ ] Autentikasi SSH key
- [ ] Tool generik baca (`api_print`)
- [ ] Tool tulis terbatas dengan backup otomatis dan konfirmasi manual
