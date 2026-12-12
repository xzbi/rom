# ROM build bot — LineageOS 18.1 / RMX2185

Dua workflow utama, dipisah supaya remote development teu kacampur full build.

## 1. Development — manual + Tailscale

**Actions → Development (Tailscale SSH) → Run workflow.**

Ngan checkout repo bot, nyetel identitas Git, jeung muka Tailscale SSH:

```bash
ssh runner@duck2
cd /path/repository/from/job-summary
# Ngulik, edit, commit...
# Lamun rék push, login ku akun sorangan:
gh auth login
gh auth setup-git
git push
```

- **Teu sync AOSP, teu debloat, teu build ROM.** Pikeun repo séjén, clone manual.
- Butuh GitHub Secret **`TS_AUTHKEY`**, disarankeun ephemeral tagged key.
- Tailscale: `github-action@v4`, hostname `duck2`, `tag:ci`, quiet logs, `--ssh`.
- Tailnet ACL/grants jeung SSH policy kudu ngidinan identitas anjeun → `tag:ci`, user lokal `runner`. Ieu henteu otomatis owner-only. Paké IP Tailscale lamun MagicDNS teu aktif/hostname bentrok.
- Step tunggu: `while true; do sleep 60; done`. **Stop ku Cancel workflow di GitHub Actions.** Henteu auto-restart job.
- Job dibatesan **350 menit**; loop henteu ngalangkungan wates GitHub-hosted runner (umumna maksimal 6 jam).
- Runner ephemeral: **push/download karya heula saméméh cancel atawa deadline**. Action logout ti Tailscale nalika job tamat.
- Checkout henteu nyimpen token GitHub. Aksés push ngaliwatan login anjeun, lain token write otomatis. Ulah bagikeun sesi remote.

## 2. Build — otomatis → GitHub Release, tanpa remote

Jalan otomatis nalika file build (`setup_rom.sh`, `scripts/`, `helpers/`, workflow build) dipush ka **main/master**. Bisa ogé **Actions → Build ROM and release → Run workflow**. Push README atawa workflow development wungkul henteu micu full build.

```text
Free disk + install deps
→ sync LineageOS 18.1 / RMX2185 + patch + WebView/vendor/keys/RBE
→ prune source + simpen resolved manifest + hapus .repo
→ m target-files-package otatools -j2
→ validasi target-files ZIP
→ hapus symbols/ + out/soong/.intermediates
→ sign target-files + generate OTA
→ CRC + metadata + SHA-256
→ GitHub Release: OTA signed.zip + .sha256
```

**Teu aya Tailscale/remote dina workflow build.** Release ngan dijieun lamun sakabéh step sukses. Tag unik maké run ID jeung attempt; teu nimpa release heubeul. Release make `GITHUB_TOKEN` kalayan `contents: write`; teu butuh PAT. Pastikeun aturan repository/organisasi ngidinan token nyieun release.

Default: Ubuntu 24.04, 2 jobs, timeout tahap build 4 jam, total job 350 menit (kaasup sync/signing/release). `bacon` henteu dipaké. Teu aya full `make clean` saméméh target-files valid.

### Secrets

| Secret | Dipaké ku |
|---|---|
| `TS_AUTHKEY` | Development: login Tailscale |
| `BB_API_KEY` | Build: RBE BuildBuddy via `vendorsetup.sh` |

RBE client **tetep dijaga**. Assignment key hard-coded upstream diganti ku environment `BB_API_KEY`; setup henteu nyalin nilai secret kana source. **Ulah upload log Soong/environment**, sabab bisa ngandung RBE headers. API key anu kungsi kapublish kudu di-rotate.

### Disk jeung signing keys

- Sync awal butuh sahenteuna **85 GiB kosong**, saméméh pruning. `ubuntu-24.04` henteu ngajamin disk 145 GiB sapertos eksperimen manual. Lamun teu cukup, setup eureun; pilih runner/disk anu leuwih gedé dina `build.yml`. Loop/cleanup moal nyieun kapasitas anyar.
- Source pruning khusus Android 11/RMX2185: payload macOS, lima Clang heubeul, Rust 1.34.2, emulator, fixture/docs, jeung versi Gradle berlebih. **RBE, JDK tree 8/9/11, Clang wajib, CTS, ABI dumps, jeung source inti dijaga.** Layout teu cocog → abort.
- Keys default tina **repo publik** `bimuafaq/keys`, pikeun eksperimen. **Ieu lain private production signing keys.** Dina eksperimen `releasekey` symlink ka `testkey`. Ganti keys saméméh distribusi serius; ulah commit/upload private keys.
- Signed ZIP + CRC henteu ngajamin boot/flashing aman. Release ditandaan eksperimen; teu aya tes perangkat otomatis.

## File anu perlu diulik

```text
.github/workflows/development.yml  # Remote manual, tunggu nepi dicancel
.github/workflows/build.yml        # Auto build + release
setup_rom.sh                      # Sync/patch/vendor/RBE preparation
helpers/build.sh                  # Target-files + cleanup + panggil signing
helpers/resign-ota.sh              # Signing mandiri, tanpa mka deui
scripts/                          # Deps, runner cleanup, patch/prune safety
```

`check.yml` ngan CI leutik keur lint/unit tests dina push/PR, lain workflow full build katilu.

Setup ngan narima directory source kosong. Local manifests jeung vendor extra dipin kana commit eksperimen; WebView `master`, keys `HEAD`, jeung branch project séjén masih bisa robah. Reclient jeung dua legacy `.deb` diverifikasi SHA-256. Ieu **can hermetic/reproducible build**.

Manual dina mesin Ubuntu 24.04 amd64 anu cukup disk:

```bash
./scripts/install-deps.sh
AOSP_DIR="$HOME/bi/aosp" ./setup_rom.sh
cd "$HOME/bi/aosp"
TIMEOUT=5h JOBS=2 ./build.sh
```

Setup bisa nyimpen `.repo` pikeun manual (default). Workflow build nyetel `REMOVE_REPO_METADATA=1` pikeun hemat disk. `scripts/debloat-runner.sh` ngan diidinan dina disposable GitHub-hosted runner, lain server pribadi. Bisa cek daptar ku `./scripts/debloat-runner.sh --dry-run` dina hosted runner. Ieu ogé ngabersihan cache action, standalone tools cloud/Kubernetes, jeung symlink launcher kana payload anu dipiceun; JDK 11/17, Node, Python sistem, runner jeung Tailscale dijaga. Teu maké blanket `apt autoremove`.

Sanggeus cleanup kompilasi, signing gagal bisa ditalungtik tuluy diulang via `resign-ota.sh`; pindahkeun output signing parsial heula. **Ulah ngulang `mka otatools`**, tools geus aya tapi intermediates geus dipiceun.

## Cek lokal (teu build)

```bash
shellcheck setup_rom.sh scripts/*.sh helpers/*.sh
python3 -m unittest discover -s tests -v
```

CI teu nyieun release atawa masihan secrets ka PR. Full workflow sync/build/release kudu diuji dina runner anyar. Actions masih make version tags; pin commit SHA lamun perlu supply-chain control leuwih ketat.
