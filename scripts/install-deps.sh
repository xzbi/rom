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

wget https://archive.ubuntu.com/ubuntu/pool/universe/n/ncurses/libtinfo5_6.3-2_amd64.deb && sudo dpkg -i libtinfo5_6.3-2_amd64.deb && rm -f libtinfo5_6.3-2_amd64.deb
wget https://archive.ubuntu.com/ubuntu/pool/universe/n/ncurses/libncurses5_6.3-2_amd64.deb && sudo dpkg -i libncurses5_6.3-2_amd64.deb && rm -f libncurses5_6.3-2_amd64.deb
curl -fsSL --retry 3 https://storage.googleapis.com/git-repo-downloads/repo -o "$tmp/repo"
sudo install -m 0755 "$tmp/repo" /usr/local/bin/repo
sudo apt-get clean
mkdir -p ~/rom
