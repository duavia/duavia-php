# Duavia distribution

Only an authorized maintainer can start the [distribution workflow](https://github.com/duavia/duavia-php/actions/workflows/image.yml) manually on `main`. Publishing requires prior approval. Repository pushes and pull requests do not publish artifacts.

## Packaging

The PHP-FPM, Java Spring Boot and JavaScript APIs are packaged independently. Only the JavaScript edition requires Node.js 22.13+ and npm. All three build the React Admin Center with native esbuild, which runs without Node.js or npm.

The source package includes separate C and Go build paths. With `--connector c`, the shell launcher builds the coordinator, setup, recovery and standards tools from `runtime/c` and the worker from `connector/c`. This path needs neither Go nor Python. With `--connector go`, it builds the corresponding programs from `runtime/native` and `connector/go` without Python. Both engines validate Peppol documents with native SaxonC-HE.

For native C on Linux, run `sh duavia doctor --native --connector c` in the edition checkout. Install the [required packages](operations.md#select-a-host) before continuing. The launcher checks dependencies again before installation and upgrades. For Docker, use `--docker` and keep the selected edition and connector image available for [recovery](operations.md#backup-restore-and-rotation).

The optional Python builds run `python deploy/standards.py runtime/duavia/standards` from the source tree or its equivalent in the image. Install `saxonche==13.1.1` in the build environment first. This step bundles the [document schemas](../contracts/README.md#industry-formats) and compiles the CEN and Peppol rules to XSLT. Build machines need HTTPS access to the publishers and source archives. Runtime validation is local.

The read-only job builds one OCI index for Linux on amd64 and arm64 from `deploy/Dockerfile`. The image carries the source revision. The same job builds Admin, embeds the SQL migrations, contracts and static files in a Python wheel, and puts that wheel and the digest-pinned Compose file inside the CLI zip application. The shell launcher delegates to this embedded CLI only for the Python option.

The job scans source dependencies and each platform image using [Syft](https://oss.anchore.com/docs/guides/sbom/scan-targets/). The distribution includes three SPDX inventories, `licenses.csv`, `LICENSE` and `NOTICE`. Rows reported as `NOASSERTION` or lacking a declared license need a separate license review.

The publishing job receives immutable build artifacts without checking out source code. It signs the CLI, Compose file and build record through [Sigstore](https://docs.sigstore.dev/quickstart/quickstart-cosign/) using the workflow's short-lived GitHub identity. It transfers the image index and installation package to GHCR using [ORAS](https://oras.land/docs/commands/oras_cp/). The workflow summary lists the revision and both registry digests.

An organization owner must enable public visibility for both packages after the first approved publication. Do not treat the commands below as evidence that publication or anonymous access has been confirmed.

## Retrieve and verify

Use a clean directory, ORAS 1.2 or newer and Cosign 3 or newer on the Linux host. To install a specific approved build, replace `:main` on the distribution reference with `@` followed by the distribution digest from the workflow summary.

```sh
oras pull ghcr.io/duavia/distribution:main
cosign verify-blob --bundle duavia.sigstore.json \
  --certificate-identity https://github.com/duavia/duavia-php/.github/workflows/image.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com duavia
```

Continue only if Cosign reports successful verification. Repeat the verification for `compose.yaml` and `build.json` using the respective `.sigstore.json` bundles before using those standalone files. The bundles include certificates and transparency evidence. Compare the signed build record with the GitHub run and the image digest referenced by the signed Compose file. The signed CLI already contains its own Compose file.

```sh
sudo install -m 0755 duavia /usr/local/bin/duavia
sudo install -d -m 0700 /opt/duavia
sudo duavia install
```

The installer must have access to the selected distribution's runtime dependencies during installation. Keep a verified copy of the signed package and the exact image digest for recovery.
