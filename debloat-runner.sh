#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob

DRY_RUN=0
case "${1:-}" in
  '') ;;
  --dry-run) DRY_RUN=1 ;;
  *) echo 'Usage: debloat-runner.sh [--dry-run]' >&2; exit 2 ;;
esac

paths=(
  /usr/local/lib/android/sdk
  /usr/local/share/chromium
  /usr/local/share/vcpkg
  /usr/local/share/chromedriver-linux64
  /usr/local/share/edge_driver
  /usr/local/share/gecko_driver
  /usr/local/.ghcup
  /usr/local/julia*
  /usr/local/aws-cli
  /usr/local/aws-sam-cli
  /usr/local/sqlpackage
  /usr/local/share/powershell
  /usr/share/az_*
  /usr/share/java/selenium-server.jar
  /home/linuxbrew
  /etc/skel/.rustup
  /etc/skel/.cargo
  /etc/skel/.dotnet
  "$HOME/.rustup"
  "$HOME/.cargo"
  "$HOME/.dotnet"
  /usr/lib/google-cloud-sdk
  /usr/lib/heroku
  /usr/lib/firefox
  /usr/lib/mono
  /usr/lib/llvm-16
  /usr/lib/llvm-17
  /usr/lib/llvm-18
  /opt/az
  /opt/google
  /opt/microsoft
  /opt/hostedtoolcache/CodeQL
  /opt/hostedtoolcache/PyPy
  /opt/hostedtoolcache/Ruby
  /opt/hostedtoolcache/Python
  /opt/hostedtoolcache/go
  /opt/pipx/venvs/ansible-core
)

for name in minikube bicep pulumi pulumi-language-yaml pulumi-language-dotnet \
  pulumi-language-go pulumi-language-python pulumi-language-nodejs \
  pulumi-language-pcl pulumi-language-bun packer stack azcopy helm kind kustomize; do
  path="/usr/local/bin/$name"
  if [[ -f "$path" && ! -L "$path" ]] && ! dpkg-query -S "$path" >/dev/null 2>&1; then
    paths+=("$path")
  fi
done

mapfile -t packages < <(
  dpkg-query -W -f='${binary:Package} ${db:Status-Abbrev}\n' \
    temurin-8-jdk temurin-21-jdk temurin-25-jdk powershell kubectl \
    session-manager-plugin 'mysql-*' 'postgresql-*' 'php*' 'apache2*' \
    'nginx*' 'mecab*' 'gfortran*' 'libgfortran-*-dev' 2>/dev/null |
    awk '$2 == "ii" { print $1 }'
)

echo 'Disk before cleanup:'
df -h /

if (( DRY_RUN )); then
  printf 'Would remove: %s\n' "${paths[@]}"
  (( ${#packages[@]} )) && printf 'Would purge: %s\n' "${packages[@]}"
  echo 'Would clean APT cache and prune unused Docker images.'
  exit 0
fi

sudo rm -rf -- "${paths[@]}"
sudo find /usr/bin /usr/local/bin /opt/pipx_bin -maxdepth 1 -xtype l -delete 2>/dev/null || true

if (( ${#packages[@]} )); then
  sudo env DEBIAN_FRONTEND=noninteractive apt-get purge -y "${packages[@]}"
fi

sudo apt-get clean
command -v docker >/dev/null && docker image prune --all --force || true

echo 'Disk after cleanup:'
df -h /
