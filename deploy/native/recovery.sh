recovery() (
    command=$1
    archive_path=${2:-}
    [ -t 0 ] && [ -t 1 ] || exit 2
    [ -f "$state/config" ] && [ -f "$base/master" ] && [ ! -L "$base/master" ] || exit 2
    if [ "$command" = restore ] && [ ! -d "$archive_path" ]; then
        printf 'duavia restore <backup>\n' >&2
        exit 2
    fi
    case "$command" in
        rotate-key) printf 'Keep the current master key with previous backups. Pause Duavia first.\n' ;;
        backup|restore) printf 'Pause Duavia and stop application writes before continuing.\n' ;;
        *) exit 2 ;;
    esac
    printf '%s > ' "$command"
    IFS= read -r confirmed
    [ "$confirmed" = "$command" ] || exit 2
    export DUAVIA_DIR="$base" DUAVIA_UID="$uid" DUAVIA_GID="$gid" DUAVIA_DEPLOY="$mode"
    helper="$base/native/bin/duavia-recovery"
    invoke_recovery() { "$helper" "$@"; }
    if [ "$mode" = docker ]; then
        private=$(mktemp -d "$base/.recovery.XXXXXXXX")
        container=
        cleanup_recovery() {
            if [ -n "$container" ]; then docker rm -f "$container" >/dev/null 2>&1 || :; fi
            rm -rf "$private"
        }
        trap cleanup_recovery EXIT
        container=$(docker create --pull never "duavia-$edition:$worker")
        docker cp "$container:/app/bin/duavia-recovery" "$private/"
        docker cp "$container:/app/duavia/sql" "$private/"
        if [ "$worker" = c ] || [ "$worker" = go ]; then
            docker run --pull never --rm --network none --entrypoint ldd "duavia-$edition:$worker" \
                /app/bin/duavia-recovery >"$private/dependencies"
            awk '$2=="=>" && $3~/^\// {print $3} $1~/^\// {print $1}' "$private/dependencies" >"$private/paths"
            while IFS= read -r lib; do
                case "$lib" in
                    */ld-linux-*.so.*) destination=loader ;;
                    *) destination=${lib##*/} ;;
                esac
                docker cp -L "$container:$lib" "$private/$destination"
            done <"$private/paths"
            [ -x "$private/loader" ] || exit 2
            invoke_recovery() { "$private/loader" --library-path "$private" "$helper" "$@"; }
        fi
        docker rm "$container" >/dev/null
        container=
        helper="$private/duavia-recovery"
        export DUAVIA_SQL="$private/sql"
    else
        export DUAVIA_SQL="$base/native/duavia/sql"
    fi
    [ -x "$helper" ] || exit 2
    if [ "$command" = rotate-key ]; then
        if [ ! -e "$base/rotation" ]; then
            before=$(request status '{}' | invoke_recovery status)
            if [ "$before" != paused ]; then printf 'duavia pause\n' >&2; exit 2; fi
        fi
        invoke_recovery prepare
        stop_service
        if [ "$mode" = native ] && [ "$systemd" ]; then $manager disable "$unit"; fi
        invoke_recovery rotate
        start_service
        attempts=90
        while [ "$attempts" -gt 0 ]; do
            if reply=$(request status '{}' 2>/dev/null); then
                if printf '%s' "$reply" | invoke_recovery finish; then
                    printf '%s\n' "$reply"
                    exit 0
                fi
            fi
            attempts=$((attempts-1))
            sleep 1
        done
        printf 'Preserve master and rotation, then retry duavia rotate-key.\n' >&2
        exit 1
    fi
    if [ "$command" = restore ]; then invoke_recovery verify "$archive_path"; fi
    before=$(request status '{}' | invoke_recovery status)
    printf 'MySQL host / Unix socket > '; IFS= read -r db_host
    printf 'Database > '; IFS= read -r db_name
    case "$db_host" in
        /*) db_port= ; [ -S "$db_host" ] || exit 2 ;;
        *) printf 'Port [3306] > '; IFS= read -r db_port; db_port=${db_port:-3306} ;;
    esac
    printf 'User > '; IFS= read -r db_user
    printf 'Password > '
    trap 'stty echo; exit 1' INT TERM HUP
    stty -echo
    if ! IFS= read -r db_password; then stty echo; exit 1; fi
    stty echo
    trap - INT TERM HUP
    printf '\n'
    db_ca=
    if [ -n "$db_port" ]; then printf 'MySQL CA > '; IFS= read -r db_ca; fi
    request pause '{}' >/dev/null
    if [ "$command" = restore ]; then
        if [ "$mode" = docker ]; then compose stop duavia; else stop_service; fi
    fi
    printf '%s\n' "$db_host" "$db_name" "$db_port" "$db_user" "$db_password" "$db_ca" |
        invoke_recovery "$command" "$archive_path"
    unset db_password
    if [ "$command" = restore ]; then
        start_service
        printf 'Reconcile the capture position before resuming.\n'
    elif [ "$before" = running ]; then request resume '{}'; fi
)
