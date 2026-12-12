#!/usr/bin/env bash
# Ubuntu 24.04 amd64; Android 11 ships its own JDK/compiler prebuilts.
set -euo pipefail
if [[ $(uname -m) != x86_64 ]]; then
    echo 'Only x86_64 runners are supported.' >&2
    exit 1
fi
sudo apt-get update -qq
sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    bc bison build-essential ca-certificates ccache curl erofs-utils flex \
    g++-multilib gcc-multilib git git-lfs gnupg gperf imagemagick kmod \
    protobuf-compiler python3 python-is-python3 python3-protobuf \
    lib32readline-dev lib32z1-dev libdw-dev libelf-dev libgnutls28-dev \
    libsdl1.2-dev libssl-dev libxml2 libxml2-utils lz4 lzop pngcrush \
    rsync schedtool squashfs-tools unzip wget xsltproc xxd zip zlib1g-dev

# Android 11 prebuilts need libtinfo.so.5 / libncurses.so.5 on Noble.
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
base=https://archive.ubuntu.com/ubuntu/pool/universe/n/ncurses
curl -fsSL --retry 3 "$base/libtinfo5_6.3-2_amd64.deb" -o "$tmp/libtinfo5.deb"
curl -fsSL --retry 3 "$base/libncurses5_6.3-2_amd64.deb" -o "$tmp/libncurses5.deb"
(
    cd "$tmp"
    printf '%s\n' \
        'd2597b5aec92a930cf549e1b429ad892595813e72ec7814685ea146a9fb715e5  libtinfo5.deb' \
        'd9b8efb37a056e01c46d93c7ef6977aa04ad2586978137d9a3954c15ad5d14c3  libncurses5.deb' \
        | sha256sum -c -
)
sudo dpkg -i "$tmp/libtinfo5.deb" "$tmp/libncurses5.deb"
curl -fsSL --retry 3 https://storage.googleapis.com/git-repo-downloads/repo -o "$tmp/repo"
sudo install -m 0755 "$tmp/repo" /usr/local/bin/repo
sudo apt-get clean
mkdir -p aosp
