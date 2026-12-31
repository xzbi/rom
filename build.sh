#!/usr/bin/env bash
set -e

do_sync() {
    mkdir -p ~/bi/aosp && cd ~/bi/aosp
    repo init -u https://github.com/LineageOS/android.git -b lineage-15.1 --groups=all,-notdefault,-darwin,-mips --depth=1
    git clone --depth=1 -b 8.1.0 https://github.com/remote-android/local_manifests .repo/local_manifests
    repo sync -c -j4 --no-clone-bundle --no-tags --optimized-fetch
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
