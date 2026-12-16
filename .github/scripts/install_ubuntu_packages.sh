#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=/etc/os-release
. /etc/os-release
archive=https://archive.ubuntu.com/ubuntu
security=https://security.ubuntu.com/ubuntu

release_available() {
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --connect-timeout 4 --max-time 8 --output /dev/null "$1/dists/$2/InRelease"
}

if ! release_available "$archive" "$VERSION_CODENAME" ||
   ! release_available "$security" "$VERSION_CODENAME-security"; then
  # Listed by Launchpad as an official Ubuntu archive mirror. APT still verifies
  # the signed metadata with the runner's existing Ubuntu archive keyring.
  archive=https://mirror.math.princeton.edu/pub/ubuntu
  security=$archive
  echo "Canonical archive unavailable; using the Princeton Ubuntu mirror."
  release_available "$archive" "$VERSION_CODENAME"
  release_available "$security" "$VERSION_CODENAME-security"
fi

use_archive() {
  for source in /etc/apt/apt-mirrors.txt /etc/apt/sources.list /etc/apt/sources.list.d/ubuntu.sources; do
    if [[ -f "$source" ]]; then
      sudo sed -Ei \
        -e "s#https?://(azure\\.)?archive\\.ubuntu\\.com/ubuntu#$1#g" \
        -e "s#https?://security\\.ubuntu\\.com/ubuntu#$2#g" \
        "$source"
    fi
  done
}
use_archive "$archive" "$security"
options=(-o Acquire::Retries=3 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30)
if [[ -n "${APT_ARCHIVE_CACHE:-}" ]]; then
  # Reuse downloaded .deb files restored by actions/cache. APT still checks each
  # one against the signed package index before installing it.
  mkdir -p "$APT_ARCHIVE_CACHE/partial"
  options+=(-o "Dir::Cache::Archives=$APT_ARCHIVE_CACHE")
fi
update_indexes() {
  local attempt
  for attempt in 1 2 3; do
    if sudo apt-get "${options[@]}" -o APT::Update::Error-Mode=any update; then
      return 0
    fi
    echo "Package index download failed (attempt $attempt); retrying."
    sleep $((attempt * 10))
  done
  return 1
}
if ! update_indexes; then
  # The Canonical archive answered the probe but failed to serve every index:
  # retry once from the official mirror instead of failing the whole job.
  mirror=https://mirror.math.princeton.edu/pub/ubuntu
  echo "Package indexes unavailable from $archive; using the Princeton Ubuntu mirror."
  use_archive "$mirror" "$mirror"
  update_indexes
fi
sudo env DEBIAN_FRONTEND=noninteractive apt-get "${options[@]}" install -y "$@"
if [[ -n "${APT_ARCHIVE_CACHE:-}" ]]; then
  sudo rm -rf "$APT_ARCHIVE_CACHE/partial" "$APT_ARCHIVE_CACHE/lock"
  sudo chown -R "$(id -u):$(id -g)" "$APT_ARCHIVE_CACHE"
fi
