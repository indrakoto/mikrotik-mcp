# MCP Server untuk MikroTik RouterOS

Contoh MCP server yang menjembatani Claude ke perangkat MikroTik, lewat:

- **SSH console** (`paramiko`) — tool `run_command`, menjalankan perintah CLI RouterOS mentah.
- **RouterOS API** (`librouteros`) — tool `list_interfaces`, `list_ip_addresses`,
  `get_system_resource`, `get_logs` untuk query terstruktur yang lebih aman daripada
  console bebas.

Ini **contoh/starter**, bukan produk resmi Anthropic maupun MikroTik. Uji dulu di
router lab/non-produksi sebelum dipakai di jaringan yang penting.

## 1. Instalasi

```bash
cd mikrotik-mcp
python3 -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## 2. Siapkan akun di router

Jangan pakai akun `admin` utama. Di RouterOS, buat user terbatas, idealnya read-only:

```
/user group add name=mcp-readonly policy=read,api,ssh,!write,!policy,!test,!winbox,!password,!web,!sniff,!sensitive,!romon
/user add name=mcp-bot group=mcp-readonly password="<password-kuat>"
```

Jika Anda memang perlu tool `run_command` untuk perintah yang mengubah konfigurasi,
buat grup terpisah dengan hak `write` dan pertimbangkan baik-baik risikonya (lihat
bagian Keamanan di bawah).

Aktifkan API di router bila belum:
```
/ip service enable api
# atau untuk API-SSL:
/ip service enable api-ssl
```

## 3. Konfigurasi environment variable

| Variable               | Wajib | Keterangan                                      |
|-------------------------|:-----:|--------------------------------------------------|
| `MIKROTIK_HOST`          | ya    | IP/hostname router                                |
| `MIKROTIK_USER`          | ya    | Username                                          |
| `MIKROTIK_PASSWORD`      | ya    | Password                                          |
| `MIKROTIK_SSH_PORT`      | tidak | Default `22`                                      |
| `MIKROTIK_API_PORT`      | tidak | Default `8728` (atau `8729` jika TLS)             |
| `MIKROTIK_API_TLS`       | tidak | `1` untuk pakai API-SSL                           |
| `MIKROTIK_ALLOW_WRITE`   | tidak | `1` untuk mengizinkan `run_command` yang bersifat mengubah konfigurasi (default ditolak) |

## 4. Daftarkan ke Claude Desktop

Tambahkan ke `claude_desktop_config.json`:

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

Restart Claude Desktop. Untuk Claude Code, daftarkan server yang sama lewat
`claude mcp add` (lihat dokumentasi Claude Code untuk sintaks terbaru).

## 5. Uji manual (opsional, tanpa Claude)

Gunakan MCP Inspector untuk mencoba tool satu per satu sebelum menyambungkannya ke Claude:

```bash
npx @modelcontextprotocol/inspector venv/bin/python mikrotik_mcp_server.py
```

## Keamanan — wajib dibaca

- **Jangan expose service API/SSH router ke internet.** Batasi dengan firewall rule
  RouterOS (`/ip service` → `address` allow-list) hanya dari IP mesin yang menjalankan
  MCP server ini.
- **Gunakan akun read-only** untuk kebutuhan tanya-jawab/diagnostik. Tool `run_command`
  sengaja menolak perintah yang terlihat mengubah konfigurasi (`add`, `set`, `remove`,
  dst.) kecuali `MIKROTIK_ALLOW_WRITE=1` di-set — anggap ini pengaman tambahan, bukan
  pengganti akun dengan hak akses yang memang dibatasi di sisi router.
- **Password tersimpan sebagai teks biasa** di environment variable/config file. Jaga
  izin file `claude_desktop_config.json` (mis. `chmod 600`), dan pertimbangkan
  menyimpan kredensial di secret manager lalu memuatnya ke environment saat server
  dijalankan, bukan menaruhnya langsung di file config.
- **Audit log**: aktifkan logging di RouterOS (`/system logging`) supaya semua
  perintah yang masuk lewat SSH/API tetap tercatat, terlepas dari apa yang
  dijalankan lewat MCP ini.
- Pertimbangkan memisahkan dua server: satu read-only (aman dipakai bebas), satu lagi
  dengan hak tulis yang hanya diaktifkan sementara saat benar-benar dibutuhkan.

## Kustomisasi

- Tambah tool baru dengan menambahkan fungsi berdekorasi `@mcp.tool()` di
  `mikrotik_mcp_server.py`, memanggil `_api_connect()` dan `api.path(...)` sesuai
  menu RouterOS API yang diinginkan (mis. `api.path("ip", "firewall", "filter")`).
- `librouteros` mendukung operasi tulis lewat `api.path(...).add(...)`,
  `.update(...)`, `.remove(...)` — jika ingin tool API terstruktur yang bisa menulis,
  lebih aman memakai ini daripada mengizinkan `run_command` bebas, karena parameternya
  eksplisit per-field, bukan string perintah bebas.
