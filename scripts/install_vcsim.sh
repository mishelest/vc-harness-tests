#!/usr/bin/env bash
# Download the pinned vcsim binary (the vCenter simulator) and verify its checksum.
#
# Usage:   scripts/install_vcsim.sh            -> installs into ./.tools/vcsim
# Env:     VCSIM_VERSION  override the pinned version (default below)
#          VCSIM_DIR      override the install directory (default ./.tools)
#
# Why a binary and not Docker? It starts in ~100 ms and needs no Docker-in-Docker
# on GitLab runners. Every test starts its own private copy.
set -euo pipefail

# Bump deliberately, never automatically. Verified with pyvmomi 8.0.3:
#   v0.52.0  works
#   v0.53.0+ BROKEN: returns an empty VirtualMachine.runtime.faultToleranceState, which
#            pyVmomi 8.0.3 cannot parse -> every vm.runtime access raises AttributeError.
# Re-test this when you move to the pyvmomi that ships with the VCF SDK.
VCSIM_VERSION="${VCSIM_VERSION:-v0.52.0}"
VCSIM_DIR="${VCSIM_DIR:-$(cd "$(dirname "$0")/.." && pwd)/.tools}"
BASE_URL="https://github.com/vmware/govmomi/releases/download/${VCSIM_VERSION}"

os="$(uname -s)"                                    # Linux / Darwin
arch="$(uname -m)"                                  # x86_64 / arm64 / aarch64
[ "$arch" = "aarch64" ] && arch="arm64"
archive="vcsim_${os}_${arch}.tar.gz"

if [ -x "${VCSIM_DIR}/vcsim" ] && [ "$(cat "${VCSIM_DIR}/vcsim.version" 2>/dev/null)" = "${VCSIM_VERSION}" ]; then
  echo "vcsim ${VCSIM_VERSION} already installed in ${VCSIM_DIR}"
  exit 0
fi

mkdir -p "${VCSIM_DIR}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

echo "Downloading ${archive} (${VCSIM_VERSION})"
curl -sSfL "${BASE_URL}/${archive}" -o "${tmp}/${archive}"
curl -sSfL "${BASE_URL}/checksums.txt" -o "${tmp}/checksums.txt"

echo "Verifying checksum"
expected="$(grep " ${archive}\$" "${tmp}/checksums.txt" | awk '{print $1}')"
if command -v sha256sum >/dev/null 2>&1; then
  actual="$(sha256sum "${tmp}/${archive}" | awk '{print $1}')"
else
  actual="$(shasum -a 256 "${tmp}/${archive}" | awk '{print $1}')"
fi
if [ -z "$expected" ] || [ "$expected" != "$actual" ]; then
  echo "CHECKSUM MISMATCH for ${archive}: expected '${expected}', got '${actual}'" >&2
  exit 1
fi

tar -xzf "${tmp}/${archive}" -C "${VCSIM_DIR}" vcsim
chmod +x "${VCSIM_DIR}/vcsim"
echo "${VCSIM_VERSION}" > "${VCSIM_DIR}/vcsim.version"   # shown in the test report
echo "Installed: ${VCSIM_DIR}/vcsim"
