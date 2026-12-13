#!/usr/bin/env bash
set -e

do_sync() {  
    git config --global user.name user
    git config --global user.email user@aosp.com
    git config --global color.ui false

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

TG_MSG_ID=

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
        tg_update "Build $(hostname) $(date +%H:%M:%S) ($(( ($(date +%s) - start) / 60 ))m)
CPU: $cpu
RAM: $ram
Disk: $disk
Ninja: ${prog:-no progress yet}"
        sleep "${MONITOR_INTERVAL:-60}"
    done
}

do_build() {
    local stamp log zip signed ota build_pid mon_pid status

    TG_TOKEN=${TG_TOKEN:-}
    TG_CHAT=${TG_CHAT:-}
    TG_MSG_ID=
    stamp=$(date +%Y%m%d-%H%M%S)
    log="build-target-files-$stamp.log"

    source build/envsetup.sh
    breakfast RMX2185 user

    m target-files-package otatools -j4 > >(tee "$log") 2>&1 &
    build_pid=$!
    monitor "$build_pid" "$log" &
    mon_pid=$!
    wait "$build_pid"
    status=$?
    kill "$mon_pid" 2>/dev/null
    wait "$mon_pid" 2>/dev/null
    tg_update "Build selesai: status $status ($(date +%H:%M:%S))"
    [ "$status" -eq 0 ] || { echo "Build gagal, cek $log" >&2; return "$status"; }

    set -- "$OUT"/obj/PACKAGING/target_files_intermediates/*-target_files-*.zip
    [ $# -eq 1 ] && [ -f "$1" ] || { echo 'Expected one target-files ZIP.' >&2; return 1; }
    zip=$1

    unzip -tq "$zip"
    for f in META/misc_info.txt META/apkcerts.txt IMAGES/system.img IMAGES/boot.img IMAGES/recovery.img; do
        unzip -Z1 "$zip" "$f" >/dev/null
    done

    sha256sum "$zip" > "$zip.sha256"
    sha256sum -c "$zip.sha256"
    df -h .

    export PATH="$PWD/out/host/linux-x86/bin:$PATH"
    signed="$OUT/signed-target_files.zip"
    ota="$OUT/lineage-18.1-$(date +%Y%m%d)-UNOFFICIAL-RMX2185-signed.zip"

    sign_target_files_apks -o -d vendor/lineage-priv/keys "$zip" "$signed"
    ota_from_target_files -k vendor/lineage-priv/keys/releasekey "$signed" "$ota"

    unzip -tq "$ota"
    unzip -Z1 "$ota" META-INF/com/android/metadata >/dev/null
    (cd "$OUT" && sha256sum "${ota##*/}") > "$ota.sha256"
    tg_update "OTA siap: ${ota##*/}"
    echo "Selesai: $ota"
}

do_upload() {
    cd out/target/product/RMX2185
    printf '%s' "$TG_CONF" | base64 --decode > config.zip
    python3 -m pip install gdown telegram-upload telethon hachoir cryptg click
    mkdir -p ~/.config && unzip -oq config.zip -d ~/.config
    telegram-upload --to "$TG_CHAT_ID" lineage-*-RMX2185-signed.zip lineage-*-RMX2185-signed.zip.sha256
}

case "${1:-}" in
    sync) do_sync ;;
    build) do_build ;;
    upload) do_upload ;;
    *)
        echo "Usage: $0 {sync|build|signed|upload}" >&2
        exit 2
        ;;
esac
