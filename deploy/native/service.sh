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
    mkdir -p "$state"
    if [ -f "$state/config" ]; then [ -f "$base/master" ]; fi
    if [ ! -f "$base/master" ]; then openssl rand -out "$base/master" 32; fi
    if [ ! -f "$state/cli" ]; then openssl rand -hex 48 >"$state/cli"; fi
    printf 'X-Duavia-CLI: %s\n' "$(cat "$state/cli")" >"$base/cli-header"
    if [ ! -f "$state/server.crt" ]; then
        openssl req -new -x509 -nodes -days 3650 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
            -subj /CN=localhost -addext subjectAltName=DNS:localhost,IP:127.0.0.1 \
            -keyout "$state/server.key" -out "$state/server.crt"
    fi
    if [ "$mode" = docker ]; then
        if [ "$edition" = php ]; then
            docker build --target native-php -f deploy/Dockerfile --build-arg "CONNECTOR=$worker" -t "duavia-php:$worker" .
        else
            CONNECTOR=$worker docker buildx bake native-js
        fi
        sed -e "s#image: ghcr.io/duavia/duavia:main#image: duavia-$edition:$worker\n    pull_policy: never#" \
            -e '/PYTHONDONTWRITEBYTECODE/d' "$core/deploy/compose.yaml" >"$base/compose.yaml"
        printf 'DUAVIA_UID=%s\nDUAVIA_GID=%s\n' "$uid" "$gid" >"$base/.env"
        if [ -n "${DUAVIA_NETWORK:-}" ]; then
            case "$DUAVIA_NETWORK" in *[!A-Za-z0-9._-]*) exit 2 ;; esac
            printf 'DUAVIA_NETWORK=%s\nDUAVIA_EXTERNAL_NETWORK=true\n' "$DUAVIA_NETWORK" >>"$base/.env"
        fi
    else
        (umask 022; build_native)
    fi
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
    (cd "$core/admin"; npm install --prefer-offline --no-fund --no-audit --include=dev; npm run build)
    cp -R "$core/admin/dist" "$build/duavia/static"
    if [ "$edition" = php ]; then
        cp -R runtime/duavia/web "$build/duavia/web"
        (cd "$build/duavia/web"; composer install --no-dev --no-interaction --prefer-dist --no-progress)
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
export PATH="$base/native/bin:$base/native/tools/node_modules/.bin:$PATH"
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
    if [ "$mode" = docker ]; then compose up -d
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
