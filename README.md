# Homedroid-ctrl

Panel kontrol ringan untuk HP Android yang menjalankan [Homedroid](https://github.com/sudiptacmd/homedroid).
Hanya pustaka standar Python, tanpa dependensi.

Fitur: status perangkat, senter, TTS, foto kamera, dan (opsional) perintah shell di Alpine.

## Deploy

Deployments → New deployment → From Git

| Kolom | Isi |
| --- | --- |
| Name | `homedroid-ctrl` |
| Port | `8787` |
| Repository URL | `https://github.com/ijai76/Homedroid-ctrl` |
| Branch | `main` |
| Runtime | Python |
| Build command | (kosongkan) |
| Start command | `exec python app.py` |

Repo privat perlu akses dari HP: pakai repo publik, atau URL berisi token GitHub read-only.

## Environment variables

| Nama | Wajib | Keterangan |
| --- | --- | --- |
| `CTRL_TOKEN` | ya | Token login, minimal 16 karakter. Buat: `head -c 24 /dev/urandom \| base64` |
| `HOMEDROID_PASSWORD` | untuk status/senter/TTS/kamera | Password dashboard Homedroid |
| `HOMEDROID_URL` | tidak | Default `http://127.0.0.1:8800` |
| `ALLOW_SHELL` | tidak | `1` untuk mengaktifkan `/api/run` |

`PORT` diisi otomatis oleh Homedroid. File `.env` tidak dibaca aplikasi.

## Kamera dan senter

Butuh modul **IPCam** terpasang, dan akses kamera + mikrofon diaktifkan **sekali di aplikasi Homedroid di HP**.
Jika layar rusak, coba lewat `scrcpy` (perlu USB debugging yang sudah aktif) atau mouse USB OTG.

## API / webhook

Semua `/api/*` butuh header `Authorization: Bearer <CTRL_TOKEN>`.

```sh
H="Authorization: Bearer $CTRL_TOKEN"; U=http://IP-HP:8787
curl -H "$H" $U/api/status
curl -H "$H" -d '{"text":"Halo"}' $U/api/speak
curl -H "$H" -d '{"on":true}' $U/api/torch
curl -H "$H" -d '{"front":false}' $U/api/photo
curl -H "$H" $U/api/photo/latest -o foto.jpg
curl -H "$H" -d '{"cmd":"uptime"}' $U/api/run
```

`/health` terbuka tanpa token. Perintah shell dibatasi 30 detik, satu per satu, output 16 KB terakhir.

## Keamanan

- HTTP biasa: pakai hanya di LAN tepercaya atau lewat Tailscale. Jangan buka port ke internet.
- `ALLOW_SHELL=1` memberi pemegang token kendali penuh atas Alpine di Homedroid, termasuk
  kemungkinan membaca password dashboard. Biarkan mati jika tidak perlu.
- Jika dashboard memakai allow-list IP, tambahkan `127.0.0.1`.

## Batasan

Tanpa root, aplikasi ini tidak bisa reboot HP, mengatur layar, atau mensimulasikan sentuhan.

## Tes

`python3 test_app.py`
