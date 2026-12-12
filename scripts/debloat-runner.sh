#!/usr/bin/env bash
# DESTRUCTIVE. Only a disposable GitHub-hosted Ubuntu runner is supported.
set -euo pipefail
DRY_RUN=0
case "${1:-}" in
    '') ;;
    --dry-run) DRY_RUN=1 ;;
    *) echo 'Usage: debloat-runner.sh [--dry-run]' >&2; exit 2;;
esac
if [[ ${GITHUB_ACTIONS:-} != true || ${RUNNER_ENVIRONMENT:-} != github-hosted ]]; then
    echo 'Refusing cleanup outside a disposable GitHub-hosted runner.' >&2
    exit 1
fi
printf '\nDisk before cleanup:\n'
df -h /
# Do not remove runner internals, Node, SSH, Tailscale, Python system or Docker.
paths=(
    /usr/local/lib/android/sdk
    /usr/local/share/chromium /usr/local/share/vcpkg
    /usr/local/share/chromedriver-linux64 /usr/local/share/edge_driver
    /usr/local/share/gecko_driver
    /usr/local/.ghcup /usr/local/julia /usr/local/aws-cli
    /usr/local/aws-sam-cli /usr/local/sqlpackage
    /usr/share/dotnet /usr/share/swift /usr/share/miniconda /usr/share/sbt
    /usr/lib/google-cloud-sdk /usr/lib/heroku /usr/lib/firefox /usr/lib/mono
    /usr/lib/llvm-16 /usr/lib/llvm-17 /usr/lib/llvm-18
    /opt/az /opt/google /opt/microsoft
    /opt/hostedtoolcache/CodeQL /opt/hostedtoolcache/PyPy
    /opt/hostedtoolcache/Ruby /opt/hostedtoolcache/Python /opt/hostedtoolcache/go
    /opt/pipx/venvs/ansible-core
    /opt/actionarchivecache
)
# Standalone binaries removed in the manual experiment; skip package-owned files.
for name in minikube bicep pulumi pulumi-language-yaml pulumi-language-dotnet \
    pulumi-language-go pulumi-language-python pulumi-language-nodejs \
    pulumi-language-pcl packer stack azcopy helm; do
    path="/usr/local/bin/$name"
    if [[ -f "$path" && ! -L "$path" ]] && ! dpkg-query -S "$path" >/dev/null 2>&1; then
        paths+=("$path")
    fi
done
if (( DRY_RUN )); then
    printf 'Would remove: %s\n' "${paths[@]}"
    echo 'Would purge installed JDK 8/21/25 and clean APT cache (no autoremove).'
    exit 0
fi
sudo rm -rf -- "${paths[@]}"
# Unlink only launchers pointing into the deleted payloads, not arbitrary broken links.
sudo python3 - <<'PY'
from pathlib import Path
prefixes = (
    '/usr/local/lib/android/sdk/', '/usr/local/share/chromium/',
    '/usr/local/share/vcpkg/', '/usr/local/share/chromedriver-linux64/',
    '/usr/local/share/edge_driver/', '/usr/local/share/gecko_driver/',
    '/opt/hostedtoolcache/Python/', '/opt/hostedtoolcache/go/',
    '/opt/pipx/venvs/ansible-core/',
)
for directory in ('/usr/bin', '/usr/local/bin', '/opt/pipx_bin'):
    if not Path(directory).is_dir():
        continue
    for path in Path(directory).iterdir():
        if path.is_symlink() and str(path.resolve()).startswith(prefixes):
            print('Unlink:', path)
            path.unlink()
PY
# Hosted images are disposable; package database may still list removed tooling.
# Keep JDK 11/17 (and all package-managed system build libraries).
packages=()
for package in temurin-8-jdk temurin-21-jdk temurin-25-jdk; do
    if dpkg-query -W -f='${db:Status-Abbrev}' "$package" 2>/dev/null | grep -q '^ii'; then
        packages+=("$package")
    fi
done
if (( ${#packages[@]} )); then
    sudo env DEBIAN_FRONTEND=noninteractive apt-get purge -y "${packages[@]}"
fi
# Deliberately no blanket autoremove: runner image dependencies can change.
sudo apt-get clean
printf '\nDisk after cleanup:\n'
df -h /
