import re
import subprocess
from pathlib import Path


catalog = (
    'locales/admin/installationHelp.ts', 'locales/admin/installationErrors.json',
    'locales/admin/documentation.ts', 'deploy/native/help.sh',
    'deploy/cli/messages.py', 'deploy/cli/troubleshooting.py',
)


def git(folder, *args, data=None):
    return subprocess.run(['git', *args], cwd=folder, input=data, text=True, capture_output=True,
                          timeout=35, check=True).stdout.strip()


def checkout(folder, repo, revision, files):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.resolve() != folder:
        raise ValueError('invalid guide cache')
    if not (folder / '.git').exists():
        git(folder, 'init', '-q', '-b', 'main')
        git(folder, 'remote', 'add', 'origin', 'https://github.com/duavia/duavia-' + repo + '.git')
    git(folder, 'sparse-checkout', 'set', '--no-cone', '--stdin',
        data=''.join('/' + item + '\n' for item in files))
    if repo != 'core' or git(folder, 'for-each-ref', '--format=%(objectname)', 'refs/heads/main') != revision:
        git(folder, 'fetch', '-q', '--no-tags', '--no-recurse-submodules', '--depth=1',
            '--filter=blob:none', 'origin', revision)
        git(folder, 'checkout', '-q', '-B', 'main', 'FETCH_HEAD')
    for name in files:
        path = folder / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError('missing guide source')
    if git(folder, 'diff', '--name-only', 'HEAD', '--', *files):
        raise ValueError('modified guide source')


def roots():
    paths = {'php': str(Path(__file__).resolve().parents[2])}
    for edition in ('js', 'java'):
        source = Path.home() / 'cache/verification/guides' / edition
        checkout(source, edition, 'refs/heads/main', ('duavia',))
        mode, kind, revision, name = git(source, 'ls-tree', 'HEAD', '--', 'core').split()
        if (mode, kind, name) != ('160000', 'commit', 'core') or not re.fullmatch('[a-f0-9]{40}', revision):
            raise ValueError('invalid core revision')
        checkout(source / 'core', 'core', revision, catalog)
        if git(source / 'core', 'rev-parse', 'HEAD') != revision:
            raise ValueError('wrong core revision')
        paths[edition] = str(source)
        print('guides', edition, git(source, 'rev-parse', '--short', 'HEAD'), revision[:7], flush=True)
    return paths
