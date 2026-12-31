#!/usr/bin/env bash
set -e

TREE=~/bi/aosp
CCACHE_DIR_HOST=~/.ccache

do_sync() {
    mkdir -p "$TREE" && cd "$TREE"
    if [ ! -d .repo ]; then
        repo init -u https://github.com/LineageOS/android.git -b lineage-15.1 \
            --groups=all,-notdefault,-darwin,-mips --depth=1
        git clone --depth=1 -b 8.1.0 https://github.com/remote-android/local_manifests \
            .repo/local_manifests
        # LineageOS 15.1 manifest has no mips prebuilts and ships its own
        # chromium-webview, so these redroid local_manifests entries conflict.
        sed -i '/mips64el-linux-android-4.9/d' .repo/local_manifests/redroid.xml
        rm -f .repo/local_manifests/webview.xml
    fi
    repo sync -c -j4 --no-clone-bundle --no-tags --optimized-fetch
    # LineageOS chromium-webview prebuilts are Git LFS files; without this
    # the build fails signing a 134-byte LFS pointer as webview.apk.
    (cd external/chromium-webview/prebuilt/arm64 && git lfs pull)
}

do_patches() {
    cd "$TREE"
    if [ ! -d ~/redroid-patches ]; then
        git clone --depth=1 https://github.com/1mnt/redroid-patches ~/redroid-patches
    fi
    # apply-patch.sh cannot detect the AOSP tag from the LineageOS manifest,
    # so pass it explicitly. One hunk (cpuset in system/core/rootdir/init.rc)
    # may reject against the LineageOS fork; fix it by hand if *.rej appears.
    ~/redroid-patches/apply-patch.sh "$TREE" android-8.1.0_r81 || true
    find . -name '*.rej' -print
    # Disk is the bottleneck (145G runner): out/ alone reached 92G and the
    # first full build died at 85% with ENOSPC. Drop .repo (~12G) before
    # building; project checkouts stay. Never prune prebuilts/ or out/host
    # mid-build: soong needs them and ninja cascades into a rebuild.
    rm -rf "$TREE/.repo"
    df -h /
}

do_builder() {
    if [ ! -d ~/redroid-doc ]; then
        git clone --depth=1 https://github.com/remote-android/redroid-doc ~/redroid-doc
    fi
    cd ~/redroid-doc/android-builder-docker
    docker build \
        --build-arg userid="$(id -u)" \
        --build-arg groupid="$(id -g)" \
        --build-arg username="$(id -un)" \
        -t redroid-builder .
    # LineageOS needs a few extra host tools on top of the redroid builder.
    printf 'FROM redroid-builder\nRUN apt-get update && apt-get install -y imagemagick pngcrush lzop\n' \
        | docker build -t redroid-builder-los -
}

do_build() {
    mkdir -p "$CCACHE_DIR_HOST"
    docker run --rm \
        -v "$TREE":/src \
        -v "$CCACHE_DIR_HOST":/ccache \
        --entrypoint /bin/bash redroid-builder-los -c '
            cd /src
            export USE_CCACHE=1
            export CCACHE_DIR=/ccache
            export CCACHE_MAXSIZE=8G
            export CCACHE_COMPRESS=1
            export WITHOUT_CHECK_API=true
            export ANDROID_JACK_VM_ARGS="-Dfile.encoding=UTF-8 -XX:+TieredCompilation -Xmx4g"
            prebuilts/misc/linux-x86/ccache/ccache -M 8G || true
            source build/envsetup.sh
            lunch redroid_arm64-userdebug
            m -j4
            prebuilts/misc/linux-x86/ccache/ccache -s || true
        '
}

do_pack() {
    cd "$TREE/out/target/product/redroid_arm64"
    mkdir -p system vendor
    sudo mount system.img system -o ro
    sudo mount vendor.img vendor -o ro
    sudo tar --xattrs -c vendor -C system --exclude='./vendor' . \
        | docker import -c 'ENTRYPOINT ["/init", "androidboot.hardware=redroid"]' - redroid-los15.1
    sudo umount system vendor
    docker save redroid-los15.1 | gzip > ~/redroid-los15.1-arm64.tar.gz
    ls -lh ~/redroid-los15.1-arm64.tar.gz
    sha256sum ~/redroid-los15.1-arm64.tar.gz
}

do_all() {
    do_sync
    do_patches
    do_builder
    do_build
    do_pack
}

do_wait() {
    while true; do
        sleep 300
    done
}

case "${1:-}" in
    sync) do_sync ;;
    patches) do_patches ;;
    builder) do_builder ;;
    build) do_build ;;
    pack) do_pack ;;
    all) do_all ;;
    wait) do_wait ;;
    *)
        echo "Usage: $0 {sync|patches|builder|build|pack|all|wait}" >&2
        exit 2
        ;;
esac
