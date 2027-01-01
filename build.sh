#!/usr/bin/env bash
set -e

do_sync() {
    repo init -u https://github.com/LineageOS/android.git -b lineage-18.1 --groups=all,-notdefault,-darwin,-mips --depth=1
    git clone --depth=1 https://github.com/bimuafaq/local_manifests -b lineage-18.1

    git clone --depth=1 -b 11.0.0 https://github.com/remote-android/local_manifests redroid_manifests
    
    repo sync -c -j4 --no-clone-bundle --no-tags --optimized-fetch

    rm -rf external/chromium-webview vendor/extra
    git clone --depth=1 -b master https://github.com/LineageOS/android_external_chromium-webview external/chromium-webview

    git clone --depth=1 -b master https://github.com/bimuafaq/android_vendor_extra vendor/extra

    mkdir -p prebuilts/remoteexecution-client
    wget -qO- https://github.com/bimuafaq/android_vendor_extra/releases/download/reclient/reclient.tar.gz | tar -xz -C prebuilts/remoteexecution-client/

    python3 ~/work/rom/rom/prune-source.py --apply --root "$PWD" --report prune.json

    rm -rf .repo
    df -h .
}

do_build() {
    cd "$TREE"
    source build/envsetup.sh
    lunch redroid_arm64-userdebug
    m -j4
}

do_pack() {
    cd "$TREE/out/target/product/redroid_arm64"
    mkdir -p system vendor
    sudo mount system.img system -o ro
    sudo mount vendor.img vendor -o ro
    sudo tar --xattrs -c vendor -C system --exclude='./vendor' . | docker import -c 'ENTRYPOINT ["/init", "androidboot.hardware=redroid"]' - redroid-los18.1
    sudo umount system vendor
    docker save redroid-los18.1 | gzip > ~/redroid-los18.1-arm64.tar.gz
    ls -lh ~/redroid-los18.1-arm64.tar.gz
    sha256sum ~/redroid-los18.1-arm64.tar.gz
}

do_wait() {
    while true; do
        sleep 300
    done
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
