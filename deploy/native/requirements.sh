check_host() (
    issue=host-tools
    trap 'report_exit "$?"' EXIT
    export PATH="$PATH:/usr/sbin:/usr/local/sbin"
    if [ -r /etc/os-release ]; then . /etc/os-release
    elif [ -r /usr/lib/os-release ]; then . /usr/lib/os-release; fi
    printf '%s · %s · %s · %s\n' "${PRETTY_NAME:-$(uname -sm)}" "$edition" "$mode" "$worker"
    case "$language" in
        ro*) missing='Lipsesc sau sunt prea vechi'; install='Instalează ca administrator'; again='Reia comanda după instalare' ;;
        de*) missing='Fehlt oder ist veraltet'; install='Als Administrator installieren'; again='Befehl danach erneut ausführen' ;;
        fr*) missing='Absent ou obsolète'; install='Installer en tant qu’administrateur'; again='Relancer ensuite la commande' ;;
        it*) missing='Mancante o obsoleto'; install='Installa come amministratore'; again='Poi ripeti il comando' ;;
        es*) missing='Falta o está obsoleto'; install='Instala como administrador'; again='Después vuelve a ejecutar el comando' ;;
        *) missing='Missing or outdated'; install='Install as administrator'; again='Run the command again after installation' ;;
    esac
    manager=
    for tool in apt-get dnf yum apk pacman zypper; do
        if command -v "$tool" >/dev/null; then manager=$tool; break; fi
    done
    packages=
    absent=
    need(){
        printf '  %s · %s\n' "$missing" "$2" >&2
        guide "$1"
        shift
        absent=yes
        case "$manager" in
            apt-get) pkg=$2 ;;
            dnf|yum) pkg=$3 ;;
            apk) pkg=$4 ;;
            pacman) pkg=$5 ;;
            zypper) pkg=$6 ;;
            *) pkg= ;;
        esac
        for item in $pkg; do
            case " $packages " in *" $item "*) ;; *) packages="$packages $item" ;; esac
        done
    }
    available(){ command -v "$1" >/dev/null 2>&1; }
    available awk || need host-tools awk mawk gawk gawk gawk gawk
    for tool in openssl curl; do available "$tool" || need host-tools "$tool" "$tool" "$tool" "$tool" "$tool" "$tool"; done
    available flock || need host-tools flock util-linux util-linux util-linux util-linux util-linux
    if [ "$mode" = docker ]; then
        if ! available docker || ! docker compose version >/dev/null 2>&1 || ! docker buildx version >/dev/null 2>&1; then
            need docker-plugins 'Docker Engine + Compose v2 + Buildx · https://docs.docker.com/engine/install/' '' '' 'docker docker-cli-compose docker-cli-buildx' 'docker docker-compose docker-buildx' ''
        elif ! docker info >/dev/null 2>&1; then
            need docker-daemon 'Docker daemon · docker info' '' '' '' '' ''
        fi
    else
        case "$(uname -m)" in x86_64|aarch64) ;; *) need native-architecture 'Duavia Admin requires Linux amd64 or arm64' '' '' '' '' '' ;; esac
        available nginx || need host-tools nginx nginx nginx nginx nginx nginx
        available xmllint || need host-tools xmllint libxml2-utils libxml2 libxml2-utils libxml2 libxml2-tools
        for tool in tar gzip unzip; do available "$tool" || need host-tools "$tool" "$tool" "$tool" "$tool" "$tool" "$tool"; done
        available md5sum || need host-tools md5sum coreutils coreutils coreutils coreutils coreutils
        available "${CC:-cc}" || need c-compiler 'C compiler' gcc gcc 'gcc musl-dev' gcc gcc
        if [ "$worker" = c ]; then
            available make || need host-tools make make make make make make
            available pkg-config || need c-libraries pkg-config pkg-config pkgconf-pkg-config pkgconf pkgconf pkg-config
            library(){
                if ! available pkg-config || ! pkg-config --exists "$1"; then need c-libraries "$@"; fi
            }
            library 'libmariadb >= 3.3' libmariadb-dev mariadb-connector-c-devel mariadb-connector-c-dev mariadb-libs libmariadb-devel
            library 'json-c >= 0.15' libjson-c-dev json-c-devel json-c-dev json-c libjson-c-devel
            library zlib zlib1g-dev zlib-devel zlib-dev zlib zlib-devel
            library libzstd libzstd-dev libzstd-devel zstd-dev zstd libzstd-devel
            library libcurl libcurl4-openssl-dev libcurl-devel curl-dev curl libcurl-devel
            library libcrypto libssl-dev openssl-devel openssl-dev openssl libopenssl-devel
            library libarchive libarchive-dev libarchive-devel libarchive-dev libarchive libarchive-devel
            library libxml-2.0 libxml2-dev 'libxml2-devel xz-devel' libxml2-dev libxml2 libxml2-devel
            library libpcre2-8 libpcre2-dev pcre2-devel pcre2-dev pcre2 pcre2-devel
            library libpq libpq-dev libpq-devel libpq-dev postgresql-libs postgresql-devel
            library odbc unixodbc-dev unixODBC-devel unixodbc-dev unixodbc unixODBC-devel
            library sqlite3 libsqlite3-dev sqlite-devel sqlite-dev sqlite sqlite3-devel
            library gmp libgmp-dev gmp-devel gmp-dev gmp gmp-devel
        else
            if ! available go || { available awk && ! go env GOVERSION | awk -F. '{sub(/^go/,"",$1); if ($1>1 || ($1==1 && $2>=26))ok=1} END{exit !ok}'; }; then
                need go-version 'Go >= 1.26 · https://go.dev/dl/' golang-go golang go go go
            fi
            if [ ! -r /usr/include/sql.h ] && [ ! -r /usr/local/include/sql.h ] && ! (available pkg-config && pkg-config --exists odbc); then
                need go-odbc 'unixODBC headers' unixodbc-dev unixODBC-devel unixodbc-dev unixodbc unixODBC-devel
            fi
        fi
        if [ "$edition" = php ]; then
            available composer || need php-composer 'Composer · https://getcomposer.org/download/' composer composer composer composer php-composer2
            if ! available php || ! php -r 'exit(PHP_VERSION_ID>=70000 && PHP_VERSION_ID<90000 && extension_loaded("pdo_mysql") && extension_loaded("openssl") && extension_loaded("json") ? 0 : 1);'; then
                need php-cli 'PHP 7/8 CLI + PDO MySQL + OpenSSL + JSON' 'php-cli php-mysql' 'php-cli php-mysqlnd' 'php83 php83-pdo_mysql php83-openssl' php 'php8 php8-mysql php8-openssl'
            fi
            fpm=${DUAVIA_FPM:-}
            if [ -z "$fpm" ]; then
                old=$IFS; IFS=:
                for dir in $PATH; do
                    for file in "$dir"/php*-fpm*; do if [ -x "$file" ]; then fpm=$file; break 2; fi; done
                done
                IFS=$old
            fi
            case "$fpm" in *[!A-Za-z0-9._/-]*) fpm= ;; esac
            [ -x "$fpm" ] || need php-fpm PHP-FPM php-fpm php-fpm php83-fpm php-fpm php8-fpm
        elif [ "$edition" = java ]; then
            if ! available javac || ! available java ||
               { available awk && ! javac -version 2>&1 | awk '$2+0>=17{ok=1} END{exit !ok}'; } ||
               { available awk && ! java -version 2>&1 | awk -F'"' '$2+0>=17{ok=1} END{exit !ok}'; }; then
                need java-jdk-maven 'JDK >= 17' openjdk-17-jdk-headless java-17-openjdk-devel openjdk17-jdk jdk17-openjdk java-17-openjdk-devel
            fi
            if ! available mvn || { available awk && ! mvn -v | awk -F'[ .]' '/Apache Maven/{if ($3>3 || ($3==3 && ($4>6 || ($4==6 && $5+0>=3))))ok=1} END{exit !ok}'; }; then
                need java-jdk-maven 'Maven >= 3.6.3' maven maven maven maven maven
            fi
        else
            available npm || need js-node npm npm npm npm npm npm
            include=${NODE_INCLUDE_DIR:-}
            if ! available node || { available awk && ! node -p 'process.versions.node' | awk -F. '($1>22 || ($1==22 && $2>=13)){ok=1} END{exit !ok}'; } ||
               { [ -z "$include" ] && ! include=$(node -p "require('node:path').resolve(process.execPath, '../../include/node')"); }; then
                need js-node 'Node.js >= 22.13 · https://nodejs.org/en/download' nodejs nodejs nodejs nodejs nodejs22
            fi
            available c++ || need js-headers 'C++20' g++ gcc-c++ g++ gcc gcc-c++
            if [ -n "$include" ] && [ ! -r "$include/node.h" ]; then
                need js-headers 'Node.js headers · NODE_INCLUDE_DIR' libnode-dev nodejs-devel nodejs-dev nodejs nodejs22-devel
            fi
        fi
    fi
    if [ "$absent" ]; then
        issue=
        if [ "$packages" ]; then
            args=install
            case "$manager" in apk) args=add ;; pacman) args=-S ;; esac
            printf '%s\n  %s %s%s\n' "$install" "$manager" "$args" "$packages" >&2
        fi
        printf '%s\n' "$again" >&2
        exit 2
    fi
)
