#!/bin/sh
set -eu
. ./deploy/native/download.sh
case "$(uname -m)" in
    x86_64) arch=x86_64; pin=ce33aaca4fa461bde27efb9f6f3ce340 ;;
    aarch64) arch=arm64; pin=78a3d1f36b88fa8e4747bbd8eba134dd ;;
    *) echo 'SaxonC-HE requires Linux amd64 or arm64' >&2; exit 2 ;;
esac
cache=${XDG_CACHE_HOME:-"$HOME/.cache"}/duavia-saxon
mkdir -p "$cache"
work=$(mktemp -d "$cache/build.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
name=SaxonCHE-linux-$arch-13-1-1
archive=$cache/$name.zip
fetch_archive "https://downloads.saxonica.com/SaxonC/HE/13/$name.zip" "$pin" "$archive"
dest=$1/lib/saxon
mkdir -p "$dest" "$1/bin"
unzip -p "$archive" "$name/SaxonCHE/lib/libsaxonc-he.so.13.1.1" > "$dest/libsaxonc-he.so.13"
unzip -p "$archive" "$name/SaxonCCoreHE/lib/libsaxonc-core-he.so.13.1.1" > "$dest/libsaxonc-core-he.so.13"
unzip -p "$archive" "$name/SaxonCHE/bin/Transform" > "$dest/Transform"
unzip -oqj "$archive" "$name/notices/*.txt" -d "$dest"
cat > "$1/bin/duavia-xslt" <<'SCRIPT'
#!/bin/sh
set -eu
dir=$(dirname "$0")/../lib/saxon
export LD_LIBRARY_PATH="$dir${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$dir/Transform" "$@"
SCRIPT
chmod 755 "$1/bin/duavia-xslt" "$dest/Transform"
