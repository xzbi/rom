#!/usr/bin/env bash
set -e

do_sync() {
    repo init -u https://github.com/LineageOS/android.git -b lineage-18.1 --groups=all,-notdefault,-darwin,-mips --depth=1
    git clone --depth=1 -b lineage-18.1 https://github.com/bimuafaq/local_manifests .repo/local_manifests

    repo sync -c -j4 --no-clone-bundle --no-tags --optimized-fetch
    .repo/local_manifests/patches/patches_apply.sh

    rm -rf external/chromium-webview vendor/extra
    git clone --depth=1 -b master https://github.com/LineageOS/android_external_chromium-webview external/chromium-webview

    git clone --depth=1 -b master https://github.com/bimuafaq/android_vendor_extra vendor/extra
    sed -i "1i export BB_API_KEY='$BB_API_KEY'" vendor/extra/vendorsetup.sh

    mkdir -p prebuilts/remoteexecution-client
    wget -qO- https://github.com/bimuafaq/android_vendor_extra/releases/download/reclient/reclient.tar.gz | tar -xz -C prebuilts/remoteexecution-client/

    python3 prune-source.py --apply --root "$PWD" --report prune.json

    # rm -rf .repo
    df -h .
}

do_wait() {
  while true; do
    sleep 300
  done
}

case "${1:-}" in
    sync) do_sync ;;
    wait) do_wait ;;
    *)
        echo "Usage: $0 {sync|wait}" >&2
        exit 2
        ;;
esac
