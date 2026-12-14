#!/bin/sh
# Per-user install from a source checkout. No root needed.
# Installs into ~/.local (override with PREFIX=...). Device data is untouched.
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
prefix=${PREFIX:-$HOME/.local}
lib=$prefix/lib/pocketdesk
python_bin=${PYTHON:-/usr/bin/python3}

"$python_bin" - <<'PY' || {
import gi
gi.require_version("Gtk", "3.0")
import cairo  # noqa: F401
PY
    echo "Missing GTK 3 bindings. Run:" >&2
    echo "  sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 ffmpeg" >&2
    exit 1
}

rm -rf "$lib"
mkdir -p "$lib" "$prefix/bin" "$prefix/share/applications" \
    "$prefix/share/icons/hicolor/scalable/apps"
cp -R "$root/pocketdesk" "$root/desktop.py" "$lib/"
find "$lib" -name __pycache__ -prune -exec rm -rf {} +

cat > "$prefix/bin/pocketdesk" <<WRAP
#!/bin/sh
exec "$python_bin" "$lib/desktop.py" "\$@"
WRAP
chmod 0755 "$prefix/bin/pocketdesk"
install -m 0755 "$root/packaging/files/pocketdesk-setup-sdk" "$prefix/bin/"
install -m 0644 "$root/packaging/files/io.pocketdesk.Pocketdesk.svg" \
    "$prefix/share/icons/hicolor/scalable/apps/"
sed "s|^Exec=.*|Exec=$prefix/bin/pocketdesk|" \
    "$root/packaging/files/io.pocketdesk.Pocketdesk.desktop" \
    > "$prefix/share/applications/io.pocketdesk.Pocketdesk.desktop"

echo "Installed to $prefix"
case ":$PATH:" in
    *":$prefix/bin:"*) ;;
    *) echo "Add $prefix/bin to your PATH to run 'pocketdesk'." ;;
esac
echo "Next: pocketdesk-setup-sdk (if you have no Android SDK), then pocketdesk --check"
