#!/usr/bin/env bash
set -e

# LineageOS 18.1 x86_64 emulator build (goldfish/ranchu system image
# for AndroidBox). The emulator local manifest lives in this repo
# (emulator/setup_emulator.xml) and replaces the RMX2185 one from
# bimuafaq/local_manifests during sync; the patches still come from
# that repo. No RMX2185 device/vendor/kernel trees are synced.
#
# Optional Telegram progress reports. Only two env vars are needed:
#   TG_TOKEN    bot token from @BotFather
#   TG_CHAT_ID  chat id to report to
# Without them every tg_* call below is a no-op.

TG_MSG_ID=""

tg_send() {
    [ -n "$TG_TOKEN" ] && [ -n "$TG_CHAT_ID" ] || return 0
    TG_MSG_ID=$(curl -s -X POST "https://api.telegram.org/bot$TG_TOKEN/sendMessage" \
        -d "chat_id=$TG_CHAT_ID" --data-urlencode "text=$1" |
        python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["message_id"])' 2>/dev/null || true)
}

tg_edit() {
    [ -n "$TG_TOKEN" ] && [ -n "$TG_CHAT_ID" ] && [ -n "$TG_MSG_ID" ] || return 0
    curl -s -X POST "https://api.telegram.org/bot$TG_TOKEN/editMessageText" \
        -d "chat_id=$TG_CHAT_ID" -d "message_id=$TG_MSG_ID" \
        --data-urlencode "text=$1" >/dev/null || true
}

tg_send_file() {
    [ -n "$TG_TOKEN" ] && [ -n "$TG_CHAT_ID" ] && [ -f "$1" ] || return 0
    curl -s -X POST "https://api.telegram.org/bot$TG_TOKEN/sendDocument" \
        -F "chat_id=$TG_CHAT_ID" -F "document=@$1" \
        -F "caption=$2" >/dev/null || true
}

# One line of runner stats: CPU load, RAM used/total, disk free.
tg_stats() {
    awk '/^MemTotal:/ { total = $2 } /^MemAvailable:/ { avail = $2 }
         END { printf "RAM %.1f/%.1f GB", (total - avail) / 1048576, total / 1048576 }' /proc/meminfo
    printf ' | CPU load %s/%s cores' "$(cut -d' ' -f1 /proc/loadavg)" "$(nproc)"
    df -h / | awk 'NR == 2 { printf " | Disk free %s of %s", $4, $2 }'
}

# Run a command with its output going to build.log, and every 15
# seconds edit the Telegram message with the last log line, so the
# Ninja progress ([done/total] percent) is visible from the phone.
run_logged() {
    local label="$1"; shift
    echo "==> $label: $*" | tee -a build.log
    "$@" >>build.log 2>&1 &
    local pid=$! last="" line percent waited=0
    while kill -0 "$pid" 2>/dev/null; do
        sleep 1
        waited=$((waited + 1))
        [ "$waited" -lt 15 ] && continue
        waited=0
        line=$(tail -n 1 build.log | cut -c1-300)
        [ "$line" = "$last" ] && continue
        last="$line"
        percent=$(echo "$line" | sed -n 's/.*\[\([0-9]*\)\/\([0-9]*\)\].*/\1 \2/p' |
            awk '{ if ($2 > 0) printf " (%.1f%%)", $1 * 100 / $2 }')
        tg_edit "Building emulator image: $label$percent
$line
$(tg_stats)"
    done
    wait "$pid"
}

do_sync() {
    repo init -u https://github.com/LineageOS/android.git -b lineage-18.1 --groups=all,-notdefault,-darwin,-mips --depth=1
    git clone --depth=1 -b lineage-18.1 https://github.com/bimuafaq/local_manifests .repo/local_manifests

    # Swap the RMX2185 manifest for the emulator one from this repo.
    # Repo merges every local manifest, so setup_device.xml must go.
    rm -f .repo/local_manifests/setup_device.xml
    cp setup_emulator.xml .repo/local_manifests/setup_emulator.xml

    repo sync -c -j4 --no-clone-bundle --no-tags --optimized-fetch
    .repo/local_manifests/patches/patches_apply.sh

    # Light Chromium WebView, same as the RMX2185 build. The upstream
    # latest webview is heavy, so it is intentionally not used.
    rm -rf external/chromium-webview vendor/extra
    git clone --depth=1 -b master https://github.com/LineageOS/android_external_chromium-webview external/chromium-webview
    git clone --depth=1 -b master https://github.com/bimuafaq/android_vendor_extra vendor/extra

    mkdir -p prebuilts/remoteexecution-client
    wget -qO- https://github.com/bimuafaq/android_vendor_extra/releases/download/reclient/reclient.tar.gz | tar -xz -C prebuilts/remoteexecution-client/

    python3 prune-source.py --apply --root "$PWD" --report prune.json

    # Drop source trees the x86_64 emulator target never builds.
    # The first emulator build ran out of disk at 99% while packaging
    # system.img, so every gigabyte here matters. Patches have already
    # been applied above, and none of these trees are in the
    # lineage_x86_64 product chain.
    # Note: device/generic/* must stay, and only prebuilt payloads
    # for other arches are dropped here.
    rm -rf prebuilts/qemu-kernel/arm prebuilts/qemu-kernel/arm64 \
        prebuilts/qemu-kernel/x86 \
        external/chromium-webview/prebuilt/arm \
        external/chromium-webview/prebuilt/arm64 \
        external/chromium-webview/prebuilt/x86

    # lineage_x86_64 lists bios.bin and vgabios-cirrus.bin in
    # PRODUCT_HOST_PACKAGES (build/make/target/board/generic_x86_64),
    # but their module definitions live in external/qemu, which this
    # tree does not have, and the BIOS files live in
    # prebuilts/android-emulator, which the manifest prunes. Without
    # the modules Soong analysis fails before compiling anything.
    # AndroidBox provides the real emulator and BIOS on the host, so
    # stub host modules are enough here.
    mkdir -p prebuilts/android-emulator
    touch prebuilts/android-emulator/bios.bin \
        prebuilts/android-emulator/vgabios-cirrus.bin
    cat >prebuilts/android-emulator/Android.bp <<'EOF'
prebuilt_etc_host {
    name: "bios.bin",
    src: "bios.bin",
}

prebuilt_etc_host {
    name: "vgabios-cirrus.bin",
    src: "vgabios-cirrus.bin",
}
EOF

    rm -rf .repo
    df -h .
}

do_build() {
    # Persist the RBE key into vendorsetup.sh so a later SSH rescue
    # session, which does not inherit the CI step env, still builds
    # with RBE. The runner is ephemeral, so the key dies with it.
    if [ -n "$BB_API_KEY" ] && ! grep -q '^export BB_API_KEY=' vendor/extra/vendorsetup.sh; then
        sed -i "1i export BB_API_KEY='$BB_API_KEY'" vendor/extra/vendorsetup.sh
    fi
    source build/envsetup.sh
    breakfast x86_64 userdebug
    : >build.log
    tg_send "Building emulator image: starting mka"
    if run_logged "mka" mka -j4 && run_logged "sdk_addon" mka sdk_addon -j4; then
        ls -lh out/host/linux-x86/sdk_addon/*-img.zip | tee -a build.log
        tg_edit "Building emulator image: done
$(ls -lh out/host/linux-x86/sdk_addon/*-img.zip)"
        tg_send_file build.log "Full build.log"
    else
        tg_edit "Building emulator image: FAILED
$(tail -n 5 build.log | cut -c1-300)"
        if [ -f out/error.log ]; then
            tg_send_file out/error.log "out/error.log"
        else
            tail -n 200 build.log >build-tail.log
            tg_send_file build-tail.log "Last 200 lines of build.log"
        fi
        return 1
    fi
}

case "${1:-}" in
    sync) do_sync ;;
    build) do_build ;;
    *)
        echo "Usage: $0 {sync|build}" >&2
        exit 2
        ;;
esac
