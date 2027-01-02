#!/bin/sh
set -eu
edition=$1
legacy=$2
output=$3
core=$4
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
common=$tmp
mkdir "$tmp/dist"
install -m 755 "$legacy" "$tmp/dist/duavia"
cp duavia .dockerignore "$tmp/"
case "$edition" in
    js|java)
        common=$tmp/core
        mkdir "$tmp/web" "$common"
        if [ "$edition" = java ]; then
            cp -R web/src web/pom.xml web/nginx.conf "$tmp/web/"
        else
            cp web/*.json web/*.mjs web/nginx.conf web/native.sh "$tmp/web/"
        fi
        cp docker-bake.hcl Dockerfile "$tmp/" ;;
    php)
        mkdir -p "$common/runtime/duavia/web"
        cp runtime/duavia/web/*.php runtime/duavia/web/*.conf runtime/duavia/web/composer.json "$common/runtime/duavia/web/" ;;
    *) exit 2 ;;
esac
mkdir -p "$common/runtime/duavia" "$common/locales" "$common/deploy"
(
    cd "$core"
    tar -cf "$tmp/src.tar" --exclude=node_modules --exclude=dist --exclude=duavia-cdc-go --exclude=duavia-cdc-c \
        --exclude='*.o' --exclude='*.d' --exclude=duavia-service --exclude=duavia-standards --exclude=duavia-recovery \
        admin locales/admin contracts connector runtime/c runtime/native runtime/sql runtime/duavia/portal \
        deploy/compose.yaml deploy/Dockerfile deploy/native .dockerignore
)
tar -xf "$tmp/src.tar" -C "$common"
rm "$tmp/src.tar"
cat > "$output" <<'LAUNCHER'
#!/bin/sh
set -eu
umask 077
LAUNCHER
cat "$core/deploy/native/help.sh" >> "$output"
cat >> "$output" <<'LAUNCHER'

issue=installer-archive
dir=
archive_exit(){
    if [ -n "$dir" ]; then rm -rf "$dir" || :; fi
    report_exit "$1"
}
trap 'archive_exit "$?"' EXIT
require_tools mktemp awk tail tar gzip chmod rm dirname sh
dir=$(mktemp -d)
offset=$(awk '/^DUAVIA_ARCHIVE$/ {print NR+1; exit}' "$0")
[ -n "$offset" ]
tail -n +"$offset" "$0" | tar -xzf - -C "$dir"
chmod -R a+rX "$dir"
chmod 700 "$dir"
[ -r "$dir/duavia" ]
[ -x "$dir/dist/duavia" ]
unset DUAVIA_PYTHON_CLI
issue=
sh "$dir/duavia" "$@"
exit 0
DUAVIA_ARCHIVE
LAUNCHER
tar -czf - -C "$tmp" . >> "$output"
chmod 755 "$output"
