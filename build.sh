#!/usr/bin/env bash
set -e

# LineageOS 18.1 x86_64 emulator build (goldfish/ranchu system image
# for AndroidBox). The emulator local manifest lives in this repo
# (emulator/setup_emulator.xml) and replaces the RMX2185 one from
# bimuafaq/local_manifests during sync; the patches still come from
# that repo. No RMX2185 device/vendor/kernel trees are synced.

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
    rm -rf .repo
    df -h .
}

do_build() {
    source build/envsetup.sh
    breakfast x86_64 userdebug
    mka -j4
    mka sdk_addon -j4
    ls -lh out/host/linux-x86/sdk_addon/*-img.zip
}

case "${1:-}" in
    sync) do_sync ;;
    build) do_build ;;
    *)
        echo "Usage: $0 {sync|build}" >&2
        exit 2
        ;;
esac
