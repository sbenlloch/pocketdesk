#!/bin/sh
# Build a single architecture-independent .deb for Ubuntu 20.04, 22.04, 24.04
# and 26.04 (and Debian derivatives with Python >= 3.8 and GTK 3).
#
# Usage: packaging/deb/build.sh [output-directory]   (default: dist/)
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
out=${1:-$root/dist}
version=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$root/pocketdesk/__init__.py")
[ -n "$version" ] || { echo "Cannot read __version__" >&2; exit 1; }
package=pocketdesk
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT

: "${SOURCE_DATE_EPOCH:=$(git -C "$root" log -1 --format=%ct 2>/dev/null || date +%s)}"
export SOURCE_DATE_EPOCH

lib=$stage/usr/lib/$package
doc=$stage/usr/share/doc/$package
install -d "$lib" "$doc" "$stage/usr/bin" "$stage/DEBIAN" \
    "$stage/usr/share/applications" \
    "$stage/usr/share/icons/hicolor/scalable/apps"

install -m 0644 "$root/desktop.py" "$lib/desktop.py"
(cd "$root" && find pocketdesk -type f \( -name '*.py' -o -name '*.css' -o -name '*.json' -o -name '*.svg' \) \
    ! -path '*/__pycache__/*') | while read -r file; do
    install -D -m 0644 "$root/$file" "$lib/$file"
done
install -m 0755 "$root/packaging/files/pocketdesk" "$stage/usr/bin/pocketdesk"
install -m 0755 "$root/packaging/files/pocketdesk-setup-sdk" "$stage/usr/bin/pocketdesk-setup-sdk"
install -m 0644 "$root/packaging/files/io.pocketdesk.Pocketdesk.desktop" "$stage/usr/share/applications/"
install -m 0644 "$root/packaging/files/io.pocketdesk.Pocketdesk.svg" "$stage/usr/share/icons/hicolor/scalable/apps/"
install -m 0644 "$root/README.md" "$doc/README.md"
install -m 0644 "$root/LICENSE" "$doc/LICENSE"
install -m 0644 "$root/COMMERCIAL.md" "$doc/COMMERCIAL.md"
install -m 0644 "$root/NOTICE" "$doc/NOTICE"
gzip -9n -c "$root/CHANGELOG.md" > "$doc/changelog.gz"
chmod 0644 "$doc/changelog.gz"
install -m 0644 "$root/packaging/deb/copyright" "$doc/copyright"

for script in postinst postrm; do
    install -m 0755 "$root/packaging/deb/$script" "$stage/DEBIAN/$script"
done
size=$(du -sk --exclude=DEBIAN "$stage" | cut -f1)
sed -e "s/@VERSION@/$version/" -e "s/@SIZE@/$size/" \
    "$root/packaging/deb/control.in" > "$stage/DEBIAN/control"
(cd "$stage" && find usr -type f -print0 | sort -z | xargs -0 md5sum) > "$stage/DEBIAN/md5sums"

mkdir -p "$out"
deb=$out/${package}_${version}_all.deb
dpkg-deb --root-owner-group -Zgzip --build "$stage" "$deb" >/dev/null
echo "$deb"
