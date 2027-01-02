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
    issue=installer-files
    for asset in locales/admin/installationErrors.json admin/index.html admin/package.json admin/packages.lock \
        deploy/native/admin.sh deploy/native/build.sh deploy/native/download.sh deploy/native/saxon.sh; do
        if [ ! -s "$core/$asset" ]; then printf '%s\n' "$asset" >&2; exit 2; fi
    done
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
    check_master
    issue=installer-files
    if [ ! -f "$state/cli" ]; then openssl rand -hex 48 >"$state/cli"; fi
    printf 'X-Duavia-CLI: %s\n' "$(cat "$state/cli")" >"$base/cli-header"
    issue=host-tools
    if [ ! -f "$state/server.crt" ]; then
        openssl req -new -x509 -nodes -days 3650 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
            -subj /CN=localhost -addext subjectAltName=DNS:localhost,IP:127.0.0.1 \
            -keyout "$state/server.key" -out "$state/server.crt"
    fi
    if [ "$mode" = docker ]; then
        issue=installer-files
        [ -r "$core/deploy/compose.yaml" ] && [ -r "$core/deploy/Dockerfile" ] || exit 2
        if [ "$edition" != php ]; then [ -r Dockerfile ] && [ -r docker-bake.hcl ] || exit 2; fi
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
        issue=mysql-connection
        mysql_socket=${DUAVIA_MYSQL_SOCKET:-}
        if [ -z "$mysql_socket" ] && [ -f "$base/mysql-socket" ]; then mysql_socket=$(cat "$base/mysql-socket"); fi
        if [ -n "$mysql_socket" ]; then
            case "$mysql_socket" in *[!A-Za-z0-9._/-]*) exit 2 ;; /*) ;; *) exit 2 ;; esac
            [ -S "$mysql_socket" ] && [ "${#mysql_socket}" -le 107 ] || { printf 'DUAVIA_MYSQL_SOCKET\n' >&2; exit 2; }
            printf '%s' "$mysql_socket" >"$base/mysql-socket"
            sed -i -e "/^    volumes:$/a\\      - $mysql_socket:$mysql_socket:ro" "$base/compose.yaml"
        fi
        issue=installer-directory
        printf 'DUAVIA_UID=%s\nDUAVIA_GID=%s\n' "$uid" "$gid" >"$base/.env"
        if [ -n "${DUAVIA_NETWORK:-}" ]; then
            issue=docker-network
            case "$DUAVIA_NETWORK" in *[!A-Za-z0-9._-]*) printf 'DUAVIA_NETWORK\n' >&2; exit 2 ;; esac
            printf 'DUAVIA_NETWORK=%s\nDUAVIA_EXTERNAL_NETWORK=true\n' "$DUAVIA_NETWORK" >>"$base/.env"
        fi
    else
        issue=
        build_native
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
build_native() (
    umask 022
    issue=installer-directory
    trap 'report_exit "$?"' EXIT
    export PATH="$PATH:/usr/sbin:/usr/local/sbin"
    build=$(mktemp -d "$base/.build.XXXXXXXX")
    trap 'build_status=$?; rm -rf "$build" || :; report_exit "$build_status"' EXIT
    issue=native-build
    (cd "$core"; sh deploy/native/build.sh "$worker" "$build")
    (cd "$core"; sh deploy/native/admin.sh "$build/duavia/static")
    if [ "$edition" = php ]; then
        issue=php-fpm
        case "${DUAVIA_FPM:-}" in *[!A-Za-z0-9._/-]*) printf 'PHP-FPM\n' >&2; exit 2 ;; esac
        issue=installer-files
        cp -R runtime/duavia/web "$build/duavia/web"
        issue=php-composer
        (cd "$build/duavia/web"; composer install --no-dev --no-interaction --prefer-dist --no-progress)
    elif [ "$edition" = java ]; then
        issue=java-jdk-maven
        mvn -B -ntp -Dmaven.test.skip=true -f web/pom.xml package
        issue=installer-files
        mkdir "$build/duavia/web"
        cp web/target/duavia.jar web/nginx.conf "$build/duavia/web/"
    else
        issue=installer-files
        mkdir "$build/duavia/web"
        cp web/*.mjs web/*.json web/nginx.conf "$build/duavia/web/"
        script=$PWD/web/native.sh
        issue=native-build
        (cd "$build/duavia/web"; sh "$script")
    fi
    issue=installer-directory
    chmod -R a+rX "$build"
    if [ -d "$base/native" ]; then mv "$base/native" "$build/old"; fi
    mv "$build" "$base/native"
    trap 'report_exit "$?"' EXIT
    if [ -d "$base/native/old" ]; then rm -rf "$base/native/old"; fi
    if [ "$edition" != php ]; then DUAVIA_FPM=; fi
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
        issue=service-start
        $manager daemon-reload
    fi
)
start_service(){
    case "$action" in install|upgrade|start) guided_start=1; startup_begin ;; *) guided_start= ;; esac
    if [ "$mode" = docker ]; then
        if [ "$guided_start" ]; then start_compose; else compose up -d; fi
    elif [ "$systemd" ]; then
        $manager enable --now "$unit" || { start_status=$?; if [ "$guided_start" ]; then startup_error; fi; return "$start_status"; }
    else
        if [ "$(id -u)" = 0 ]; then set -- setpriv --reuid "$uid" --regid "$gid" --clear-groups; fi
        cd "$base"
        nohup "$@" "$base/run" 9>&- </dev/null >>"$base/service.log" 2>&1 &
        service_pid=$!
        echo "$service_pid" >"$base/pid"
    fi
    if [ "$guided_start" ]; then startup_ready; fi
}
stop_service(){
    if [ "$mode" = docker ]; then compose down
    elif [ "$systemd" ]; then
        issue=installer-directory
        grep -Fxq "WorkingDirectory=$base" "$unit_dir/$unit"
        issue=service-start
        $manager stop "$unit"
    elif [ -f "$base/pid" ]; then
        pid=$(cat "$base/pid")
        [ "$(readlink "/proc/$pid/exe")" = "$base/native/bin/duavia-service" ]
        kill "$pid"
        while kill -0 "$pid" 2>/dev/null; do sleep 1; done
        rm -f "$base/pid"
    fi
}
