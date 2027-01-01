#!/usr/bin/env bash
set -e

do_wait() {
    while true; do
        sleep 300
    done
}

do_sync() {  
    repo init -u https://github.com/LineageOS/android.git -b lineage-18.1 --groups=all,-notdefault,-darwin,-mips --depth=1
    git clone --depth=1 -b lineage-18.1 https://github.com/bimuafaq/local_manifests .repo/local_manifests
    mv ../redroid.xml .repo/local_manifests/
    sed -i '/android_packages_apps_Jelly/d' .repo/local_manifests/setup_device.xml

    repo sync -c -j4 --no-clone-bundle --no-tags --optimized-fetch
    .repo/local_manifests/patches/patches_apply.sh
    git clone --depth=1 https://github.com/1mnt/redroid-patches ~/redroid-patches
    ~/redroid-patches/apply-patch.sh "$PWD" android-11.0.0_r48

    rm -rf external/chromium-webview vendor/extra
    git clone --depth=1 -b master https://github.com/LineageOS/android_external_chromium-webview external/chromium-webview
    rm -rf external/chromium-webview/.git
    curl -sL -o external/chromium-webview/prebuilt/arm64/webview.apk https://codeberg.org/AXP-OS/app_aosmium/releases/download/148.0.7778.178/webview64-signed.apk
    curl -sL -o external/chromium-webview/prebuilt/arm/webview.apk https://codeberg.org/AXP-OS/app_aosmium/releases/download/148.0.7778.178/webview32-signed.apk
    sed -i "s/LOCAL_CERTIFICATE := \$(DEFAULT_SYSTEM_DEV_CERTIFICATE)/LOCAL_CERTIFICATE := PRESIGNED/" external/chromium-webview/Android.mk
    git clone --depth=1 -b master https://github.com/bimuafaq/android_vendor_extra vendor/extra
    sed -i '/Aperture/d; /FlorisBoard/d; /Gramophone/d' vendor/extra/product.mk
    sed -i "1i export BB_API_KEY=$BB_API_KEY" vendor/extra/vendorsetup.sh

    mkdir -p prebuilts/remoteexecution-client
    wget -qO- https://github.com/bimuafaq/android_vendor_extra/releases/download/reclient/reclient.tar.gz | tar -xz -C prebuilts/remoteexecution-client/

    python3 cleanup.py --apply --root "$PWD" --report prune.json
    rm -rf device/realme vendor/realme kernel/realme
    rm -rf .repo
    df -h .
}

do_monitor() {
    message_id=$(curl -s "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/sendMessage" -d chat_id="$TELEGRAM_CHAT_ID" -d text="Build starting..." | grep -oE '"message_id":[0-9]+' | grep -oE '[0-9]+')
    while true; do
        sleep 15
        progress=$(grep -oE '\[[ 0-9]+% [0-9]+/[0-9]+\]' ~/build.log 2>/dev/null | tail -1)
        cpu=$(top -bn1 | grep "Cpu(s)" | awk '{print 100-$8}')
        ram=$(free -m | awk 'NR==2{printf "%.1f/%.1fGB", $3/1024, $2/1024}')
        disk=$(df -h / | awk 'NR==2{print $4" free ("$5" used)"}')
        free_gb=$(df -BG / | awk 'NR==2{gsub("G","",$4); print $4}')
        if [ "$free_gb" -lt 8 ]; then
            rm -rf out/soong/.intermediates/external/v8 out/soong/.intermediates/external/conscrypt out/soong/.intermediates/external/llvm out/soong/.intermediates/external/rust out/soong/.intermediates/external/chromium-webview out/reproxy*.log*
        fi
        curl -s -o /dev/null "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/editMessageText" -d chat_id="$TELEGRAM_CHAT_ID" -d message_id="$message_id" -d text="Build $progress | CPU ${cpu}% | RAM $ram | Disk $disk"
    done
}

do_build() {
    ulimit -n 16000
    source build/envsetup.sh
    lunch lineage_redroid_arm64-user
    do_monitor &
    monitor_pid=$!
    m -j4 2>&1 | tee ~/build.log
    kill $monitor_pid
}

do_pack() {
    rm -rf out/soong/.intermediates
    cd out/target/product/redroid_arm64
    mkdir -p system vendor
    sudo mount system.img system -o ro
    sudo mount vendor.img vendor -o ro
    sudo tar --xattrs -c vendor -C system --exclude='./vendor' . | docker import --platform linux/arm64 -c 'ENTRYPOINT ["/init", "androidboot.hardware=redroid"]' - redroid-los18.1
    sudo umount system vendor
    docker save redroid-los18.1 | gzip > ~/redroid-los18.1-arm64.tar.gz
    ls -lh ~/redroid-los18.1-arm64.tar.gz
    sha256sum ~/redroid-los18.1-arm64.tar.gz
}

case "${1:-}" in
    sync) do_sync ;;
    build) do_build ;;
    pack) do_pack ;;
    wait) do_wait ;;
    *)
        echo "Usage: $0 {sync|build|pack|wait}" >&2
        exit 2
        ;;
esac
