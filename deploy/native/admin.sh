#!/bin/sh
set -eu
case "${1:-}" in
    /*) out=$1 ;;
    *) echo 'Usage: sh deploy/native/admin.sh /absolute/path/to/static' >&2; exit 2 ;;
esac
case "$(uname -m)" in
    x86_64) arch=x64 ;;
    aarch64) arch=arm64 ;;
    *) echo 'Duavia Admin requires Linux amd64 or arm64' >&2; exit 2 ;;
esac

cache=${XDG_CACHE_HOME:-"$HOME/.cache"}/duavia-admin
mkdir -p "$cache"
work=$(mktemp -d "$cache/build.XXXXXXXX")
trap 'rm -rf "$work"' EXIT

. ./deploy/native/download.sh

set --
while read -r name version pin; do
    dir="$work/packages/$name"
    case "$name" in
        "@esbuild/linux-$arch") compiler="$dir/bin/esbuild" ;;
        @esbuild/*) continue ;;
        *)
            if [ "$name" != scheduler ]; then
                declared=$(awk -F '"' -v name="$name" '$2 == name {print $4}' admin/package.json)
                if [ "$declared" != "$version" ]; then
                    echo "Version mismatch for $name in admin/packages.lock" >&2
                    exit 1
                fi
            fi
            set -- "$@" "--alias:$name=$dir" ;;
    esac
    archive="$cache/$pin.tgz"
    fetch_archive "https://registry.npmjs.org/$name/-/${name##*/}-$version.tgz" "$pin" "$archive"
    mkdir -p "$dir"
    tar -xzf "$archive" --strip-components=1 --no-same-owner -C "$dir"
done < admin/packages.lock

mkdir "$work/admin" "$work/locales"
cp -R admin/src admin/tsconfig.json "$work/admin/"
cp -R locales/admin "$work/locales/"
assets="$work/assets"
"$compiler" "$work/admin/src/main.tsx" "$@" --bundle --platform=browser --target=es2022 \
    --jsx=automatic --format=esm --splitting --minify --define:process.env.NODE_ENV='"production"' \
    --outdir="$assets" --entry-names='index-[hash]' --chunk-names='[name]-[hash]' \
    --asset-names='[name]-[hash]' --legal-comments=inline

set -- "$assets"/index-*.js
[ "$#" -eq 1 ] && [ -f "$1" ] || exit 1
entry=${1##*/}
for css in "$assets"/*.css; do
    [ -f "$css" ] || exit 1
    printf '  <link rel="stylesheet" href="/admin/assets/%s">\n' "${css##*/}"
done > "$work/styles"
sed -e "/<title>/r $work/styles" -e "s#/src/main\.tsx#/admin/assets/$entry#" admin/index.html > "$work/index.html"
install -d -m 755 "$out/admin/assets"
install -m 644 "$assets"/* "$out/admin/assets/"
install -m 644 "$work/index.html" "$out/index.html"
