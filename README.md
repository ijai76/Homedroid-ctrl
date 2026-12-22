# Homedroid-ctrl

Galeri web untuk **semua** foto dan video di HP, terbaru di atas, tanpa membuka folder satu per satu.
Tombol **Pilih** untuk menghapus banyak file sekaligus. Python pustaka standar + `ffmpeg` (thumbnail).

## Izin (sekali, di HP server)

Settings -> Apps -> Homedroid -> Permissions -> **Storage**: aktifkan. Lalu Stop dan Start server Homedroid.

## Deploy

| Kolom | Isi |
| --- | --- |
| Port | `8787` |
| Repository URL | `https://github.com/ijai76/Homedroid-ctrl` |
| Branch / Runtime | `main` / Python |
| Build command | `apk add --no-cache ffmpeg` |
| Start command | `exec python app.py` |
| Environment | `CTRL_TOKEN` = token acak minimal 16 karakter |

Buka `http://IP-HP:8787`, nama pengguna bebas, password = `CTRL_TOKEN`.

## Catatan

- **Hapus bersifat permanen**, tidak ada tempat sampah. File di kartu SD tidak bisa dihapus (batasan Android 8.1).
- "Pilih semua" hanya memilih yang sudah dimuat di layar.
- Yang dipindai: `/storage/emulated/0` dan kartu SD. Folder tersembunyi dan `Android/data` dilewati.
- Thumbnail dibuat saat pertama dilihat (bukaan pertama lambat), disimpan di `.thumbs/`.
- Video diputar apa adanya; format yang tidak didukung browser bisa diunduh.
- HTTP biasa: pakai hanya di Wi-Fi tepercaya atau Tailscale. Pemegang token bisa melihat dan menghapus semua foto dan video.

## Tes

`python3 test_app.py` (butuh `ffmpeg`).
