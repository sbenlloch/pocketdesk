#!/bin/sh
# Install the built .deb inside a clean Ubuntu container and smoke-test it.
# Usage: packaging/deb/verify-in-container.sh ubuntu:22.04 [deb-directory]
set -eu

image=${1:?usage: verify-in-container.sh IMAGE [DEB_DIR]}
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
dist=${2:-$root/dist}

docker run --rm --name "pocketdesk-verify-$$" -v "$dist:/dist:ro" -e DEBIAN_FRONTEND=noninteractive "$image" sh -ec '
    apt-get update -qq
    apt-get install -y -qq /dist/pocketdesk_*_all.deb >/dev/null
    python3 --version
    dpkg -s pocketdesk | sed -n "/^Status/p;/^Version/p"
    test -x /usr/bin/pocketdesk
    pocketdesk --help | head -1
    HOME=/tmp/home XDG_DATA_HOME=/tmp/home/.local/share pocketdesk --check || true
    python3 -c "import sys; sys.path.insert(0, \"/usr/lib/pocketdesk\"); import pocketdesk.studio as s; assert len(s.PROFILES) == 20, len(s.PROFILES); print(\"profiles\", len(s.PROFILES))"
    HOME=/tmp/home XDG_DATA_HOME=/tmp/home/.local/share pocketdesk --install-menu
    test -f /tmp/home/.local/share/applications/io.pocketdesk.Pocketdesk.desktop
    grep -q "^Exec=pocketdesk" /tmp/home/.local/share/applications/io.pocketdesk.Pocketdesk.desktop
    test -f /usr/share/applications/io.pocketdesk.Pocketdesk.desktop
    test -f /usr/share/doc/pocketdesk/copyright
    sh -n /usr/bin/pocketdesk-setup-sdk
    apt-get remove -y -qq pocketdesk >/dev/null
    test ! -e /usr/lib/pocketdesk
    echo VERIFIED
'
