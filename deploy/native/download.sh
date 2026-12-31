archive_valid(){
    printf '%s  %s\n' "$2" "$1" | md5sum -c - >/dev/null
}

fetch_archive(){
    if [ ! -f "$3" ] || ! archive_valid "$3" "$2"; then
        curl --proto '=https' -fsSL --retry 3 "$1" -o "$work/download"
        archive_valid "$work/download" "$2"
        mv -f "$work/download" "$3"
    fi
}
