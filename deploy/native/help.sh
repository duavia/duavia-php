language=${DUAVIA_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}}
case "$language" in
    ro*) guide_path=ro/instalare/erori-frecvente ;;
    de*) guide_path=de/installation/fehlerbehebung ;;
    fr*) guide_path=fr/installation/depannage ;;
    es*) guide_path=es/instalacion/errores-frecuentes ;;
    it*) guide_path=it/installazione/errori-frequenti ;;
    *) guide_path=en/getting-started/troubleshooting ;;
esac

guide(){
    printf 'https://duavia.eu/%s/%s/\n' "$guide_path" "$1" >&2
}

report_exit(){
    if [ "$1" -ne 0 ] && [ -n "$issue" ]; then
        case "$issue" in
            native-build|docker-build)
                case "$(uname -m)" in x86_64|aarch64) ;; *) issue=native-architecture ;; esac ;;
        esac
        guide "$issue"
    fi
    exit "$1"
}

response_guide(){
    code=$(printf '%s' "$1" | awk -F'"' '{for(i=2;i<NF;i+=2)if($i=="code"){print $(i+2);exit}}')
    if [ -z "$code" ]; then guide setup-offline; return; fi
    solution=$(awk -v code="$code" -v RS='"' '
        NR%2==0 {word=$0;next}
        /:/ {entry=word;next}
        word==code || (word ~ /-$/ && index(code,word)==1) {print entry;exit}
    ' "$core/locales/admin/installationErrors.json")
    guide "${solution:-setup-request}"
}

setup_request(){
    if reply=$(request "$1" "$2"); then
        printf '%s\n' "$reply"
    else
        result=$?
        if [ -n "$reply" ]; then printf '%s\n' "$reply"; fi
        response_guide "$reply"
        return "$result"
    fi
}

start_compose(){
    if message=$(compose up -d 2>&1 1>&3); then result=0; else result=$?; fi
    if [ -n "$message" ]; then printf '%s\n' "$message" >&2; fi
    case "$message" in
        *'declared as external, but could not be found'*) issue=docker-network ;;
        *'address already in use'*|*'port is already allocated'*) issue=setup-port ;;
        *'Cannot connect to the Docker daemon'*|*'docker.sock'*) issue=docker-daemon ;;
    esac
    return "$result"
} 3>&1
