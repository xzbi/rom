#!/usr/bin/env bash
# target-files + otatools -> validate -> free disk -> signed OTA.
# Cleanup sacrifices incremental compilation. RBE belongs to vendorsetup.sh.
set -eo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
ROOT=$PWD
JOBS=${JOBS:-2}
TIMEOUT=${TIMEOUT:-5h}
LUNCH_TARGET=${LUNCH_TARGET:-lineage_RMX2185-user}
OUT="$ROOT/out/target/product/RMX2185"
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || { echo 'Invalid JOBS' >&2; exit 2; }
case "$LUNCH_TARGET" in
    lineage_RMX2185-user|lineage_RMX2185-userdebug|lineage_RMX2185-eng) ;;
    *) echo 'Only RMX2185 is supported.' >&2; exit 2;;
esac
[[ ! -e "$OUT/signed-target_files.zip" ]] || {
    echo 'Move previous signing outputs before rebuilding.' >&2; exit 1;
}
printf 'Target: %s | Jobs: %s | Timeout: %s\n' "$LUNCH_TARGET" "$JOBS" "$TIMEOUT"
# Expand positional parameters inside the child shell, not the parent.
# shellcheck disable=SC2016
timeout --signal=TERM --kill-after=2m "$TIMEOUT" bash -c '
    set -e
    cd -- "$1"
    source build/envsetup.sh
    lunch "$2"
    m target-files-package otatools -j"$3"
' -- "$ROOT" "$LUNCH_TARGET" "$JOBS" 2>&1 | tee "build-target-files-$(date +%Y%m%d-%H%M%S).log"

# Any failed build or validation stops here: do not delete partial build state.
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
