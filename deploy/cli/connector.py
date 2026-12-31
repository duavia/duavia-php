from host import DEPLOY, STATE, fail, store

OPTIONS = ("python",)
SELECTION = STATE / "connector"


def choose(requested, owner):
    if DEPLOY.exists():
        if SELECTION.exists() and SELECTION.read_text().strip() != "python":
            fail("mode", "duavia upgrade")
        return
    store(SELECTION, "python", owner)
