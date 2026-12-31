import hashlib
import json
import secrets
from dataclasses import dataclass

from .db import Fault

def random_id():
    return secrets.token_urlsafe(32)


def digest(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 256:
        raise Fault(401, "session")
    return hashlib.md5(value.encode()).digest()


@dataclass(frozen=True)
class Actor:
    admin: str
    scope: str
    login: str
    roles: frozenset[str]

    def require(self, role, global_access=False):
        if global_access and self.scope != "default" or not self.roles.intersection({"Admin", role}):
            raise Fault(403, "permission")


def audit(cur, scope, login, operation, resource, result="ok", correlation=None, changes=None):
    cur.execute("""INSERT INTO ixl_audit(scope_id,actor,operation,resource,result,correlation_id,changes)
                   VALUES(%s,%s,%s,%s,%s,%s,%s)""", (scope, login, operation, resource, result,
                correlation or random_id(), json.dumps(changes, default=str) if changes else None))
