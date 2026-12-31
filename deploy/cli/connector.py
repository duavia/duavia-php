import os
import subprocess
import tempfile
import zipfile
from pathlib import Path
from host import BASE, CLI, DEPLOY, STATE, VENV, available, fail, store
from messages import msg

OPTIONS = ("python", "go", "c")
SELECTION = STATE / "connector"


def selected():
    choice = SELECTION.read_text().strip() if SELECTION.exists() else "python"
    if choice not in OPTIONS:
        fail("invalid", choice)
    return choice


def choose(requested, owner):
    if DEPLOY.exists():
        if requested and requested != selected():
            fail("mode", selected())
        return
    choice = requested or input(msg("connector") + " [python] (python/go/c) > ").strip().lower() or "python"
    if choice not in OPTIONS:
        fail("invalid", choice)
    store(SELECTION, choice, owner)


def compile_connector():
    choice = selected()
    if choice == "python":
        return
    binary = "duavia-cdc-" + choice
    tools = ("go",) if choice == "go" else ("cc", "make", "pkg-config")
    for tool in tools:
        if not available(tool):
            fail("missing", tool)
    if choice == "c":
        for package in ("libmariadb", "json-c", "zlib", "libzstd", "libcurl", "libcrypto"):
            if subprocess.run(["pkg-config", "--exists", package]).returncode:
                fail("missing", package)
    with tempfile.TemporaryDirectory(dir=BASE) as folder, zipfile.ZipFile(CLI) as archive:
        prefix = "connector/" + choice + "/"
        root = Path(folder)
        for entry in archive.namelist():
            if entry.startswith(prefix) and not entry.endswith("/"):
                (root / Path(entry).name).write_bytes(archive.read(entry))
        if choice == "go":
            subprocess.run(["go", "build", "-mod=readonly", "-trimpath", "-o", binary, "."],
                           env=dict(os.environ, CGO_ENABLED="0"), cwd=root, check=True)
        else:
            subprocess.run(["make", binary], cwd=root, check=True)
        store(VENV / "bin" / binary, (root / binary).read_bytes(), mode=0o755)
