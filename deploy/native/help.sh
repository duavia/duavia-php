language=${DUAVIA_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}}
lang_option=
lang_value=
for arg in "$@"; do
    shift
    if [ "$lang_option" = next ]; then
        lang_value=$arg
        lang_option=set
    else
        case "$arg" in
            --lang) lang_option=next ;;
            --lang=*) lang_option=set; lang_value=${arg#*=} ;;
            *) set -- "$@" "$arg" ;;
        esac
    fi
done
if [ "$lang_option" = set ]; then
    case "$lang_value" in
        en|ro|de|fr|es|it) language=$lang_value; export DUAVIA_LANG="$language" ;;
        *) lang_option=invalid ;;
    esac
fi
case "$language" in
    [Rr][Oo]*) language=ro; guide_path=ro/instalare/erori-frecvente ;;
    [Dd][Ee]*) language=de; guide_path=de/installation/fehlerbehebung ;;
    [Ff][Rr]*) language=fr; guide_path=fr/installation/depannage ;;
    [Ee][Ss]*) language=es; guide_path=es/instalacion/errores-frecuentes ;;
    [Ii][Tt]*) language=it; guide_path=it/installazione/errori-frequenti ;;
    *) language=en; guide_path=en/getting-started/troubleshooting ;;
esac

guide(){
    printf 'https://duavia.eu/%s/%s/\n' "$guide_path" "$1" >&2
}

catalog_issue(){
    if ! command -v awk >/dev/null 2>&1; then issue=host-tools; return; fi
    if ! mapped=$(awk -v code="$1" -v RS='"' '
        NR%2==0 {word=$0;next}
        /:/ {entry=word;next}
        word==code || (word ~ /-$/ && index(code,word)==1) {print entry;exit}
    ' "$core/locales/admin/installationErrors.json"); then
        issue=installer-files
        return
    fi
    case "$mapped" in
        '') ;;
        *[!a-z0-9-]*) issue=installer-files ;;
        *) issue=$mapped ;;
    esac
}

require_tools(){
    for tool in "$@"; do
        if ! command -v "$tool" >/dev/null 2>&1; then printf '%s\n' "$tool" >&2; exit 127; fi
    done
}

report_exit(){
    if [ "$1" -ne 0 ] && [ -n "$issue" ]; then guide "$issue"; fi
    exit "$1"
}

case "$lang_option" in
    next|invalid)
        printf '%s\n' '--lang en|ro|de|fr|es|it' >&2
        guide installer-options
        exit 2 ;;
esac
