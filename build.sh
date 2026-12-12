#!/usr/bin/env bash
# Fresh RMX2185 source -> target-files + otatools -> validated signed OTA.
set -euo pipefail
BOT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export AOSP_DIR="${AOSP_DIR:-${GITHUB_WORKSPACE:-$PWD}/aosp}"
# Check the literal path before mkdir/cd can follow any linked component.
aosp_path=$AOSP_DIR
[[ $aosp_path == /* ]] || aosp_path=$PWD/$aosp_path
while [[ -n $aosp_path && $aosp_path != / ]]; do
    if [[ -L $aosp_path ]]; then
        echo "Source directory must not contain symlink components: $AOSP_DIR" >&2
        exit 1
    fi
    aosp_path=${aosp_path%/*}
done
REPORTS="${PREP_REPORT_DIR:-$BOT_ROOT/reports}"
mkdir -p "$AOSP_DIR" "$REPORTS"
REPORTS="$(cd "$REPORTS" && pwd -P)"
cd "$AOSP_DIR"
ROOT=$PWD
OUT="$ROOT/out/target/product/RMX2185"
# Only the private keys checkout may exist before repo init/sync.
if [[ -n $(find . -mindepth 1 \
    -path './vendor/lineage-priv/keys' -type d -prune -o \
    ! \( -type d \( -path './vendor' -o -path './vendor/lineage-priv' \) \) \
    -print -quit) ]]; then
    echo "Source directory must be empty except vendor/lineage-priv/keys: $AOSP_DIR" >&2
    exit 1
fi
[[ -d vendor/lineage-priv/keys ]] || {
    echo 'Check out signing keys into vendor/lineage-priv/keys before building.' >&2; exit 1;
}
# The measured fresh checkout needs about 80 GiB before pruning.
free_kib=$(df -Pk . | awk 'NR==2 {print $4}')
(( free_kib >= 85 * 1024 * 1024 )) || {
    echo 'Need at least 85 GiB free for sync. Use a larger runner/disk.' >&2; exit 1;
}
export GIT_TERMINAL_PROMPT=0
export GIT_AUTHOR_NAME='ROM bot' GIT_AUTHOR_EMAIL='rom-bot@users.noreply.github.com'
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

clone() {
    local url=$1 ref=$2 dest=$3
    git init -q "$dest"
    git -C "$dest" remote add origin "$url"
    git -C "$dest" fetch -q --depth=1 origin "$ref"
    git -C "$dest" checkout -q --detach FETCH_HEAD
    printf '%s %s\n' "$dest" "$(git -C "$dest" rev-parse HEAD)" >> "$REPORTS/extra-revisions.txt"
}

repo init -u https://github.com/LineageOS/android.git -b lineage-18.1 --depth=1 --no-clone-bundle
clone https://github.com/bimuafaq/local_manifests.git 29ce28719d7c7bc2dd29008e4de49d28772a9341 rom
mkdir -p .repo/local_manifests
cp rom/lineageos-18.1/*.xml .repo/local_manifests/
repo sync -c -j4 --no-clone-bundle --no-tags --optimized-fetch
repo manifest -r -o "$REPORTS/manifest-resolved.xml"
python3 "$BOT_ROOT/scripts/apply-patches.py" rom/lineageos-18.1/patches

rm -rf -- external/chromium-webview vendor/extra
clone https://github.com/LineageOS/android_external_chromium-webview.git master external/chromium-webview
clone https://github.com/bimuafaq/android_vendor_extra.git 685901fe51e76de0042d28411803691a06349eba vendor/extra
# Read the API key from the environment instead of retaining the upstream key.
python3 - <<'PY'
from pathlib import Path
import re
p = Path('vendor/extra/vendorsetup.sh')
p.write_text(re.sub(r'^\s*export BB_API_KEY=.*$',
                    'export BB_API_KEY="${BB_API_KEY:-}"', p.read_text(), flags=re.M))
PY

archive=$(mktemp)
trap 'rm -f -- "$archive"' EXIT
curl -fsSL --retry 3 https://github.com/bimuafaq/android_vendor_extra/releases/download/reclient/reclient.tar.gz -o "$archive"
python3 - "$archive" <<'PY'
from pathlib import Path
import shutil
import sys
import tarfile
root = Path('prebuilts/remoteexecution-client')
for name in ('live', 'latest'):
    shutil.rmtree(root / name, ignore_errors=True)
with tarfile.open(sys.argv[1], 'r:gz') as archive:
    archive.extractall(root, filter='data')
PY
rm -f -- "$archive"
trap - EXIT

cp "$BOT_ROOT/scripts/resign-ota.sh" .
chmod +x resign-ota.sh
python3 "$BOT_ROOT/scripts/prune-source.py" --apply --root "$ROOT" --report "$REPORTS/prune.json"
# CI saves disk; local builds keep Git metadata by default.
if [[ ${REMOVE_REPO_METADATA:-0} == 1 ]]; then
    test -s "$REPORTS/manifest-resolved.xml"
    rm -rf -- .repo
fi
df -h .

# Android envsetup is not nounset-safe; isolate it from the preparation shell.
bash -c '
    set -e
    cd -- "$1"
    source build/envsetup.sh
    breakfast RMX2185 user
    m target-files-package otatools -j4
' -- "$ROOT" 2>&1 | tee "build-target-files-$(date +%Y%m%d-%H%M%S).log"

# A failed build or validation must retain partial build state and skip signing.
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
rm -rf -- "$OUT/symbols" "$ROOT/out/soong/.intermediates"
sha256sum -c "${inputs[0]}.sha256"
df -h .
./resign-ota.sh
