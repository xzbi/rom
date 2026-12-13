#!/usr/bin/env bash
 
set -euo pipefail
shopt -s nullglob

DRY_RUN=0
case "${1:-}" in
    '') ;;
    --dry-run) DRY_RUN=1 ;;
    *) echo 'Usage: debloat-runner.sh [--dry-run]' >&2; exit 2;;
esac

printf '\nDisk before cleanup:\n'
df -h /

# Do not remove runner internals, system Python or Docker.
paths=(
    /usr/local/lib/android/sdk
    /usr/local/share/chromium /usr/local/share/vcpkg
    /usr/local/share/chromedriver-linux64 /usr/local/share/edge_driver
    /usr/local/share/gecko_driver
    /usr/local/bin/node /usr/local/include/node /usr/local/lib/node_modules
    /usr/local/n /opt/hostedtoolcache/node
    /usr/local/.ghcup /usr/local/julia* /usr/local/aws-cli
    /usr/local/aws-sam-cli /usr/local/sqlpackage
    /usr/share/dotnet /usr/share/swift /usr/share/miniconda /usr/share/sbt
    /usr/local/share/powershell /usr/share/az_*
    /usr/share/gradle-* /usr/share/kotlinc /usr/share/apache-maven-*
    /usr/share/java/selenium-server.jar /home/linuxbrew
    /etc/skel/.rustup /etc/skel/.cargo /etc/skel/.dotnet
    "$HOME/.rustup" "$HOME/.cargo" "$HOME/.dotnet"
    /usr/local/lib/node_modules/{@bazel,grunt,gulp,lerna,newman,parcel,typescript,webpack,webpack-cli}
    /usr/lib/google-cloud-sdk /usr/lib/heroku /usr/lib/firefox /usr/lib/mono
    /usr/lib/llvm-16 /usr/lib/llvm-17 /usr/lib/llvm-18
    /opt/az /opt/google /opt/microsoft
    /opt/hostedtoolcache/CodeQL /opt/hostedtoolcache/PyPy
    /opt/hostedtoolcache/Ruby /opt/hostedtoolcache/Python /opt/hostedtoolcache/go
    /opt/pipx/venvs/ansible-core
)

# Standalone binaries removed in the manual experiment; skip package-owned files.
for name in minikube bicep pulumi pulumi-language-yaml pulumi-language-dotnet \
    pulumi-language-go pulumi-language-python pulumi-language-nodejs \
    pulumi-language-pcl pulumi-language-bun packer stack azcopy helm kind kustomize; do
    path="/usr/local/bin/$name"
    if [[ -f "$path" && ! -L "$path" ]] && ! dpkg-query -S "$path" >/dev/null 2>&1; then
        paths+=("$path")
    fi
done
packages=()
while read -r package status; do
    if [[ "$status" == ii ]]; then
        packages+=("$package")
    fi
done < <(dpkg-query -W -f='${binary:Package} ${db:Status-Abbrev}\n' \
    temurin-8-jdk temurin-21-jdk temurin-25-jdk powershell kubectl session-manager-plugin \
    'mysql-*' 'postgresql-*' 'php*' 'apache2*' 'nginx*' 'mecab*' \
    'gfortran*' 'libgfortran-*-dev' 2>/dev/null)

if (( DRY_RUN )); then
    printf 'Would remove: %s\n' "${paths[@]}"
    if (( ${#packages[@]} )); then
        printf 'Would purge: %s\n' "${packages[@]}"
    fi
    echo 'Would clean APT cache (no autoremove).'
    echo 'Would prune unused Docker images.'
    exit 0
fi
sudo rm -rf -- "${paths[@]}"

# Unlink only launchers pointing into the deleted payloads, not arbitrary broken links.
sudo python3 - "${paths[@]}" <<'PY'
from pathlib import Path
import sys
prefixes = tuple(str(Path(p).absolute()).rstrip('/') + '/' for p in sys.argv[1:])
for directory in ('/usr/bin', '/usr/local/bin', '/opt/pipx_bin'):
    if not Path(directory).is_dir():
        continue
    for path in Path(directory).iterdir():
        if path.is_symlink() and (str(path.resolve()).rstrip('/') + '/').startswith(prefixes):
            print('Unlink:', path)
            path.unlink()
PY

# Keep JDK 11/17 (and all package-managed system build libraries).
if (( ${#packages[@]} )); then
    sudo env DEBIAN_FRONTEND=noninteractive apt-get purge -y "${packages[@]}"
fi

sudo apt-get clean
if command -v docker >/dev/null 2>&1; then
    docker image prune --all --force || echo 'Docker image prune failed; continuing.' >&2
fi
printf '\nDisk after cleanup:\n'
df -h /
