set -eu
umask 077
. "$core/deploy/native/help.sh"
action=${1:-install}
issue=installer-options
trap 'report_exit "$?"' EXIT
if [ "$#" -gt 0 ]; then shift; fi
mode=
worker=
backup_path=
if [ "$action" = restore ]; then backup_path=${1:?backup}; shift; fi
while [ "$#" -gt 0 ]; do
    case "$1" in
        --connector) [ "$#" -gt 1 ] || { printf '%s\n' 'duavia install --connector c|go' >&2; exit 2; }; worker=$2; shift ;;
        --native|--docker)
            if [ -n "$mode" ] && [ "$mode" != "${1#--}" ]; then
                printf '%s\n' '--native / --docker' >&2
                exit 2
            fi
            mode=${1#--} ;;
        *) printf 'Unknown option %s\n' "$1" >&2; exit 2 ;;
    esac
    shift
done
issue=installer-directory
uid=$(id -u)
gid=$(id -g)
base=${DUAVIA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/duavia}
if [ "$uid" = 0 ]; then
    base=${DUAVIA_DIR:-/opt/duavia}
    uid=${DUAVIA_UID:-10001}
    gid=${DUAVIA_GID:-10001}
fi
case "$base" in /*) ;; *) exit 2 ;; esac
case "$base" in /|*[!A-Za-z0-9._/-]*) exit 2 ;; esac
case "$uid:$gid" in 0:*|*:0|*[!0-9:]*) exit 2 ;; esac
state=$base/state
if [ -f "$state/connector" ] && [ -z "$worker" ]; then worker=$(cat "$state/connector"); fi
legacy=${DUAVIA_PYTHON_CLI:-$PWD/dist/duavia}
if [ -z "$worker" ] && [ "$action" = install ]; then
    if [ -x "$legacy" ]; then default=python; printf 'Connector [python/go/c] > '
    else default=go; printf 'Connector [go/c] > '; fi
    issue=installer-terminal
    read -r worker
    worker=${worker:-$default}
fi
if [ "$worker" = python ]; then
    issue=python-installer
    if [ ! -f "$legacy" ] || [ ! -x "$legacy" ]; then printf 'Python installer: %s\n' "$legacy" >&2; exit 2; fi
    IFS= read -r interpreter <"$legacy" || { issue=python-package; exit 2; }
    if [ "$action" = restore ]; then set -- "$backup_path"; fi
    if [ "$interpreter" = '#!/bin/sh' ]; then
        if [ -n "${DUAVIA_PYTHON_CLI:-}" ] || [ "$legacy" -ef "$PWD/duavia" ]; then
            printf 'Python installer: %s\n' "$legacy" >&2
            exit 2
        fi
        issue=installer-archive
        exec "$legacy" "$action" "$@" --connector python ${mode:+--$mode}
    fi
    issue=python-host
    if ! command -v python3 >/dev/null; then printf '%s\n' 'Linux · Python ≥ 3.8' >&2; exit 127; fi
    issue=python-package
    case "$interpreter" in '#!'*python3*) ;; *) printf 'Python installer: %s\n' "$legacy" >&2; exit 2 ;; esac
    python3 -B -c 'import sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as package:
    for name in ("__main__.py", "messages.py", "troubleshooting.py", "installationErrors.json"):
        if name not in package.namelist() or not package.read(name):
            raise SystemExit(name)' "$legacy"
    if [ "$action" = install ]; then set -- --connector python; fi
    exec "$legacy" "$action" ${mode:+--$mode} "$@"
fi
issue=installer-options
if [ -f "$base/deployment" ]; then
    existing=$(cat "$base/deployment")
    if [ -n "$mode" ] && [ "$existing" != "$mode" ]; then exit 2; fi
    mode=$existing
fi
if [ -z "$mode" ]; then
    if command -v docker >/dev/null && docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1; then mode=docker; else mode=native; fi
fi
if [ "$action" = doctor ] && [ ! -f "$base/deployment" ] && [ -z "$worker" ]; then
    issue=host-tools
    uname -sm
    if [ -r /etc/os-release ]; then grep '^PRETTY_NAME=' /etc/os-release; fi
    printf '%s %s\n' "$mode" "$base"
    printf 'sh duavia doctor --%s --connector c\nsh duavia doctor --%s --connector go\n' "$mode" "$mode"
    exit 0
fi
case "$worker" in c|go) ;; *) printf 'duavia install --connector c|go\n' >&2; exit 2 ;; esac
if [ "$action" = install ] || [ "$action" = upgrade ] || { [ "$action" = doctor ] && [ ! -f "$base/deployment" ]; }; then
    issue=installer-files
    . "$core/deploy/native/requirements.sh"
    issue=
    check_host
    if [ "$action" = doctor ]; then exit 0; fi
fi
issue=installer-directory
if [ -L "$base" ] || [ -L "$state" ]; then exit 2; fi
mkdir -p "$base"
[ "$(stat -c %u "$base")" = "$(id -u)" ]
[ "$base" = "$(realpath "$base")" ]
exec 9>"$base/lock"
issue=host-tools
require_tools flock
issue=installer-lock
flock -n 9
if [ -e "$base/rotation" ] && [ "$action" != rotate-key ]; then issue=installer-key; printf 'duavia rotate-key\n' >&2; exit 2; fi
issue=installer-files
. "$core/deploy/native/requests.sh"
. "$core/deploy/native/service.sh"
case "$action" in install|upgrade|start|doctor) . "$core/deploy/native/startup.sh" ;; esac
issue=installer-options
case "$action" in
    stop|backup|restore|rotate-key|status|pause|resume|uninstall) trap - EXIT ;;
esac
case "$action" in
    install|upgrade)
        if [ -f "$state/config" ] && [ "$action" = install ]; then printf 'duavia upgrade --connector %s\n' "$worker" >&2; exit 2; fi
        if [ "$action" = upgrade ]; then [ -f "$state/config" ]; issue=service-start; stop_service; fi
        prepare_service
        start_service
        issue=installer-files
        openssl x509 -in "$state/server.crt" -noout -fingerprint -md5
        if [ ! -f "$state/config" ]; then
            printf 'https://localhost:8080/setup\n%s\n' "$(cat "$state/token")"
        fi ;;
    start) start_service ;;
    stop) stop_service ;;
    backup|restore|rotate-key) . "$core/deploy/native/recovery.sh"; recovery "$action" "$backup_path" ;;
    doctor|enrollment) setup_request "$action" '{}' ;;
    status|pause|resume) request "$action" '{}' ;;
    plan|apply|uninstall)
        issue=installer-terminal
        if [ "$action" != plan ]; then
            printf '%s > ' "$action"; read -r confirmed; [ "$confirmed" = "$action" ]
        fi
        if [ -f "$state/config" ]; then read_migration; else data='{}'; fi
        if [ "$action" = uninstall ]; then
            request "$action" "$data"
            stop_service
        else
            setup_request "$action" "$data"
        fi ;;
    *) exit 2 ;;
esac
