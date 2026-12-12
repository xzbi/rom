#!/usr/bin/env bash
# Standalone signing after otatools have been built. No mka/make/Soong.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
export OUT="$ROOT/out/target/product/RMX2185"
HOST="$ROOT/out/host/linux-x86"
KEYS="$ROOT/vendor/lineage-priv/keys"
export JAVA_HOME="$ROOT/prebuilts/jdk/jdk11/linux-x86"
export PATH="$JAVA_HOME/bin:$HOST/bin:$PATH"
export TMPDIR="$ROOT/out/signing-tmp"
mkdir -p "$TMPDIR"

SIGNED_TARGET="$OUT/signed-target_files.zip"
SIGNED_OTA="$OUT/lineage-18.1-$(date +%Y%m%d)-UNOFFICIAL-RMX2185-signed.zip"
LOG="$ROOT/resign-ota-$(date +%Y%m%d-%H%M%S).log"

shopt -s nullglob
inputs=("$OUT"/obj/PACKAGING/target_files_intermediates/*-target_files-*.zip)
if (( ${#inputs[@]} != 1 )); then
    echo "Harus ada tepat satu input target-files ZIP; ditemukan ${#inputs[@]}." >&2
    exit 1
fi
for tool in sign_target_files_apks ota_from_target_files; do
    if [[ ! -x "$HOST/bin/$tool" ]]; then
        echo "Tool belum tersedia: $HOST/bin/$tool" >&2
        exit 1
    fi
done
for key in releasekey platform shared media; do
    for ext in pk8 x509.pem; do
        if [[ ! -s "$KEYS/$key.$ext" ]]; then
            echo "Key tidak ditemukan: $KEYS/$key.$ext" >&2
            exit 1
        fi
    done
done
for output in "$SIGNED_TARGET" "$SIGNED_OTA"; do
    if [[ -e "$output" ]]; then
        echo "Output sudah ada: $output" >&2
        echo "Pindahkan output tersebut sebelum menjalankan ulang." >&2
        exit 1
    fi
done

printf 'Input : %s\nTarget: %s\nOTA   : %s\nLog   : %s\n' \
    "${inputs[0]}" "$SIGNED_TARGET" "$SIGNED_OTA" "$LOG"
if [[ "$KEYS/releasekey.pk8" -ef "$KEYS/testkey.pk8" ]]; then
    echo "Catatan: releasekey saat ini menunjuk key yang sama dengan testkey."
fi

{
    sign_target_files_apks -o -d "$KEYS" \
        "${inputs[0]}" "$SIGNED_TARGET"
    ota_from_target_files --path "$HOST" -k "$KEYS/releasekey" \
        "$SIGNED_TARGET" "$SIGNED_OTA"
    python3 - "$SIGNED_OTA" <<'PY'
import sys
import zipfile
with zipfile.ZipFile(sys.argv[1]) as archive:
    bad = archive.testzip()
    if bad:
        raise SystemExit('CRC gagal: ' + bad)
    if 'META-INF/com/android/metadata' not in archive.namelist():
        raise SystemExit('Metadata OTA tidak ditemukan')
print('CRC ZIP dan keberadaan metadata OTA: OK (bukan verifikasi signature).')
PY
    (cd "$OUT" && sha256sum "$(basename "$SIGNED_OTA")") > "$SIGNED_OTA.sha256"
    echo "Selesai: $SIGNED_OTA"
} 2>&1 | tee "$LOG"
