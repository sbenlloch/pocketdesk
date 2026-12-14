#!/bin/sh
# Remove a per-user install made by packaging/install.sh. Device data is kept.
set -eu
prefix=${PREFIX:-$HOME/.local}
rm -rf "$prefix/lib/pocketdesk"
rm -f "$prefix/bin/pocketdesk" "$prefix/bin/pocketdesk-setup-sdk" \
    "$prefix/share/applications/io.pocketdesk.Pocketdesk.desktop" \
    "$prefix/share/icons/hicolor/scalable/apps/io.pocketdesk.Pocketdesk.svg"
echo "Removed. Your devices remain in \${XDG_DATA_HOME:-\$HOME/.local/share}/pocketdesk/"
