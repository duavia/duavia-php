cli_post() (
    endpoint=$1
    body=$2
    format=$3
    shift 3
    printf '%s' "$body" | curl -sS --fail-with-body --cacert "$state/server.crt" \
        --noproxy '*' -H @"$base/cli-header" -H 'Content-Type: application/json' --data-binary @- \
        --write-out "$format" "$@" "https://127.0.0.1:8080/setup/cli/$endpoint"
)

request(){
    cli_post "$1" "$2" '' || return 1
    printf '\n'
}

response_issue(){
    reply=${1%???}
    http=${1#"$reply"}
    case "$http" in
        413) issue=setup-size ;;
        4??) issue=setup-request ;;
        000) return 0 ;;
    esac
    code=$(printf '%s' "$reply" | awk -F'"' '{for(i=2;i<NF;i+=2)if($i=="code"){print $(i+2);exit}}')
    if [ -n "$code" ]; then catalog_issue "$code"; fi
}

setup_request(){
    issue=host-tools
    require_tools curl awk
    issue=installer-files
    [ -s "$core/locales/admin/installationErrors.json" ]
    [ -r "$state/server.crt" ] && [ -r "$base/cli-header" ] || return 1
    issue=setup-offline
    if response=$(cli_post "$1" "$2" '%{http_code}'); then
        reply=${response%???}
        printf '%s\n' "$reply"
        if [ "$1" = doctor ] && printf '%s\n' "$reply" | awk '
            /"configured"[[:space:]]*:[[:space:]]*false/ {unconfigured=1}
            /"mysql"[[:space:]]*:[[:space:]]*false/ {offline=1}
            END {exit !(!unconfigured && offline)}
        '; then guide mysql-connection; fi
        return 0
    fi
    response_issue "$response"
    if [ -n "$reply" ]; then printf '%s\n' "$reply"; fi
    if [ "$1" = doctor ] && [ "$issue" = setup-offline ]; then startup_error; fi
    return 1
}

read_migration(){
    printf 'MySQL migration credentials (JSON) > '
    stty -echo
    trap 'terminal_status=$?; stty echo 2>/dev/null || :; if [ "$action" != uninstall ]; then report_exit "$terminal_status"; fi; exit "$terminal_status"' EXIT
    trap 'exit 1' HUP INT TERM
    IFS= read -r data
    stty echo
    trap - HUP INT TERM
    if [ "$action" = uninstall ]; then trap - EXIT; else trap 'report_exit "$?"' EXIT; fi
    printf '\n'
}
