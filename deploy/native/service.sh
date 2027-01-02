systemd=
unit=duavia.service
if [ "$(id -u)" = 0 ]; then
    manager=systemctl
    unit_dir=/etc/systemd/system
    identity=$(printf 'User=%s\nGroup=%s' "$uid" "$gid")
else
    manager="systemctl --user"
    unit_dir=$HOME/.config/systemd/user
    identity=
fi
if [ -d /run/systemd/system ] && $manager show-environment >/dev/null 2>&1; then systemd=1; fi
compose(){
    docker compose --project-directory "$base" -f "$base/compose.yaml" "$@"
}
prepare_service(){
    issue=installer-directory
    mkdir -p "$state"
    issue=local-binlog
    binlog_dir=${DUAVIA_MYSQL_BINLOG_DIR:-}
    if [ -z "$binlog_dir" ] && [ -f "$base/mysql-binlog-dir" ]; then
        binlog_dir=$(cat "$base/mysql-binlog-dir")
    fi
    if [ -n "$binlog_dir" ]; then
        binlog_dir=$(realpath "$binlog_dir")
        case "$binlog_dir" in /|*[!A-Za-z0-9._/-]*) printf 'DUAVIA_MYSQL_BINLOG_DIR\n' >&2; exit 2 ;; esac
        [ -d "$binlog_dir" ] || { printf 'DUAVIA_MYSQL_BINLOG_DIR\n' >&2; exit 2; }
        printf '%s' "$binlog_dir" >"$base/mysql-binlog-dir"
    fi
    issue=installer-key
    if [ -f "$state/config" ]; then [ -f "$base/master" ]; fi
    if [ ! -f "$base/master" ]; then openssl rand -out "$base/master" 32; fi
    if [ ! -f "$state/cli" ]; then openssl rand -hex 48 >"$state/cli"; fi
    printf 'X-Duavia-CLI: %s\n' "$(cat "$state/cli")" >"$base/cli-header"
    issue=host-tools
    if [ ! -f "$state/server.crt" ]; then
        openssl req -new -x509 -nodes -days 3650 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
            -subj /CN=localhost -addext subjectAltName=DNS:localhost,IP:127.0.0.1 \
            -keyout "$state/server.key" -out "$state/server.crt"
    fi
    if [ "$mode" = docker ]; then
        issue=docker-build
        if [ "$edition" = php ]; then
            docker build --target native-php -f deploy/Dockerfile --build-arg "CONNECTOR=$worker" -t "duavia-php:$worker" .
        else
            CONNECTOR=$worker docker buildx bake "native-$edition"
        fi
        issue=installer-directory
        sed -e "s#image: ghcr.io/duavia/duavia:main#image: duavia-$edition:$worker\n    pull_policy: never#" \
            -e '/PYTHONDONTWRITEBYTECODE/d' "$core/deploy/compose.yaml" >"$base/compose.yaml"
        if [ -n "$binlog_dir" ]; then
            sed -i -e '/^    environment:$/a\      DUAVIA_MYSQL_BINLOG_DIR: /run/duavia-binlog' \
                -e "/^    volumes:$/a\\      - $binlog_dir:/run/duavia-binlog:ro" "$base/compose.yaml"
        fi
        printf 'DUAVIA_UID=%s\nDUAVIA_GID=%s\n' "$uid" "$gid" >"$base/.env"
        if [ -n "${DUAVIA_NETWORK:-}" ]; then
            issue=docker-network
            case "$DUAVIA_NETWORK" in *[!A-Za-z0-9._-]*) exit 2 ;; esac
            printf 'DUAVIA_NETWORK=%s\nDUAVIA_EXTERNAL_NETWORK=true\n' "$DUAVIA_NETWORK" >>"$base/.env"
        fi
    else
        issue=native-build
        (umask 022; build_native)
    fi
    issue=installer-directory
    printf '%s\n' "$worker" >"$state/connector"
    printf '%s' "$mode" >"$base/deployment"
    if [ ! -f "$state/config" ]; then openssl rand -hex 32 >"$state/token"; fi
    if [ "$(id -u)" = 0 ]; then
        chgrp "$gid" "$base"
        chmod 750 "$base"
        chown -R "$uid:$gid" "$state" "$base/master"
    fi
    chmod 400 "$base/master"
}
build_native(){
    export PATH="$PATH:/usr/sbin:/usr/local/sbin"
    build=$(mktemp -d "$base/.build.XXXXXXXX")
    trap 'rm -rf "$build"' EXIT
    (cd "$core"; sh deploy/native/build.sh "$worker" "$build")
    (cd "$core"; sh deploy/native/admin.sh "$build/duavia/static")
    if [ "$edition" = php ]; then
        cp -R runtime/duavia/web "$build/duavia/web"
        (cd "$build/duavia/web"; composer install --no-dev --no-interaction --prefer-dist --no-progress)
    elif [ "$edition" = java ]; then
        mvn -B -ntp -Dmaven.test.skip=true -f web/pom.xml package
        mkdir "$build/duavia/web"
        cp web/target/duavia.jar web/nginx.conf "$build/duavia/web/"
    else
        mkdir "$build/duavia/web"
        cp web/*.mjs web/*.json web/nginx.conf "$build/duavia/web/"
        script=$PWD/web/native.sh
        (cd "$build/duavia/web"; sh "$script")
    fi
    chmod -R a+rX "$build"
    if [ -d "$base/native" ]; then mv "$base/native" "$build/old"; fi
    mv "$build" "$base/native"
    trap - EXIT
    if [ -d "$base/native/old" ]; then rm -rf "$base/native/old"; fi
    case "${DUAVIA_FPM:-}" in *[!A-Za-z0-9._/-]*) exit 2 ;; esac
    cat >"$base/run" <<EOF
#!/bin/sh
export DUAVIA_HOME="$state" DUAVIA_MASTER="$base/master" DUAVIA_ROOT="$base/native/duavia"
export PATH="$base/native/bin:$PATH"
export DUAVIA_MYSQL_BINLOG_DIR="$binlog_dir"
export DUAVIA_FPM="${DUAVIA_FPM:-}"
export DUAVIA_BIND=127.0.0.1 DUAVIA_TRUSTED_PROXIES="${DUAVIA_TRUSTED_PROXIES:-}"
exec "$base/native/bin/duavia-service"
EOF
    chmod 755 "$base/run"
    if [ "$systemd" ]; then
        mkdir -p "$unit_dir"
        if [ -f "$unit_dir/$unit" ]; then grep -Fxq "WorkingDirectory=$base" "$unit_dir/$unit"; fi
        cat >"$unit_dir/$unit" <<EOF
[Unit]
Description=Duavia
After=network-online.target
[Service]
$identity
WorkingDirectory=$base
ExecStart=$base/run
Restart=on-failure
UMask=0077
NoNewPrivileges=true
TimeoutStopSec=90
[Install]
WantedBy=$(if [ "$(id -u)" = 0 ]; then echo multi-user.target; else echo default.target; fi)
EOF
        $manager daemon-reload
    fi
}
start_service(){
    issue=setup-offline
    if [ "$mode" = docker ]; then start_compose
    elif [ "$systemd" ]; then $manager enable --now "$unit"
    else
        if [ "$(id -u)" = 0 ]; then set -- setpriv --reuid "$uid" --regid "$gid" --clear-groups; fi
        cd "$base"
        nohup "$@" "$base/run" 9>&- </dev/null >>"$base/service.log" 2>&1 &
        echo "$!" >"$base/pid"
    fi
}
stop_service(){
    if [ "$mode" = docker ]; then compose down
    elif [ "$systemd" ]; then
        grep -Fxq "WorkingDirectory=$base" "$unit_dir/$unit"
        $manager stop "$unit"
    elif [ -f "$base/pid" ]; then
        pid=$(cat "$base/pid")
        [ "$(readlink "/proc/$pid/exe")" = "$base/native/bin/duavia-service" ]
        kill "$pid"
        while kill -0 "$pid" 2>/dev/null; do sleep 1; done
        rm -f "$base/pid"
    fi
}
