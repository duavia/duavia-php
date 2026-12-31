import hashlib
import socket
from .db import HOME


def publish(scope):
    name = hashlib.md5(scope.encode()).hexdigest()
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
        sender.setblocking(False)
        for listener in HOME.glob('sse-' + name + '-*'):
            try:
                sender.sendto(b'1', str(listener))
            except (FileNotFoundError, ConnectionRefusedError):
                listener.unlink(missing_ok=True)
            except BlockingIOError:
                continue
