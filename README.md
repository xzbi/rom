# ROM build bot — LineageOS 18.1 / RMX2185

Repo khusus build, signing OTA, dan upload hasil ke Telegram. Tidak menyediakan sesi remote/SSH atau membuat GitHub Release.

## Alur

```text
Free disk → install dependencies → checkout private signing keys
→ sync source + patch + WebView/vendor/keys/RBE
→ prune source + simpan resolved manifest + hapus .repo (CI)
→ build target-files-package + otatools
→ validasi target-files ZIP
→ hapus symbols/ dan out/soong/.intermediates
→ sign target-files + generate OTA
→ cek CRC, metadata, dan SHA-256
→ validasi checksum → upload signed OTA + checksum ke Telegram
```

Hanya satu workflow: **Build ROM and upload to Telegram** (`build.yml`), dijalankan manual lewat **Actions → Build ROM and upload to Telegram → Run workflow**. Push/PR tidak memicu build atau pemeriksaan otomatis; lint dan tes dijalankan lokal. Upload hanya berjalan setelah build/signing/validasi sukses.

Build memakai Ubuntu 24.04, `breakfast RMX2185 user`, dan `-j4` langsung pada command sync/build, tanpa variabel jobs atau timeout kompilasi sendiri. Workflow mengikuti timeout default GitHub Actions 360 menit dan batas GitHub-hosted runner **6 jam total**, termasuk sync, build, signing, dan upload. Build berhenti lebih awal jika selesai atau gagal. Tidak memakai `bacon` atau full `make clean`.

## Struktur

```text
.github/workflows/
  build.yml             # Orkestrasi build dan upload Telegram
build.sh                # Entry point sync → prune → build → validasi → cleanup → signing
scripts/
  install-deps.sh       # Dependency Ubuntu 24.04 amd64
  debloat-runner.sh     # Cleanup khusus disposable GitHub-hosted runner
  apply-patches.py      # Patch sesuai daftar upstream
  prune-source.py       # Pruning dengan validasi layout/toolchain
  resign-ota.sh         # Signing mandiri, tanpa kompilasi ulang

tests/                  # Tes offline persiapan, build, dan upload
```

Jalankan `./build.sh` dari repo bot; source berada di `${GITHUB_WORKSPACE}/aosp` pada Actions atau `$PWD/aosp` secara lokal, bukan di home. `AOSP_DIR` tetap bisa dioverride. Script berpindah ke source dan menjalankan persiapan sampai signing dalam satu alur. Hanya `resign-ota.sh` yang disalin ke root AOSP untuk retry signing tanpa kompilasi ulang.

## Secret dan upload Telegram

Secrets:

- **`PAT`**: akses baca ke repo private `bimuafaq/keys` (fine-grained PAT: repository tersebut dengan `Contents: read`). Dipakai hanya oleh `actions/checkout@v7`, dengan `persist-credentials: false`.
- **`BB_API_KEY`**: RBE BuildBuddy melalui `vendorsetup.sh`.
- **`TELEGRAM_UPLOAD_CONF`**: base64 dari ZIP berisi `telegram-upload.json` dan `telegram-upload.session` yang sudah login, keduanya langsung di root ZIP (bukan folder `.config/`). Gunakan konfigurasi session default, bukan path absolut ke mesin lama.
- **`TELEGRAM_CHAT_ID`**: tujuan upload yang dapat diakses akun session tersebut.

RBE dan pemasangan reclient tetap dipertahankan, tanpa preflight keberadaan client, inventaris/hash RBE, checksum reclient, atau pemeriksaan layout `live/latest`. Ekstraksi arsip tetap memakai filter path aman bawaan Python. Key hard-coded upstream diganti dengan pembacaan environment, bukan disalin ke source. Jangan upload log Soong/environment karena bisa memuat RBE headers; rotate key yang pernah terpublikasi.

Upload memakai **[`telegram-upload==0.7.1`](https://pypi.org/project/telegram-upload/)** dengan session akun Telegram, bukan token bot. Khusus uploader, **[`actions/setup-python@v7`](https://github.com/actions/setup-python)** memasang **Python 3.10**, lalu executable dari output `python-path` dipakai untuk membuat venv. Python 3.12 sistem tetap dipakai tahap persiapan/build; PATH global tidak diubah. Telethon, hachoir, cryptg, dan click sudah menjadi dependency `telegram-upload`.

Setup Python 3.10 dijalankan **setelah build dan validasi OTA**, bukan sebelum debloat yang menghapus `/opt/hostedtoolcache/Python`. Tidak perlu APT/PPA tambahan, `sudo pip`, atau workaround `setuptools` untuk Python 3.12. Python 3.10 termasuk rentang 3.7–3.11 yang didokumentasikan didukung oleh `telegram-upload`.

Workflow mengikuti [syntax resmi GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax): trigger manual di `on`, permission read-only, shell default di job, directory eksekusi lewat `working-directory`, input action di `with`, dan secrets di `env` masing-masing step yang membutuhkannya.

- Harus ada tepat satu signed OTA, tidak kosong, dengan SHA-256 valid sebelum upload.
- Hanya signed OTA dan `.sha256` yang diupload, bukan seluruh ZIP build atau konfigurasi session.
- Konfigurasi diekstrak ke directory sementara berizin privat; trap membersihkan konfigurasi dan venv saat step keluar, termasuk ketika upload gagal. Session tidak valid gagal tanpa menunggu input login interaktif.
- **Session memberi akses akun Telegram.** Simpan hanya sebagai secret; jangan commit, kirim ke chat, atau tampilkan isinya dalam log. Hindari memakai session yang sama bersamaan di mesin lain.
- Batas file akun biasa 2 GiB, Premium 4 GiB. File melebihi batas akan gagal; workflow tidak memecah ROM otomatis.
- `PAT` hanya untuk checkout keys, bukan GitHub Release. Tidak perlu tag release atau permission `contents: write`; secret lama `TS_AUTHKEY` tidak dipakai.

## Build lokal

Pada Ubuntu 24.04 amd64 dengan disk cukup:

```bash
./scripts/install-deps.sh
git clone git@github.com:bimuafaq/keys.git aosp/vendor/lineage-priv/keys
./build.sh
```

Sebaiknya inject `BB_API_KEY` lewat environment/secret manager, jangan tulis nilai asli di shell history.

`build.sh` hanya menerima directory source **kosong selain checkout `vendor/lineage-priv/keys`**, dan membutuhkan setidaknya **85 GiB kosong sebelum sync**. Actions checkout langsung ke `${{ env.AOSP_DIR }}/vendor/lineage-priv/keys`; script tidak clone atau menimpa keys lagi. Directory `aosp/` diabaikan Git repo bot agar source dan private keys tidak ikut ter-commit. Runner standar tidak dijamin cukup; pilih runner/disk lebih besar jika pemeriksaan ini gagal. Cleanup tidak bisa menambah kapasitas fisik.

`.repo` dipertahankan secara default untuk build lokal. CI memakai `REMOVE_REPO_METADATA=1` setelah menyimpan resolved manifest ke `reports/`. `scripts/debloat-runner.sh` menolak berjalan di luar disposable GitHub-hosted runner; gunakan `--dry-run` untuk melihat rencananya. Script mempertahankan internals runner, Node, Python sistem, Docker, JDK 11/17; tidak memakai blanket `apt autoremove`.

Local manifests dipin ke `29ce28719d7c7bc2dd29008e4de49d28772a9341`: project infra `lineage/`, `developers/build`, emulator, dan delapan prebuilt Darwin sudah dikecualikan sebelum sync, bukan dihapus ulang oleh pruning.

Pruning khusus layout Android 11/RMX2185 hanya menangani payload tersisa: macOS dalam repo campuran (metadata build/license tetap dijaga), lima Clang lama, Rust 1.34.2, fixture Dexter, dan JAR Gradle berlebih. RBE, JDK tree 8/9/11 Linux, Clang wajib, CTS, ABI dumps, dan source inti dijaga. Layout tidak cocok → abort.

Build/validasi target-files gagal → tidak menghapus intermediates atau memulai signing. Jika signing gagal setelah cleanup, pindahkan output signing parsial lalu ulang `./resign-ota.sh` dari root AOSP. **Jangan ulang `./build.sh` atau `mka otatools`**: entry point membutuhkan source kosong, tools sudah dibuild, dan intermediates sudah dihapus.

## Batas keamanan dan reproducibility

- Signing keys diambil dari repo private `bimuafaq/keys` memakai `PAT`. Jangan commit/upload private keys ke repo bot atau Telegram. Keys yang pernah dipublikasikan tetap harus diganti; membuat repo private tidak memulihkan kerahasiaan keys lama.
- CRC, keberadaan metadata, dan SHA-256 bukan verifikasi signature atau jaminan ROM aman diboot/flash. Tidak ada tes perangkat otomatis.
- Local manifests dan vendor extra dipin ke commit; WebView `master`, default branch keys, dan beberapa branch project masih bergerak. Reclient tidak dicek SHA-256; dua `.deb` legacy tetap dicek. Build belum hermetic/reproducible.
- Actions memakai version tags, bukan commit SHA. Pin SHA jika membutuhkan kontrol supply-chain lebih ketat.

## Cek lokal tanpa build

```bash
for script in build.sh scripts/*.sh; do bash -n "$script"; done
shellcheck build.sh scripts/*.sh
python3 -m unittest discover -s tests -v

# Opsional, jika actionlint terpasang:
actionlint
```

Tes validasi/upload menjalankan shell workflow dengan fixture lokal dan uploader palsu; tidak menghubungi Telegram. Full sync/build/sign/upload tetap perlu diuji pada runner baru dengan kapasitas dan secrets yang sesuai.
