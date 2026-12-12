#!/usr/bin/env bash
# RMX2185: ./build.sh sync|build|signed
set -euo pipefail
BOT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export AOSP_DIR="${AOSP_DIR:-${GITHUB_WORKSPACE:-$PWD}/aosp}"

case "${1:-}" in
    sync)
        REPORTS="${PREP_REPORT_DIR:-$BOT_ROOT/reports}"
        mkdir -p "$AOSP_DIR" "$REPORTS"
        REPORTS="$(cd "$REPORTS" && pwd -P)"
        cd "$AOSP_DIR"
        export GIT_TERMINAL_PROMPT=0
        export GIT_AUTHOR_NAME='ROM bot' GIT_AUTHOR_EMAIL='rom-bot@users.noreply.github.com'
        export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

        repo init -u https://github.com/LineageOS/android.git -b lineage-18.1 --depth=1 --no-clone-bundle
        git clone --depth=1 -b main https://github.com/bimuafaq/local_manifests.git .repo/local_manifests
        find .repo/local_manifests -mindepth 1 -maxdepth 1 ! -name lineageos-18.1 -exec rm -rf -- {} +
        cp .repo/local_manifests/lineageos-18.1/*.xml .repo/local_manifests/
        repo sync -c -j4 --no-clone-bundle --no-tags --optimized-fetch
        repo manifest -r -o "$REPORTS/manifest-resolved.xml"
        .repo/local_manifests/lineageos-18.1/patches/patches_apply.sh

        rm -rf -- external/chromium-webview vendor/extra
        git clone --depth=1 -b master https://github.com/LineageOS/android_external_chromium-webview.git external/chromium-webview
        git clone --depth=1 -b master https://github.com/bimuafaq/android_vendor_extra.git vendor/extra
        # Read the API key from the environment instead of retaining the upstream key.
        python3 - <<'PY'
from pathlib import Path
import re
p = Path('vendor/extra/vendorsetup.sh')
p.write_text(re.sub(r'^\s*export BB_API_KEY=.*$',
                    'export BB_API_KEY="${BB_API_KEY:-}"', p.read_text(), flags=re.M))
PY
        rm -rf prebuilts/remoteexecution-client/{latest,live}
        wget -qO- https://github.com/bimuafaq/android_vendor_extra/releases/download/reclient/reclient.tar.gz | tar -xz -C prebuilts/remoteexecution-client/
        python3 "$BOT_ROOT/scripts/prune-source.py" --apply --root "$PWD" --report "$REPORTS/prune.json"
        if [[ ${REMOVE_REPO_METADATA:-0} == 1 ]]; then
            rm -rf -- .repo
        fi
        df -h .
        ;;
    build)
        cd "$AOSP_DIR"
        OUT="$PWD/out/target/product/RMX2185"
        # Android envsetup reads unset variables; keep nounset out of this child shell.
        bash -c '
            set -e
            cd -- "$1"
            source build/envsetup.sh
            breakfast RMX2185 user
            m target-files-package otatools -j4
        ' -- "$PWD" 2>&1 | tee "build-target-files-$(date +%Y%m%d-%H%M%S).log"

        # Validate before deleting intermediates needed to recover a failed build.
        shopt -s nullglob
        inputs=("$OUT"/obj/PACKAGING/target_files_intermediates/*-target_files-*.zip)
        (( ${#inputs[@]} == 1 )) || { echo 'Expected one target-files ZIP.' >&2; exit 1; }
        for tool in sign_target_files_apks ota_from_target_files; do
            test -x "out/host/linux-x86/bin/$tool"
        done
        python3 - "${inputs[0]}" <<'PY'
import sys
import zipfile
with zipfile.ZipFile(sys.argv[1]) as archive:
    required = {'META/misc_info.txt', 'META/apkcerts.txt', 'IMAGES/system.img',
                'IMAGES/boot.img', 'IMAGES/recovery.img'}
    if required.difference(archive.namelist()) or archive.testzip():
        raise SystemExit('Target-files incomplete or corrupt; cleanup cancelled')
print('Target-files validated.')
PY
        sha256sum "${inputs[0]}" > "${inputs[0]}.sha256"
        rm -rf -- "$OUT/symbols" "$PWD/out/soong/.intermediates"
        sha256sum -c "${inputs[0]}.sha256"
        df -h .
        ;;
    signed)
        cd "$AOSP_DIR"
        export OUT="$PWD/out/target/product/RMX2185"
        HOST="$PWD/out/host/linux-x86"
        KEYS="$PWD/vendor/lineage-priv/keys"
        export JAVA_HOME="$PWD/prebuilts/jdk/jdk11/linux-x86"
        export PATH="$JAVA_HOME/bin:$HOST/bin:$PATH"
        export TMPDIR="$PWD/out/signing-tmp"
        mkdir -p "$TMPDIR"
        SIGNED_TARGET="$OUT/signed-target_files.zip"
        SIGNED_OTA="$OUT/lineage-18.1-$(date +%Y%m%d)-UNOFFICIAL-RMX2185-signed.zip"

        shopt -s nullglob
        inputs=("$OUT"/obj/PACKAGING/target_files_intermediates/*-target_files-*.zip)
        (( ${#inputs[@]} == 1 )) || { echo 'Expected one target-files ZIP.' >&2; exit 1; }
        [[ ! -e "$SIGNED_TARGET" && ! -e "$SIGNED_OTA" ]] || {
            echo 'Move existing signing outputs before retrying.' >&2; exit 1;
        }
        {
            sign_target_files_apks -o -d "$KEYS" "${inputs[0]}" "$SIGNED_TARGET"
            ota_from_target_files --path "$HOST" -k "$KEYS/releasekey" "$SIGNED_TARGET" "$SIGNED_OTA"
            python3 - "$SIGNED_OTA" <<'PY'
import sys
import zipfile
with zipfile.ZipFile(sys.argv[1]) as archive:
    if archive.testzip() or 'META-INF/com/android/metadata' not in archive.namelist():
        raise SystemExit('OTA incomplete or corrupt')
print('OTA CRC and metadata: OK (not signature verification).')
PY
            (cd "$OUT" && sha256sum "$(basename "$SIGNED_OTA")") > "$SIGNED_OTA.sha256"
            echo "Selesai: $SIGNED_OTA"
        } 2>&1 | tee "signed-ota-$(date +%Y%m%d-%H%M%S).log"
        ;;
    *)
        echo "Usage: $0 {sync|build|signed}" >&2
        exit 2
        ;;
esac
