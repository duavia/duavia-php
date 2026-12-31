import json
import subprocess
import tempfile
import uuid
from pathlib import Path

from clients_common import base, credentials, environment, execute, read, record, require, service
from suite import key, until


def examples():
    root = base / 'containers'
    with tempfile.TemporaryDirectory(dir=root) as work:
        socket = Path(work) / 'podman.sock'
        endpoint = 'unix://' + str(socket)
        env = environment(XDG_RUNTIME_DIR=str(root), CONTAINERS_CONF=str(root / 'containers.conf'),
                          CONTAINERS_STORAGE_CONF=str(root / 'storage.conf'))
        with service(['podman', 'system', 'service', '--time=0', endpoint],
                     root, env, stdout=subprocess.DEVNULL) as engine:
            def available():
                require(engine.poll() is None, 'Rootless Podman startup failed')
                return socket.is_socket()

            until(available, seconds=15)
            project = 'duavia_verify_examples'
            network = project + '_net'
            overlay = Path(work) / 'network.yaml'
            overlay.write_text(f'networks:\n  default:\n    external: true\n    name: {network}\n')
            compose = [base / 'docker-compose', '--project-name', project, '-f', 'compose.yaml', '-f', overlay]
            env.update(DOCKER_HOST=endpoint, DOCKER_CONFIG=work, COMPOSE_DISABLE_ENV_FILE='1',
                       DUAVIA_OBJECT=key, DUAVIA_IDEMPOTENCY_KEY=str(uuid.uuid4()), **credentials())

            def example(action, payload=None):
                name = project + '_partner'
                args = [*compose, 'run', '--name', name, '--no-deps', '-T', 'partner', action]
                try:
                    return execute(args, base / 'examples', env, payload)
                finally:
                    execute(['podman', 'rm', '--force', '--ignore', name], root, env)

            execute(['podman', 'network', 'create', '--disable-dns', network], root, env)
            try:
                require('OpenAPI contract verified.' in example('contract'), 'Compose contract failed')
                with record('examples') as change:
                    external = change['external_id']
                    items = [json.loads(line) for line in example('read').splitlines()]
                    require({'id': external, **change['expected']} in items, 'Compose read failed')
                    payload = json.dumps(change)
                    require('Allowed by the simulator.' in example('review', payload), 'Compose review failed')
                    require(read(external)['label'] == change['expected']['label'], 'Review changed record')
                    output = example('update', payload).splitlines()
                    require(output[0].startswith('Request ID: ') and output[-1] == 'Applied.', 'Compose update failed')
                    env['DUAVIA_REQUEST_ID'] = output[0].removeprefix('Request ID: ')
                    require(example('wait') == 'Applied.', 'Compose request failed')
                    require(read(external) == {'id': external, **change['data']}, 'Incorrect Compose update')
            finally:
                execute(['podman', 'network', 'rm', network], root, env)
