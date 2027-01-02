check_master(){
    issue=installer-key
    [ -f "$base/master" ]
    issue=installer-state
    [ "$(stat -c %s "$base/master")" = 32 ] || { printf 'invalid-master\n' >&2; exit 2; }
}

startup_begin(){
    issue=host-tools
    require_tools curl awk date sleep tail
    if [ "$mode" = native ] && [ -z "$systemd" ]; then
        require_tools nohup
        if [ "$(id -u)" = 0 ]; then require_tools setpriv; fi
    fi
    if [ "$action" = start ]; then check_master; fi
    issue=installer-files
    [ -r "$base/cli-header" ] && [ -r "$state/server.crt" ] || exit 2
    service_pid=
    service_log_offset=1
    if [ "$mode" = docker ]; then
        [ -r "$base/compose.yaml" ]
        issue=docker-plugins
        require_tools docker
        docker compose version >/dev/null
        docker_since=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
    else
        [ -x "$base/run" ] && [ -x "$base/native/bin/duavia-service" ] || exit 2
        if [ -f "$base/service.log" ]; then service_log_offset=$(($(stat -c %s "$base/service.log")+1)); fi
    fi
    issue=service-start
    service_since=$(date +%s)
}

startup_logs(){
    if [ "$mode" = docker ]; then
        compose logs --no-color --no-log-prefix --tail 64 ${docker_since:+--since "$docker_since"} duavia
    elif [ "$systemd" ]; then
        if [ "$manager" = 'systemctl --user' ]; then set -- --user; fi
        journalctl "$@" -u "$unit" -o cat --no-pager -n 64 ${service_since:+--since "@$service_since"}
    elif [ -f "$base/service.log" ]; then
        if [ "${service_log_offset:-}" ]; then tail -c "+$service_log_offset" "$base/service.log" | tail -n 64
        else tail -n 64 "$base/service.log"; fi
    fi
}

startup_error(){
    detail=$(startup_logs 2>/dev/null) || detail=
    startup_code=$(printf '%s\n' "$detail" | awk '
        $1=="Duavia" && $2~/^[a-z0-9-]+$/ {code=$2}
        NF==3 && $1~/^[0-9][0-9][0-9][0-9]\// && $2~/^[0-9]+:/ {code=$3}
        END {print code}
    ')
    if [ -n "$startup_code" ]; then
        catalog_issue "$startup_code"
        if [ -n "${mapped:-}" ]; then return 0; fi
    fi
    case "$detail" in
        *'Address already in use'*|*'address already in use'*) issue=setup-port ;;
        *'Duavia php-fpm'*|*'exec: "php-fpm'*|*'PHP-FPM'*) issue=php-fpm ;;
        *'exec: "node"'*) issue=js-node ;;
        *'exec: "java"'*) issue=java-jdk-maven ;;
        *'No space left on device'*) issue=installer-space ;;
        *'Permission denied'*|*'permission denied'*) issue=installer-directory ;;
    esac
}

start_compose(){
    if message=$(compose up -d 2>&1 1>&3); then result=0; else result=$?; fi
    if [ -n "$message" ]; then printf '%s\n' "$message" >&2; fi
    if [ "$result" = 0 ]; then return 0; fi
    case "$message" in
        *'declared as external'*'could not be found'*|*'network '*'not found'*) issue=docker-network ;;
        *'address already in use'*|*'port is already allocated'*) issue=setup-port ;;
        *'Cannot connect to the Docker daemon'*|*'docker.sock'*) issue=docker-daemon ;;
        *'No such image'*|*'pull access denied'*|*'unable to get image'*|*'image '*'not found'*|*'manifest unknown'*) issue=docker-build ;;
        *) startup_error ;;
    esac
    return "$result"
} 3>&1

startup_ready(){
    response=
    deadline=$(($(date +%s)+90))
    while [ "$(date +%s)" -lt "$deadline" ]; do
        if [ -n "$service_pid" ] && ! kill -0 "$service_pid" 2>/dev/null; then
            wait "$service_pid" || :
            break
        fi
        if response=$(cli_post status '{}' '%{http_code}' --max-time 4 2>/dev/null); then return 0; fi
        sleep 1
    done
    if [ -n "$response" ]; then response_issue "$response"; fi
    if [ "$issue" = service-start ] || [ "$issue" = setup-offline ]; then startup_error; fi
    return 1
}
