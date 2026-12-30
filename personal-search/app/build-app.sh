#!/bin/sh
# Builds a "Catalog Search.app" that runs on its own: engine, helpers, Python, libraries and search model.
# Every download is pinned and checked. Signing for other people and sharing the app are separate steps.
set -eu
cd "$(dirname "$0")"
VERSION=0.2.0
MACOS=14.0
here=$PWD
repository=$(cd ../.. && pwd)
work="$here/.build/package"
downloads="$here/.build/downloads"
app="$here/.build/Catalog Search.app"
resources="$app/Contents/Resources"
[ "$(uname -m)" = arm64 ] || { echo "Build this on a Mac with Apple silicon." >&2; exit 1; }
cmake="${CMAKE:-$(command -v cmake || true)}"
[ -x "$cmake" ] || { echo "Install CMake, or set CMAKE to its path." >&2; exit 1; }

# fetch <sha256> <name> <url>
fetch() {
    mkdir -p "$downloads"
    if ! echo "$1  $downloads/$2" | shasum -a 256 -c - >/dev/null 2>&1; then
        curl -fsSL --retry 3 -o "$downloads/$2" "$3"
        echo "$1  $downloads/$2" | shasum -a 256 -c - >/dev/null || { echo "$2 does not match its checksum." >&2; exit 1; }
    fi
}
pypi=https://files.pythonhosted.org/packages
model=https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41
fetch d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8 python.tar.gz \
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18+20261215-aarch64-apple-darwin-install_only_stripped.tar.gz"
fetch 043191bfa8eab18c776647b62723ac9dddece59743b13f49b2016094129c2b3f numpy.whl \
    "$pypi/97/12/70b5d0d7c15e1ebb8a6a84a8caa1d19e181d84fb58bb6d70aca29099dec1/numpy-2.4.6-cp313-cp313-macosx_14_0_arm64.whl"
fetch 68649e97d5b43c44c031d8d848874a6eecae8f8fe40ea989aa777a5a83aca716 tokenizers.whl \
    "$pypi/b2/72/01e49f032bb346e5aaf06c10c74fe8aeec847173adbadd66eb7c53054bf2/tokenizers-0.23.3-cp310-abi3-macosx_11_0_arm64.whl"
fetch c80201d22cbf405b80647a60ada77bba06c8fba2da2743ba1e89cdcc39a81f25 safetensors.whl \
    "$pypi/f5/b1/fa7c600e7dceae12e9606c7578cbc9ff1e1ed55844883ee5c92205e86226/safetensors-0.8.0-cp310-abi3-macosx_11_0_arm64.whl"
fetch 953f9c0d463486b10a6871cc2fd59f223b2c70184f49815e7efbcab5d8908b41 config.json "$model/config.json"
fetch 4be450dde3b0273bb9787637cfbd28fe04a7ba6ab9d36ac48e92b11e350ffc23 pooling.json "$model/1_Pooling/config.json"
fetch be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037 tokenizer.json "$model/tokenizer.json"
fetch 53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db model.safetensors "$model/model.safetensors"

# Use Apple's tools even when another toolchain comes first.
CXX=$(xcrun -f clang++)
export CXX

rm -rf "$app" "$work"
mkdir -p "$app/Contents/MacOS" "$resources/build" "$resources/personal-search" "$resources/python/catalog_search" \
    "$resources/model/1_Pooling" "$resources/licenses" "$work/icon.iconset"

# Engine, helpers and app. The maps keep the builder's folders out of the binaries.
"$cmake" -S "$repository" -B "$work/engine" -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF \
    -DCMAKE_OSX_DEPLOYMENT_TARGET=$MACOS -DCMAKE_CXX_FLAGS="-ffile-prefix-map=$repository=." >/dev/null
"$cmake" --build "$work/engine" --target catalog >/dev/null
cp "$work/engine/catalog" "$resources/build/"
for helper in pdf generate; do
    xcrun swiftc -O -target arm64-apple-macosx$MACOS -file-prefix-map "$repository=." \
        "../$helper.swift" -o "$resources/build/personal-$helper"
done
xcrun swift build -c release -Xswiftc -file-prefix-map -Xswiftc "$repository=."
binary="$(xcrun swift build -c release --show-bin-path)/CatalogSearch"
cp "$binary" "$app/Contents/MacOS/CatalogSearch"
# The fallback path to the builder's Xcode is never needed: macOS has the Swift libraries.
otool -l "$app/Contents/MacOS/CatalogSearch" | awk '$1 == "path" && /Xcode|CommandLineTools/ {print $2}' | while read -r path; do
    xcrun install_name_tool -delete_rpath "$path" "$app/Contents/MacOS/CatalogSearch"
done
xcrun strip -S "$app/Contents/MacOS/CatalogSearch" "$resources"/build/*

# Python without the parts the search tool never loads.
tar -xzf "$downloads/python.tar.gz" -C "$work"
runtime="$resources/python-runtime"
mkdir -p "$runtime/bin" "$runtime/lib"
cp "$work/python/bin/python3.13" "$runtime/bin/"
cp "$work/python/lib/libpython3.13.dylib" "$runtime/lib/"
cp -R "$work/python/lib/python3.13" "$runtime/lib/"
library="$runtime/lib/python3.13"
rm -rf "$library/site-packages" "$library/ensurepip" "$library/idlelib" "$library/tkinter" "$library/turtledemo" \
    "$library/pydoc_data" "$library/test" "$library"/config-3.13-* "$library"/lib-dynload/_tkinter* "$library"/lib-dynload/_test*
mkdir "$library/site-packages"
for wheel in numpy tokenizers safetensors; do unzip -q "$downloads/$wheel.whl" -d "$library/site-packages"; done
rm -rf "$library"/site-packages/numpy/*/tests "$library/site-packages/numpy/tests" "$library/site-packages/numpy/_core/include"

for file in ../*.py; do
    case "$file" in ../test_*|../evaluate.py|../semester.py) ;; *) cp "$file" "$resources/personal-search/" ;; esac
done
for file in __init__ embeddings ranking worker; do cp "$repository/python/catalog_search/$file.py" "$resources/python/catalog_search/"; done
cp "$downloads/config.json" "$downloads/tokenizer.json" "$downloads/model.safetensors" "$resources/model/"
cp "$downloads/pooling.json" "$resources/model/1_Pooling/config.json"
cp -R licenses/ "$resources/licenses/"
cp "$repository/LICENSE" "$resources/licenses/LICENSE.txt"
# The app runs Python with -B, so compile now. Paths inside stay relative to the app.
find "$runtime" "$resources/personal-search" "$resources/python" -name __pycache__ -prune -exec rm -rf {} +
"$runtime/bin/python3.13" -E -s -B -m compileall -q --invalidation-mode unchecked-hash -s "$resources" \
    "$library" "$resources/personal-search" "$resources/python"

"$binary" --icon "$work/icon.png"
for size in 16 32 128 256 512; do
    sips -z "$size" "$size" "$work/icon.png" --out "$work/icon.iconset/icon_${size}x${size}.png" >/dev/null
    sips -z $((size * 2)) $((size * 2)) "$work/icon.png" --out "$work/icon.iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$work/icon.iconset" -o "$resources/icon.icns"
plist="$app/Contents/Info.plist"
set_key() { plutil -insert "$1" "-$2" "$3" "$plist"; }
plutil -create xml1 "$plist"
set_key CFBundleExecutable string CatalogSearch
set_key CFBundleName string "Catalog Search"
set_key CFBundleIdentifier string com.zaidbrk.CatalogSearch
set_key CFBundleIconFile string icon
set_key CFBundlePackageType string APPL
set_key CFBundleShortVersionString string "$VERSION"
set_key CFBundleVersion string "$(git -C "$repository" rev-list --count HEAD)"
set_key CatalogCommit string "$(git -C "$repository" describe --always --dirty)"
set_key LSMinimumSystemVersion string $MACOS
set_key LSUIElement bool true
for folder in Desktop Documents Downloads; do
    set_key "NS${folder}FolderUsageDescription" string "Search the folders you choose. Nothing in them changes unless you ask."
done

# Nothing may point back at the Mac that built it.
if grep -rlF -e "$repository" -e "$HOME/" -e /Applications/Xcode.app "$app"; then
    echo "The files above contain a path from this Mac." >&2
    exit 1
fi
# A changing ad hoc signature would make macOS ask for folder access after every build.
identity="${CODESIGN_IDENTITY:-$(security find-identity -v -p codesigning | awk '/"Apple Development: / {print $2; exit}')}"
find "$resources" -type f | while read -r file; do
    case "$(file -b "$file")" in Mach-O*) codesign --force --sign "${identity:--}" "$file" 2>/dev/null ;; esac
done
codesign --force --sign "${identity:--}" "$app"
codesign --verify --deep --strict "$app"
archive="$here/.build/Catalog-Search-$VERSION-arm64.zip"
rm -f "$archive"
ditto -c -k --keepParent "$app" "$archive"
du -sh "$app" "$archive"
