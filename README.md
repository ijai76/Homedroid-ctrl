# Homedroid-ctrl

Lihat dan kontrol layar HP Android dari browser HP lain. Server berjalan di HP itu sendiri
(Homedroid Deployments) dan memakai ADB lokal `127.0.0.1:5555`.

`adb screencap` -> `ffmpeg` -> MJPEG di `<img>`; sentuhan dan tombol -> `adb shell input`.
Hanya pustaka standar Python, tanpa paket pip.

## 1. Siapkan HP target (sekali, pakai PC)

1. Developer options: aktifkan **USB debugging**. Jika ada, aktifkan **Disable permission monitoring** (ColorOS).
2. Colok USB ke PC, lalu `adb tcpip 5555`. **Ulangi setiap kali HP reboot.**

## 2. Deploy

Homedroid (`:8800`) -> Deployments -> New deployment -> From Git

| Kolom | Isi |
| --- | --- |
| Port | `8787` |
| Repository URL | `https://github.com/ijai76/Homedroid-ctrl` |
| Branch | `main` |
| Runtime | Python |
| Build command | `apk add --no-cache android-tools ffmpeg` |
| Start command | `exec python app.py` |
| Environment | `CTRL_TOKEN` = token acak minimal 16 karakter |

## 3. Izinkan ADB (sekali)

Buka `http://IP-HP:8787`, login dengan nama apa saja dan password = `CTRL_TOKEN`.
Saat pertama kali, HP menampilkan **Allow USB debugging?** untuk kunci ADB milik server.
Layar rusak: jalankan `scrcpy -d` dari PC, centang **Always allow**, lalu OK.

## Kontrol

Ketuk = tap, geser = swipe, tahan = long press. **Wake** menyalakan layar. Layar mati tampil hitam.

## Batasan

- Perkiraan beberapa FPS saja di Helio P35; pilih 360p bila lambat. Tiap `input` bisa butuh sekitar 1 detik.
- Teks hanya ASCII (batasan `input text`); urutan `%s` terketik sebagai spasi.
- Satu penonton pada satu waktu. Tanpa suara. Konten `FLAG_SECURE` tampil hitam.

## Keamanan

- HTTP biasa: pakai hanya di Wi-Fi tepercaya atau lewat Tailscale. Jangan buka port ke internet.
- Siapa pun yang punya token bisa mengendalikan HP ini sepenuhnya.
- Port ADB 5555 terbuka di jaringan (dilindungi dialog otorisasi ADB). Jangan izinkan kunci yang tidak dikenal.

## Tes

`python3 test_app.py` (butuh `ffmpeg`).
