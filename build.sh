#!/usr/bin/env bash

set -euo pipefail
OUT="$PWD/rom/out/target/product/RMX2185"

do_sync() {  
    git config --global user.name user
    git config --global user.email user@aosp.com
    git config --global color.ui false

    repo init -u https://github.com/LineageOS/android.git -b lineage-18.1 --depth=1 --no-clone-bundle
    git clone --depth=1 https://github.com/bimuafaq/local_manifests .repo/local_manifests
    
    repo sync -c -j4 --no-clone-bundle --no-tags --optimized-fetch
    .repo/local_manifests/patches/patches_apply.sh

    rm -rf external/chromium-webview vendor/extra
    git clone --depth=1 -b master https://github.com/LineageOS/android_external_chromium-webview external/chromium-webview

    git clone --depth=1 -b master https://github.com/bimuafaq/android_vendor_extra vendor/extra

    rm -rf prebuilts/remoteexecution-client/{latest,live}
    wget -qO- https://github.com/bimuafaq/android_vendor_extra/releases/download/reclient/reclient.tar.gz | tar -xz -C prebuilts/remoteexecution-client/
    python3 prune-source.py --apply --root "$PWD" --report prune.json
    rm -rf .repo
    df -h .
}

do_build() {
    source build/envsetup.sh
    breakfast RMX2185 user
    m target-files-package otatools -j4 2>&1 | tee "build-target-files-$(date +%Y%m%d-%H%M%S).log"
   
    shopt -s nullglob
    inputs=("$OUT"/obj/PACKAGING/target_files_intermediates/*-target_files-*.zip)
    (( ${#inputs[@]} == 1 )) || { echo 'Expected one target-files ZIP.' >&2; exit 1; }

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
    rm -rf "$OUT/symbols" "$PWD/out/soong/.intermediates"
    sha256sum -c "${inputs[0]}.sha256"
    df -h .
}

do_signed() {
    export PATH=$PWD/out/host/linux-x86/bin:$PATH
    SIGNED_TARGET="$OUT/signed-target_files.zip"
    SIGNED_OTA="$OUT/lineage-18.1-$(date +%Y%m%d)-UNOFFICIAL-RMX2185-signed.zip"

    sign_target_files_apks -o -d vendor/lineage-priv/keys \
     $OUT/obj/PACKAGING/target_files_intermediates/*-target_files-*.zip \
     $SIGNED_TARGET
    ota_from_target_files -k vendor/lineage-priv/keys/releasekey \
     $OUT/signed-target_files.zip \
     $SIGNED_OTA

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
}

do_upload() 
    cd $OUT
    printf '%s' "$TG_CONF" | base64 --decode > config.zip
    python3 -m pip install gdown telegram-upload telethon hachoir cryptg click
    mkdir -p ~/.config && unzip -oq config.zip -d ~/.config
    telegram-upload --to "$TG_CHAT_ID" lineage-*-RMX2185-signed.zip lineage-*-RMX2185-signed.zip.sha256
}

case "${1:-}" in
    sync) do_sync ;;
    build) do_build ;;
    signed) do_signed ;;
    upload) do_upload ;;
    *)
        echo "Usage: $0 {sync|build|signed|upload}" >&2
        exit 2
        ;;
esac
