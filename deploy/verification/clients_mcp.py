import json
import select
import subprocess
import sys
import uuid

from clients_common import base, environment, read, record, require, service, verify
from suite import api, ctx, key


def mcp():
    env = environment(DUAVIA_TOKEN=ctx['bearer'], DUAVIA_MCP_URL=api + '/api/mcp')
    with service([sys.executable, '-m', 'duavia_mcp'], base / 'mcp', env,
                 stdin=subprocess.PIPE, stdout=subprocess.PIPE) as bridge:
        def send(**message):
            bridge.stdin.write((json.dumps(dict(jsonrpc='2.0', **message)) + '\n').encode())
            bridge.stdin.flush()

        def receive():
            require(select.select([bridge.stdout], [], [], 40)[0], 'MCP response timed out')
            message = json.loads(bridge.stdout.readline())
            require(message['jsonrpc'] == '2.0', 'Invalid MCP response')
            return message

        def response(identifier):
            message = receive()
            require(message['id'] == identifier and 'result' in message, 'MCP request failed')
            return message['result']

        protocol = '2025-11-25'
        send(id=1, method='initialize', params=dict(protocolVersion=protocol,
             capabilities={'elicitation': {'form': {}}}, clientInfo=dict(name='Duavia', version='1')))
        initialized = response(1)
        require(initialized['protocolVersion'] == protocol and 'tools' in initialized['capabilities'],
                'MCP initialization failed')
        send(method='notifications/initialized')
        send(id=2, method='tools/list', params={})
        tools = {tool['name']: tool['annotations']['readOnlyHint'] for tool in response(2)['tools']}
        one, update = key + '.one', key + '.update'
        require(tools[one] is True and tools[update] is False, 'Incorrect MCP tools')
        with record('mcp') as change:
            external = change['external_id']
            send(id=3, method='tools/call', params=dict(name=one, arguments={'external_id': external}))
            item = response(3)
            expected = {'id': external, **change['expected']}
            require(item['isError'] is False and item['structuredContent'] == expected, 'Incorrect MCP read')
            change['idempotency_key'] = str(uuid.uuid4())
            for identifier, action in ((4, 'decline'), (5, 'accept')):
                send(id=identifier, method='tools/call', params=dict(name=update, arguments=change))
                prompt = receive()
                require(prompt['method'] == 'elicitation/create' and update in prompt['params']['message']
                        and external in prompt['params']['message'], 'Missing MCP approval')
                send(id=prompt['id'], result=dict(action=action, content={'confirm': action == 'accept'}))
                if action == 'decline':
                    refusal = receive()
                    require(refusal['id'] == identifier and refusal['error']['code'] == -32000
                            and read(external) == expected, 'MCP decline failed')
            result = response(5)
            require(result['isError'] is False, 'MCP write failed')
            verify(result['structuredContent'], external, change['data'])
