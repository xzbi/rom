# ROM build bot — LineageOS 18.1 / RMX2185

Repo khusus build, signing OTA, dan upload hasil ke Telegram. Tidak menyediakan sesi remote/SSH atau membuat GitHub Release.

## Alur

```text
Free disk → install dependencies → checkout private signing keys
→ sync: source + patch + WebView/vendor/RBE
→ prune source + simpan resolved manifest + hapus .repo (CI)
→ build: target-files-package + otatools
→ validasi target-files ZIP
→ hapus symbols/ dan out/soong/.intermediates
→ signed: sign target-files + generate OTA
→ cek CRC, metadata, dan SHA-256
→ validasi checksum → upload signed OTA + checksum ke Telegram
```

Hanya satu workflow: **Build ROM and upload to Telegram** (`build.yml`), dijalankan manual lewat **Actions → Build ROM and upload to Telegram → Run workflow**. Push/PR tidak memicu build atau pemeriksaan otomatis; lint dan tes dijalankan lokal. Upload hanya berjalan setelah build/signing/validasi sukses.

Build memakai Ubuntu 24.04, `breakfast RMX2185 user`, dan `-j4` langsung pada command sync/build, tanpa variabel jobs atau timeout kompilasi sendiri. Workflow mengikuti timeout default GitHub Actions 360 menit dan batas GitHub-hosted runner **6 jam total**, termasuk sync, build, signing, dan upload. Build berhenti lebih awal jika selesai atau gagal. Tidak memakai `bacon` atau full `make clean`.

## Struktur

```text
.github/workflows/
  build.yml             # Orkestrasi build dan upload Telegram
build.sh                # case sync | build | signed
scripts/
  install-deps.sh       # Dependency Ubuntu 24.04 amd64
  debloat-runner.sh     # Cleanup khusus disposable GitHub-hosted runner
  prune-source.py       # Pruning dengan validasi layout/toolchain

tests/                  # Tes offline persiapan, build, dan upload
```

`scripts/install-deps.sh` membuat folder `aosp` di root repo dengan `mkdir -p aosp`. Ketiga tahap memakai direktori kerja saat ini sebagai root source; `build.sh` tidak membuat atau pindah ke folder AOSP. Di workflow, step `sync`, `build`, dan `signed` memakai `working-directory: aosp` dan memanggil `../build.sh <arg>`. Step persiapan tetap di root repo. Tiga tahap berjalan berurutan dalam satu job:

- `../build.sh sync`: sync, patch, clone tambahan, reclient, pruning, dan cleanup metadata.
- `../build.sh build`: breakfast, build target-files/otatools, validasi, lalu cleanup intermediates.
- `../build.sh signed`: signing dan pembuatan OTA/checksum, tanpa sync atau kompilasi ulang.

Signing sudah menyatu di `build.sh`; tidak ada script signer yang disalin ke AOSP. Tiap step berhenti saat command gagal; step berikutnya tidak dijalankan oleh workflow.

`do_build` menjalankan `source build/envsetup.sh`, `breakfast RMX2185 user`, dan `m target-files-package otatools -j4` langsung berurutan, tanpa `bash -c` atau step tambahan. Nounset dinonaktifkan selama perintah Android, lalu dipulihkan. Tahap build mencetak exit status kompilasi dan meneruskan kegagalan compiler/pipeline atau `tee` sebagai status nonzero, sebelum validasi/cleanup. Jika step build gagal, step **Show build error log** menjalankan `cat "$AOSP_DIR/out/error.log"`; bila log belum dibuat, pesan fallback ditampilkan. Job tetap gagal dan signing/upload tidak berjalan.

## Secret dan upload Telegram

Secrets:

- **`PAT`**: akses baca ke repo private `bimuafaq/keys` (fine-grained PAT: repository tersebut dengan `Contents: read`). Dipakai hanya oleh `actions/checkout@v7`, dengan `persist-credentials: false`.
- **`BB_API_KEY`**: RBE BuildBuddy melalui `vendorsetup.sh`.
- **`TELEGRAM_UPLOAD_CONF`**: base64 dari ZIP berisi `telegram-upload.json` dan `telegram-upload.session` yang sudah login, keduanya langsung di root ZIP (bukan folder `.config/`). Gunakan konfigurasi session default, bukan path absolut ke mesin lama.
- **`TELEGRAM_CHAT_ID`**: tujuan upload yang dapat diakses akun session tersebut.

RBE tetap dipertahankan. Reclient dipasang langsung lewat `wget -qO- ... | tar -xz`, setelah menghapus `latest` dan `live`, tanpa checksum atau pemeriksaan arsip tambahan. `vendor/extra/vendorsetup.sh` dibiarkan sesuai upstream, tanpa rewrite `BB_API_KEY`; assignment upstream dapat menimpa environment/secret. Log kegagalan Soong yang ditampilkan di Actions bisa memuat command atau RBE headers; jangan membagikan kredensial dan rotate key yang pernah terpublikasi.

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
cd aosp
../build.sh sync
../build.sh build
../build.sh signed
```

Sebaiknya inject `BB_API_KEY` lewat environment/secret manager, jangan tulis nilai asli di shell history.

Gunakan source baru pada runner/disk yang cukup. Script tidak lagi melakukan preflight source kosong, symlink, kapasitas disk, atau keberadaan keys. Actions checkout langsung ke `${{ env.AOSP_DIR }}/vendor/lineage-priv/keys`; script tidak clone atau menimpa keys lagi. Directory `aosp/` diabaikan Git repo bot agar source dan private keys tidak ikut ter-commit.

`.repo` dipertahankan secara default untuk build lokal. CI memakai `REMOVE_REPO_METADATA=1` setelah menyimpan resolved manifest ke `reports/`. `scripts/debloat-runner.sh` menolak berjalan di luar disposable GitHub-hosted runner; gunakan `--dry-run` untuk melihat rencananya. Script mempertahankan internals runner, Node, Python sistem, Docker, JDK 11/17; tidak memakai blanket `apt autoremove`.

Local manifests di-`git clone` langsung dari branch `main` ke `.repo/local_manifests`. Semua entry selain `lineageos-18.1` dibuang, lalu XML dari folder itu disalin ke root local manifests sebelum sync. Patch dijalankan langsung dari workdir AOSP dengan `.repo/local_manifests/lineageos-18.1/patches/patches_apply.sh`, tanpa helper bot. Script upstream dibiarkan apa adanya: sebagian kegagalan patch hanya dicetak dan bisa tidak menghasilkan exit nonzero.

Pruning khusus layout Android 11/RMX2185 hanya menangani payload tersisa: macOS dalam repo campuran (metadata build/license tetap dijaga), lima Clang lama, Rust 1.34.2, fixture Dexter, dan JAR Gradle berlebih. RBE, JDK tree 8/9/11 Linux, Clang wajib, CTS, ABI dumps, dan source inti dijaga. Layout tidak cocok → abort.

Build/validasi target-files gagal → tidak menghapus intermediates atau memulai signing. Jika signing gagal setelah cleanup, pindahkan output signing parsial lalu ulang `../build.sh signed` dari folder AOSP yang sama. Tidak perlu mengulang `sync`, `build`, atau `mka otatools`.

## Batas keamanan dan reproducibility

- Signing keys diambil dari repo private `bimuafaq/keys` memakai `PAT`. Jangan commit/upload private keys ke repo bot atau Telegram. Keys yang pernah dipublikasikan tetap harus diganti; membuat repo private tidak memulihkan kerahasiaan keys lama.
- CRC, keberadaan metadata, dan SHA-256 bukan verifikasi signature atau jaminan ROM aman diboot/flash. Tidak ada tes perangkat otomatis.
- Clone memakai branch bergerak: local manifests `main`, vendor extra/WebView `master`, serta default branch keys. Reclient di-stream langsung ke tar tanpa verifikasi SHA-256 atau filter Python; dua `.deb` legacy tetap dicek. Build belum hermetic/reproducible.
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
