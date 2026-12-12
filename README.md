# ROM build bot — LineageOS 18.1 / RMX2185

Repo khusus build, signing OTA, dan GitHub Release. Tidak menyediakan sesi remote/SSH.

## Alur

```text
Free disk → install dependencies
→ sync source + patch + WebView/vendor/keys/RBE
→ prune source + simpan resolved manifest + hapus .repo (CI)
→ build target-files-package + otatools
→ validasi target-files ZIP
→ hapus symbols/ dan out/soong/.intermediates
→ sign target-files + generate OTA
→ cek CRC, metadata, dan SHA-256
→ upload OTA + checksum ke draft release → verifikasi assets → publish
```

Hanya satu workflow: **Build ROM and release** (`build.yml`), dijalankan manual lewat **Actions → Build ROM and release → Run workflow**. Push/PR tidak memicu build atau pemeriksaan otomatis; lint dan tes dijalankan lokal.

Build memakai Ubuntu 24.04, 2 jobs, timeout kompilasi 4 jam, total job 350 menit. Tidak memakai `bacon` atau full `make clean`.

## Struktur

```text
.github/workflows/
  build.yml             # Orkestrasi build dan release
setup_rom.sh            # Entry point persiapan source
scripts/
  install-deps.sh       # Dependency Ubuntu 24.04 amd64
  debloat-runner.sh     # Cleanup khusus disposable GitHub-hosted runner
  apply-patches.py      # Patch sesuai daftar upstream
  prune-source.py       # Pruning dengan validasi layout/toolchain
  build.sh              # Build → validasi → cleanup → signing
  resign-ota.sh         # Signing mandiri, tanpa kompilasi ulang
  release.js            # Validasi checksum → upload streaming → publish
tests/                  # Tes offline persiapan, build, dan release
```

`setup_rom.sh` menyalin `build.sh` dan `resign-ota.sh` ke root source AOSP. Keduanya dijalankan dari sana, bukan langsung dari folder `scripts/` repo bot.

## Secret dan release

Satu secret build: **`BB_API_KEY`**, untuk RBE BuildBuddy melalui `vendorsetup.sh`. RBE tetap dipertahankan. Key hard-coded upstream diganti dengan pembacaan environment, bukan disalin ke source. Jangan upload log Soong/environment karena bisa memuat RBE headers; rotate key yang pernah terpublikasi.

Release memakai action resmi **[`actions/github-script@v9`](https://github.com/actions/github-script)** dan GitHub REST API, tanpa `gh` CLI atau PAT. `actions/create-release` dan `actions/upload-release-asset` lama tidak dipakai karena sudah tidak dipelihara.

- Token: `GITHUB_TOKEN` dengan `contents: write` pada job build; kebijakan repo/organisasi harus mengizinkan release.
- Tag unik: `lineage-18.1-RMX2185-<run_id>-<attempt>`, menunjuk commit workflow yang dibuild; tidak menimpa release lama.
- SHA-256 diverifikasi sebelum membuat draft. OTA diupload sebagai stream, bukan dibaca seluruhnya ke RAM.
- Draft baru dipublish setelah kedua asset terkonfirmasi nama, ukuran, dan status upload-nya. Gagal upload menyisakan draft untuk diperiksa/dihapus manual, bukan release publik parsial.
- Secret lama `TS_AUTHKEY` tidak digunakan lagi dan boleh dihapus dari pengaturan repository.

## Build lokal

Pada Ubuntu 24.04 amd64 dengan disk cukup:

```bash
./scripts/install-deps.sh
AOSP_DIR="$HOME/bi/aosp" ./setup_rom.sh
cd "$HOME/bi/aosp"
BB_API_KEY='<key-anda>' TIMEOUT=5h JOBS=2 ./build.sh
```

Sebaiknya inject `BB_API_KEY` lewat environment/secret manager, jangan tulis nilai asli di shell history.

Setup hanya menerima directory source **kosong**, dan membutuhkan setidaknya **85 GiB kosong sebelum sync**. Runner standar tidak dijamin cukup; pilih runner/disk lebih besar jika pemeriksaan ini gagal. Cleanup tidak bisa menambah kapasitas fisik.

`.repo` dipertahankan secara default untuk build lokal. CI memakai `REMOVE_REPO_METADATA=1` setelah menyimpan resolved manifest ke `reports/`. `scripts/debloat-runner.sh` menolak berjalan di luar disposable GitHub-hosted runner; gunakan `--dry-run` untuk melihat rencananya. Script mempertahankan internals runner, Node, Python sistem, Docker, JDK 11/17; tidak memakai blanket `apt autoremove`.

Pruning khusus layout Android 11/RMX2185: membuang payload macOS, lima Clang lama, Rust 1.34.2, emulator, fixture/docs, dan JAR Gradle berlebih. RBE, JDK tree 8/9/11, Clang wajib, CTS, ABI dumps, dan source inti dijaga. Layout tidak cocok → abort.

Build/validasi target-files gagal → tidak menghapus intermediates atau memulai signing. Jika signing gagal setelah cleanup, pindahkan output signing parsial lalu ulang `./resign-ota.sh` dari root AOSP. **Jangan ulang `mka otatools`**: tools sudah dibuild, intermediates sudah dihapus.

## Batas keamanan dan reproducibility

- Default signing keys berasal dari repo publik `bimuafaq/keys`, hanya untuk eksperimen; `releasekey` pada eksperimen upstream menunjuk `testkey`. **Bukan private production keys.** Ganti sebelum distribusi serius; jangan commit/upload private keys.
- CRC, keberadaan metadata, dan SHA-256 bukan verifikasi signature atau jaminan ROM aman diboot/flash. Tidak ada tes perangkat otomatis.
- Local manifests dan vendor extra dipin ke commit; WebView `master`, keys `HEAD`, dan beberapa branch project masih bergerak. Reclient dan dua `.deb` legacy dicek SHA-256. Build belum hermetic/reproducible.
- Actions memakai version tags, bukan commit SHA. Pin SHA jika membutuhkan kontrol supply-chain lebih ketat.

## Cek lokal tanpa build

```bash
for script in setup_rom.sh scripts/*.sh; do bash -n "$script"; done
shellcheck setup_rom.sh scripts/*.sh
python3 -m unittest discover -s tests -v
node --test tests/test_release.js
# Opsional, jika actionlint terpasang:
actionlint
```

Tes release memakai client GitHub palsu dan file fixture lokal; tidak mengupload atau membuat release sungguhan. Full sync/build/sign/release tetap perlu diuji pada runner baru dengan kapasitas dan secret yang sesuai.
