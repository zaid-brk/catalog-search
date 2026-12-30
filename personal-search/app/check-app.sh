#!/bin/sh
# Runs the packaged app's search tool from a temporary folder with the network, your home folder,
# Homebrew, other Pythons and the developer tools blocked, as on a Mac that never had them.
# Usage: check-app.sh <Catalog-Search zip> <personal-fixture>
set -eu
archive=$1 fixture=$2
folder=$(mktemp -d /private/tmp/catalog-check.XXXXXX)
trap 'rm -rf "$folder"' EXIT
mkdir "$folder/home" "$folder/docs"
ditto -x -k "$archive" "$folder"
app="$folder/Catalog Search.app"
resources="$app/Contents/Resources"
"$fixture" "$folder/docs/L07.pdf"
echo "Kernel lab is due October 30 at 5 PM." > "$folder/docs/lab.md"
cat > "$folder/clean.sb" <<EOF
(version 1)(allow default)(deny network*)
(deny file-read* (subpath "$HOME") (subpath "/Applications") (subpath "/Library/Developer")
    (subpath "/Library/Frameworks") (subpath "/opt") (subpath "/usr/local"))
EOF
tool() {
    env -i HOME="$folder/home" PATH=/usr/bin:/bin /usr/bin/sandbox-exec -f "$folder/clean.sb" \
        "$resources/python-runtime/bin/python3.13" -E -s -B "$resources/personal-search/search.py" "$@"
}
expect() { # expect <text> <output>
    case "$2" in *"$1"*) echo "ok: $1" ;; *) echo "Expected \"$1\" in: $2" >&2; exit 1 ;; esac
}
cd /
if /usr/bin/sandbox-exec -f "$folder/clean.sb" /bin/ls "$HOME" >/dev/null 2>&1; then echo "Home folder is not blocked." >&2; exit 1; fi
expect "from 2 documents" "$(tool index "$folder/docs" "$folder/index" 2>&1)"
expect "L07.pdf" "$(tool find "$folder/index" "the lecture about waiting for a child process to exit")"
found=$(tool search "$folder/index" "semaphore maintains a counter")
expect "L07.pdf, page 14" "$found"
hit=$(echo "$found" | grep -o 'hit-[0-9a-f]*' | head -1)
expect '"page": "14"' "$(printf '{"id":1,"do":"open","text":"%s"}\n' "$hit" | tool serve "$folder/index")"
# With the home folder blocked, Apple's model cannot load. Ask must fall back to passages.
expect "On-device Apple model unavailable" "$(tool ask "$folder/index" "When is the kernel lab due?")"
expect "October 30" "$(tool ask "$folder/index" "When is the kernel lab due?")"
codesign --verify --deep --strict "$app"
echo "ok: signature unchanged after use"
