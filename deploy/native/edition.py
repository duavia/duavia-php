#!/usr/bin/env python3
import argparse
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import zipapp
from pathlib import Path


SQL = ("schema.sql", "admin.sql", "cdc.sql", "business_logic.sql", "reconciliation.sql", "source_cdc.sql", "legacy.sql")
ADMIN = ("index.html", "package.json", "tsconfig.json", "vite.config.ts",
         "src/*.css", "src/*.ts", "src/*.tsx")
WEB = ("package.json", "package-lock.json", "*.mjs", "*.cjs", "*.js", "*.conf")
STANDARDS = ("epcis-2.0.json", "oneroster-*.json", "epcis/*.xsd", "fhir/*.xsd",
             "fhir/*.json", "iso/schemas.zip", "peppol/*.xsl", "peppol/*.sch",
             "peppol/xsd/common/*.xsd", "peppol/xsd/maindoc/*.xsd")


def collect(source, target, patterns, exclude=()):
    for pattern in patterns:
        for path in source.glob(pattern):
            if path.name.startswith(".") or path.name in exclude or not path.is_file():
                continue
            if path.resolve() != path:
                raise ValueError(f"Unexpected symlink in sources: {path}")
            destination = target / path.relative_to(source)
            destination.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(path, destination)
        if "*" not in pattern and not (target / pattern).is_file():
            raise FileNotFoundError(source / pattern)


def installer(core, cli, mode):
    collect(core / "deploy/cli", cli, ("*.py",), exclude=("web_runtime.py",))
    collect(ROOT, cli, ("web_runtime.py",))
    compose = (core / "deploy/compose.yaml").read_text(encoding="utf-8")
    image = "    image: ghcr.io/duavia/duavia:main\n"
    if compose.count(image) != 1:
        raise ValueError("Unexpected core compose image")
    local = f"    image: duavia-{EDITION}:local\n    pull_policy: never\n"
    (cli / "compose.yaml").write_text(compose.replace(image, local), encoding="utf-8")
    if mode == "docker":
        collect(core / "runtime/sql", cli / "duavia/sql", SQL)


def assets(core, workspace, package, run):
    admin = workspace / "admin"
    collect(core / "admin", admin, ADMIN)
    collect(core / "locales/admin", workspace / "locales/admin", ("*.ts",))
    run(admin, "npm", "install", "--prefer-offline", "--no-audit", "--no-fund", "--include=dev")
    run(admin, "npm", "run", "build")
    (admin / "dist").rename(package / "static")
    web = package / "web"
    run(core, os.environ.get("CC", "cc"), "-O2", "deploy/native/web-odbc.c", "-o", package / "web-odbc", "-lodbc")
    if EDITION == "java":
        run(ROOT, "mvn", "-B", "-ntp", "-Dmaven.test.skip=true", "-f", "web/pom.xml", "package")
        collect(ROOT / "web", web, ("nginx.conf",))
        shutil.copyfile(ROOT / "web/target/duavia.jar", web / "duavia.jar")
        return
    collect(ROOT / "web", web, WEB)
    run(web, "npm", "ci", "--omit=dev", "--prefer-offline", "--no-audit", "--no-fund")
    (web / "package-lock.json").unlink()
    modules = web / "node_modules"
    for path in modules.rglob("*"):
        if path.is_symlink() and not path.resolve().is_relative_to(modules):
            path.unlink()


def wheel(core, workspace, cli, standards):
    env = dict(os.environ, TMPDIR=str(workspace), PYTHONDONTWRITEBYTECODE="1")

    def run(cwd, *args):
        subprocess.run(args, cwd=cwd, env=env, check=True)

    runtime = workspace / "runtime"
    package = runtime / "duavia"
    collect(core / "runtime", runtime, ("pyproject.toml",))
    collect(core / "runtime/duavia", package, ("*.py",), exclude=("web_runtime.py",))
    collect(core / "runtime/duavia/connectors", package / "connectors", ("*.py",))
    collect(cli, package, ("web_runtime.py",))
    collect(core / "runtime/sql", package / "sql", SQL)
    collect(core / "contracts", package / "contracts", ("*.json",))
    collect(core / "runtime/duavia/portal", package / "portal", ("*.html", "*.mjs", "*.css"))
    assets(core, workspace, package, run)
    if standards is None:
        collect(core / "deploy", workspace / "deploy", ("standards*.py",))
        run(workspace, sys.executable, "deploy/standards.py", package / "standards")
    else:
        collect(standards.resolve(), package / "standards", STANDARDS)

    metadata = runtime / "pyproject.toml"
    content = metadata.read_text(encoding="utf-8")
    if '"web/vendor/**/*"' not in content:
        raise ValueError("Unexpected core package data")
    assets_pattern = '"web-odbc","web/node_modules/**/*"' if EDITION == "js" else '"web-odbc"'
    metadata.write_text(content.replace('"web/vendor/**/*"', assets_pattern), encoding="utf-8")
    platform = sysconfig.get_platform().replace("-", "_").replace(".", "_")
    (runtime / "setup.cfg").write_text(f"[bdist_wheel]\nplat_name = {platform}\n", encoding="utf-8")
    run(workspace, sys.executable, "-m", "build", "--wheel", "--outdir", runtime / "dist", runtime)
    artifact, = (runtime / "dist").glob("duavia-*.whl")
    artifact.rename(cli / artifact.name)


def main(root, edition):
    global ROOT, EDITION
    ROOT, EDITION = root, edition
    parser = argparse.ArgumentParser(description=f"Build the Duavia {edition} Linux installer")
    parser.add_argument("--core", type=Path, default=ROOT / "core")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/duavia")
    parser.add_argument("--mode", choices=("native", "docker"), default="native")
    parser.add_argument("--standards", type=Path)
    options = parser.parse_args()
    core = options.core.resolve()
    output = options.output.resolve()
    if sys.version_info < (3, 11) or not sys.platform.startswith("linux"):
        parser.error("Linux and Python 3.11+ required")
    if output.is_relative_to(core) or output.is_relative_to(ROOT / "web"):
        parser.error("--output must be outside core and web")
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=f".duavia-{edition}-") as directory:
        workspace = Path(directory)
        cli = workspace / "deploy/cli"
        installer(core, cli, options.mode)
        if options.mode == "native":
            wheel(core, workspace, cli, options.standards)
        archive = workspace / "duavia"
        zipapp.create_archive(cli, archive, interpreter="/usr/bin/env python3", compressed=True)
        output.parent.mkdir(exist_ok=True, parents=True)
        subprocess.run(["sh", core / "deploy/native/package.sh", edition, archive, output, core],
                       check=True, cwd=ROOT)
    print(output)
