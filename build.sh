#!/usr/bin/env bash
set -e

tg_update() {
    [ -n "$TG_TOKEN" ] && [ -n "$TG_CHAT" ] || return 0
    if [ -z "$TG_MSG_ID" ]; then
        TG_MSG_ID=$(curl -s -X POST "https://api.telegram.org/bot$TG_TOKEN/sendMessage" \
            --data-urlencode "chat_id=$TG_CHAT" \
            --data-urlencode "text=$1" \
            | grep -o '"message_id":[0-9]*' | head -n1 | cut -d: -f2)
    else
        curl -s -o /dev/null -X POST "https://api.telegram.org/bot$TG_TOKEN/editMessageText" \
            --data-urlencode "chat_id=$TG_CHAT" \
            --data-urlencode "message_id=$TG_MSG_ID" \
            --data-urlencode "text=$1"
    fi
}

monitor() {
    local pid=$1 log=$2 start cpu ram disk prog
    start=$(date +%s)
    while kill -0 "$pid" 2>/dev/null; do
        cpu=$(top -bn1 | awk '/Cpu\(s\)/ {printf "%.0f%%", 100 - $8}')
        ram=$(free -h | awk '/^Mem:/ {print $3 " / " $2}')
        disk=$(df -h "$OUT" | awk 'NR==2 {print $4 " free (" $5 " used)"}')
        prog=$(grep -oE '\[[ 0-9]+% [0-9]+/[0-9]+\]' "$log" | tail -n1)
        tg_update "Build $(date +%H:%M:%S) ($(( ($(date +%s) - start) / 60 ))m)
CPU: $cpu
RAM: $ram
Disk: $disk
Progress: ${prog:-no progress yet}"
        sleep 15
    done
}

do_sync() {  
    repo init -u https://github.com/LineageOS/android.git -b lineage-18.1 --depth=1 --no-clone-bundle
    git clone --depth=1 -b lineage-18.1 https://github.com/bimuafaq/local_manifests .repo/local_manifests

    repo sync -c -j4 --no-clone-bundle --no-tags --optimized-fetch
    .repo/local_manifests/patches/patches_apply.sh

    rm -rf external/chromium-webview vendor/extra
    git clone --depth=1 -b master https://github.com/LineageOS/android_external_chromium-webview external/chromium-webview
    git clone --depth=1 -b master https://github.com/bimuafaq/android_vendor_extra vendor/extra

    mkdir -p prebuilts/remoteexecution-client
    wget -qO- https://github.com/bimuafaq/android_vendor_extra/releases/download/reclient/reclient.tar.gz | tar -xz -C prebuilts/remoteexecution-client/

    python3 prune-source.py --apply --root "$PWD" --report prune.json
    rm -rf .repo
    df -h .
}

resign_ota() {
  mka otatools
  export PATH=$PWD/out/host/linux-x86/bin:$PATH
  sign_target_files_apks -o -d vendor/lineage-priv/keys \
    $OUT/obj/PACKAGING/target_files_intermediates/*-target_files-*.zip \
    $OUT/signed-target_files.zip
  ota_from_target_files -k vendor/lineage-priv/keys/releasekey \
    $OUT/signed-target_files.zip \
    $OUT/lineage-18.1-$(date +%Y%m%d)-UNOFFICIAL-RMX2185-signed.zip
}

do_build() {
    source build/envsetup.sh
    breakfast RMX2185 user
    m target-files-package otatools -j4 && resign_ota
}

do_upload() {
    printf '%s' "$TG_CONF" | base64 --decode > config.zip
    python3 -m pip install gdown telegram-upload telethon hachoir cryptg click
    mkdir -p ~/.config && unzip -oq config.zip -d ~/.config
    telegram-upload --to "$TG_CHAT_ID" lineage-*.zip
}

case "${1:-}" in
    sync) do_sync ;;
    build) do_build ;;
    upload) do_upload ;;
    *)
        echo "Usage: $0 {sync|build|upload}" >&2
        exit 2
        ;;
esac
