#!/bin/sh
# Builds "Catalog Search.app" for this Mac. It uses this clone, so keep the clone in place.
set -eu
cd "$(dirname "$0")"
repository=$(cd ../.. && pwd)
python="${PYTHON:-$repository/.venv-semantic/bin/python}"
for file in "$python" "$repository/build/catalog" "$repository/build/personal-pdf" "$repository/build/personal-generate"; do
    [ -x "$file" ] || { echo "Missing $file. Follow the setup in personal-search/README.md first." >&2; exit 1; }
done
swift build -c release
binary="$(swift build -c release --show-bin-path)/CatalogSearch"
app=".build/Catalog Search.app"
icons=".build/icon.iconset"
rm -rf "$app" "$icons"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$icons"
"$binary" --icon .build/icon.png
for size in 16 32 128 256 512; do
    sips -z "$size" "$size" .build/icon.png --out "$icons/icon_${size}x${size}.png" >/dev/null
    sips -z $((size * 2)) $((size * 2)) .build/icon.png --out "$icons/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$icons" -o "$app/Contents/Resources/icon.icns"
cp "$binary" "$app/Contents/MacOS/CatalogSearch"
plist="$app/Contents/Info.plist"
set_key() { plutil -insert "$1" "-$2" "$3" "$plist"; }
plutil -create xml1 "$plist"
set_key CFBundleExecutable string CatalogSearch
set_key CFBundleName string "Catalog Search"
set_key CFBundleIdentifier string com.zaidbrk.CatalogSearch
set_key CFBundleIconFile string icon
set_key CFBundlePackageType string APPL
set_key CFBundleShortVersionString string 0.1
set_key CFBundleVersion string 1
set_key LSMinimumSystemVersion string 14.0
set_key LSUIElement bool true
set_key CatalogRepository string "$repository"
set_key CatalogPython string "$python"
for folder in Desktop Documents Downloads; do
    set_key "NS${folder}FolderUsageDescription" string "Search the folders you choose. Files are only read."
done
# A changing ad hoc signature would make macOS ask for folder access after every build.
identity="${CODESIGN_IDENTITY:-$(security find-identity -v -p codesigning | awk '/"Apple Development: / {print $2; exit}')}"
codesign --force --sign "${identity:--}" "$app"
echo "$PWD/$app"
