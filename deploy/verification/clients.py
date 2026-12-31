import json
import socket
import subprocess
from urllib.request import Request, urlopen

from clients_common import base, cache, environment, require, service
from clients_examples import examples
from clients_mcp import mcp
from clients_sdk import sdk
from suite import admin, key, until


def model_request(origin, action, settings):
    request = Request(origin + '/api/' + action, data=json.dumps(settings).encode(),
                      headers={'Content-Type': 'application/json'}, method='DELETE' if action == 'delete' else 'POST')
    with urlopen(request, timeout=30) as response:
        if action == 'create':
            require(json.load(response)['status'] == 'success', 'Ollama model configuration failed')


def create_model(origin, name):
    template = '''{{ if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}{{ range .Messages }}<|im_start|>{{ .Role }}
{{ .Content }}<|im_end|>
{{ end }}<|im_start|>assistant
<think>

</think>

'''
    model_request(origin, 'create', {'model': name, 'from': 'qwen3:4b', 'template': template, 'stream': False,
                                     'parameters': {'temperature': 0, 'seed': 1, 'num_predict': 384}})


def assistant():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        address = '127.0.0.1:' + str(sock.getsockname()[1])
        model = 'duavia-verify-qwen3-4b:' + str(sock.getsockname()[1])
    origin = 'http://' + address
    home = base / 'ollama-home'
    env = environment(OLLAMA_HOST=address, OLLAMA_MODELS=str(cache / 'models'), OLLAMA_NO_CLOUD='1',
                      OLLAMA_NUM_PARALLEL='1', OLLAMA_CONTEXT_LENGTH='4096', OLLAMA_GO_TEMPLATE='1')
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
        require(any(entry['name'] == 'qwen3:4b' for entry in models), 'Missing Qwen3 4B model')
        require(admin('aiSettings')['connected'] is False, 'AI provider already configured')
        create_model(origin, model)
        try:
            config = dict(provider='Ollama', origin=origin, model=model)
            require(admin('aiSettings', dict(apiKey='', **config)) == dict(connected=True, **config),
                    'Unexpected AI provider')
            prompt = ('Vreau un obiect intern numit eticheta, fără partener și fără reguli de proprietate. '
                      f'Obiectul permite doar citirea câmpului label din tabelul {key}. Cheia primară este id.')
            proposal = admin('aiSuggest', dict(language='ro', tables=[key], description=prompt))['proposal']
            require(proposal['root'] == key and proposal['identity'] == ['id']
                    and proposal['fields'] == [dict(key='label', source=key + '.label')]
                    and proposal['partner'] == '' and proposal['ownership'] == dict(mode='none', source='', lookup='')
                    and not proposal['relations'], 'Incorrect AI proposal')
        finally:
            try:
                require(admin('aiSettings', {'apiKey': ''})['connected'] is False, 'AI cleanup failed')
            finally:
                model_request(origin, 'delete', {'model': model})


def run(name):
    if name.startswith('sdk'):
        sdk(name[3:].lower())
    else:
        {'examples': examples, 'mcp': mcp, 'assistant': assistant}[name]()
