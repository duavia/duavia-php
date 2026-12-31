import json
import socket
import subprocess
from urllib.request import urlopen

from clients_common import base, cache, environment, require, service
from clients_examples import examples
from clients_mcp import mcp
from clients_sdk import sdk
from suite import admin, key, until


def assistant():
    model = 'qwen3:4b'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        address = '127.0.0.1:' + str(sock.getsockname()[1])
    origin = 'http://' + address
    home = base / 'ollama-home'
    env = environment(OLLAMA_HOST=address, OLLAMA_MODELS=str(cache / 'models'), OLLAMA_NO_CLOUD='1',
                      OLLAMA_NUM_PARALLEL='1', OLLAMA_CONTEXT_LENGTH='16384')
    env['HOME'] = str(home)
    with service([base / 'ollama/bin/ollama', 'serve'], home, env, stdout=subprocess.DEVNULL) as server:
        def available():
            require(server.poll() is None, 'Ollama startup failed')
            try:
                with urlopen(origin + '/api/tags', timeout=2) as response:
                    return json.load(response)
            except OSError:
                return None

        models = until(available, seconds=15)['models']
        require(any(entry['name'] == model for entry in models), 'Missing Qwen3 4B model')
        require(admin('aiSettings')['connected'] is False, 'AI provider already configured')
        try:
            config = dict(provider='Ollama', origin=origin, model=model)
            require(admin('aiSettings', dict(apiKey='', **config)) == dict(connected=True, **config),
                    'Unexpected AI provider')
            prompt = (f'Vreau un obiect numit eticheta, cu acces doar la citire, care să afișeze câmpul '
                      f'label din tabelul {key}. Cheia primară este id.')
            proposal = admin('aiSuggest', dict(language='ro', tables=[key], description=prompt))['proposal']
            require(proposal['root'] == key and proposal['identity'] == ['id']
                    and proposal['fields'] == [dict(key='label', source=key + '.label')]
                    and proposal['partner'] == '' and not proposal['relations'], 'Incorrect AI proposal')
        finally:
            require(admin('aiSettings', {'apiKey': ''})['connected'] is False, 'AI cleanup failed')


def run(name):
    if name.startswith('sdk'):
        sdk(name[3:].lower())
    else:
        {'examples': examples, 'mcp': mcp, 'assistant': assistant}[name]()
