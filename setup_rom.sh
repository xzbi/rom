#!/usr/bin/env bash
# Fresh RMX2185 source preparation. Does not build or sign anything.
set -euo pipefail
BOT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export AOSP_DIR="${AOSP_DIR:-$HOME/bi/aosp}"
REPORTS="${PREP_REPORT_DIR:-$BOT_ROOT/reports}"
SYNC_JOBS=${SYNC_JOBS:-4}
[[ "$SYNC_JOBS" =~ ^[1-9][0-9]*$ ]] || { echo 'Invalid SYNC_JOBS' >&2; exit 2; }
mkdir -p "$AOSP_DIR" "$REPORTS"
REPORTS="$(cd "$REPORTS" && pwd -P)"
cd "$AOSP_DIR"
if [[ -n $(find . -mindepth 1 -maxdepth 1 -print -quit) ]]; then
    echo "Source directory must be empty: $AOSP_DIR" >&2
    exit 1
fi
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
repo sync -c -j"$SYNC_JOBS" --no-clone-bundle --no-tags --optimized-fetch
repo manifest -r -o "$REPORTS/manifest-resolved.xml"
python3 "$BOT_ROOT/scripts/apply-patches.py" rom/lineageos-18.1/patches

rm -rf -- external/chromium-webview vendor/extra
clone https://github.com/LineageOS/android_external_chromium-webview.git master external/chromium-webview
clone https://github.com/bimuafaq/android_vendor_extra.git 685901fe51e76de0042d28411803691a06349eba vendor/extra
# Keep RBE in vendorsetup.sh, but read its API key from GitHub Secret/environment.
python3 - <<'PY'
from pathlib import Path
import re
p = Path('vendor/extra/vendorsetup.sh')
s, count = re.subn(r'^\s*export BB_API_KEY=.*$',
                  'export BB_API_KEY="${BB_API_KEY:-}"', p.read_text(), flags=re.M)
if count != 1:
    raise SystemExit('Unexpected vendorsetup.sh API key assignment')
p.write_text(s)
PY
clone https://github.com/bimuafaq/keys.git HEAD vendor/lineage-priv/keys
printf '\nWARNING: public repository signing keys are for experiments, not production.\n'

archive=$(mktemp)
trap 'rm -f -- "$archive"' EXIT
curl -fsSL --retry 3 https://github.com/bimuafaq/android_vendor_extra/releases/download/reclient/reclient.tar.gz -o "$archive"
printf '304203b8a50c90e18821b71e9f978b0a30e14eef7518ca472854493dbd24f000  %s\n' "$archive" | sha256sum -c -
# Validate paths and types before extracting the verified release archive.
python3 - "$archive" <<'PY'
from pathlib import Path, PurePosixPath
import shutil
import sys
import tarfile
root = Path('prebuilts/remoteexecution-client')
with tarfile.open(sys.argv[1], 'r:gz') as archive:
    members = archive.getmembers()
    for m in members:
        p = PurePosixPath(m.name)
        if (p.is_absolute() or '..' in p.parts or not p.parts
                or p.parts[0] not in ('live', 'latest')
                or not (m.isfile() or m.isdir())):
            raise SystemExit('Unsafe reclient archive')
    if not {'live/rewrapper', 'latest/rewrapper'}.issubset(m.name for m in members):
        raise SystemExit('Incomplete reclient archive')
    for name in ('live', 'latest'):
        shutil.rmtree(root / name, ignore_errors=True)
    archive.extractall(root, members=members, filter='data')
PY
cp "$BOT_ROOT/scripts/build.sh" "$BOT_ROOT/scripts/resign-ota.sh" .
chmod +x build.sh resign-ota.sh
python3 "$BOT_ROOT/scripts/prune-source.py" --apply --root "$PWD" --report "$REPORTS/prune.json"
# Build workflow saves space; manual source prep can keep Git by leaving this 0.
if [[ ${REMOVE_REPO_METADATA:-0} == 1 ]]; then
    test -s "$REPORTS/manifest-resolved.xml"
    rm -rf -- .repo
fi
printf '\nSource ready: %s (no build started)\n' "$PWD"
df -h .
