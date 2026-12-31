#!/bin/sh
set -eu
worker=$1
out=$2
mkdir -p "$out/bin" "$out/duavia"
"${CC:-cc}" -O2 deploy/native/web-odbc.c -o "$out/duavia/web-odbc" -lodbc
npm install --prefix "$out/tools" --prefer-offline --no-audit --no-fund --ignore-scripts xslt3@2.7.0
export PATH="$out/tools/node_modules/.bin:$PATH"
case "$worker" in
    c)
        make -C runtime/c
        install -m 755 runtime/c/duavia-service runtime/c/duavia-recovery "$out/bin/"
        runtime/c/duavia-standards "$out/duavia/standards"
        make -C connector/c duavia-cdc-c
        install -m 755 connector/c/duavia-cdc-c "$out/bin/" ;;
    go)
        (
            cd runtime/native
            CGO_ENABLED=1 go build -mod=readonly -trimpath -o "$out/bin/duavia-service" .
            CGO_ENABLED=1 go build -mod=readonly -trimpath -o "$out/bin/duavia-recovery" ./cmd/recovery
            go run -mod=readonly ./cmd/standards "$out/duavia/standards"
        )
        (cd connector/go && CGO_ENABLED=0 go build -mod=readonly -trimpath -o "$out/bin/duavia-cdc-go" .) ;;
    *) exit 2 ;;
esac
cp -R runtime/sql contracts runtime/duavia/portal "$out/duavia/"
