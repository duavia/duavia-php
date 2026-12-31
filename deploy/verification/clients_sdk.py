import json
import sys
import tempfile
import uuid
from pathlib import Path

from clients_common import base, cache, credentials, environment, execute, record, require, verify
from suite import key, partner

programs = {
    'python': ('client.py', '''
import json
from os import environ as env
from duavia import Duavia
client = Duavia(env['DUAVIA_API_URL'], env['DUAVIA_TOKEN'])
item = client.api_@object_one(external_id=env['EXTERNAL_ID'])
receipt = client.api_@object_update(external_id=env['EXTERNAL_ID'], body=json.loads(env['BODY']),
                                    idempotency_key=env['DUAVIA_IDEMPOTENCY_KEY'])
print(json.dumps([item, receipt]))
'''),
    'php': ('client.php', '''<?php
require 'Duavia.php';
$client = new Duavia(getenv('DUAVIA_API_URL'), getenv('DUAVIA_TOKEN'));
$params = ['external_id' => getenv('EXTERNAL_ID')];
$item = $client->api_@object_one($params);
$params['idempotency_key'] = getenv('DUAVIA_IDEMPOTENCY_KEY');
$params['body'] = json_decode(getenv('BODY'), true, 512, JSON_THROW_ON_ERROR);
echo json_encode([$item, $client->api_@object_update($params)], JSON_THROW_ON_ERROR);
'''),
    'js': ('client.mjs', '''
import { Duavia } from './duavia.mjs'
const env = process.env
const client = new Duavia(env.DUAVIA_API_URL, env.DUAVIA_TOKEN)
const external_id = env.EXTERNAL_ID
const item = await client.api_@object_one({external_id})
const receipt = await client.api_@object_update({external_id, body: JSON.parse(env.BODY),
                                                 idempotency_key: env.DUAVIA_IDEMPOTENCY_KEY})
console.log(JSON.stringify([item, receipt]))
'''),
    'java': ('Client.java', '''
public class Client {
    public static void main(String[] args) throws Exception {
        var client = new Duavia(System.getenv("DUAVIA_API_URL"), System.getenv("DUAVIA_TOKEN"));
        var params = new Duavia.Params();
        params.id = System.getenv("EXTERNAL_ID");
        var item = client.api_@object_one(params);
        params.idempotencyKey = System.getenv("DUAVIA_IDEMPOTENCY_KEY");
        var receipt = client.api_@object_update(params.json(System.getenv("BODY")));
        System.out.println("[" + item + "," + receipt + "]");
    }
}
'''),
    'csharp': ('Program.cs', '''
using System;
using static System.Environment;
var client = new Duavia(GetEnvironmentVariable("DUAVIA_API_URL"), GetEnvironmentVariable("DUAVIA_TOKEN"));
var argsForCall = new Duavia.Params { Id = GetEnvironmentVariable("EXTERNAL_ID") };
var item = await client.api_@object_one(argsForCall);
argsForCall.IdempotencyKey = GetEnvironmentVariable("DUAVIA_IDEMPOTENCY_KEY");
var receipt = await client.api_@object_update(argsForCall.Json(GetEnvironmentVariable("BODY")));
Console.WriteLine("[" + item + "," + receipt + "]");
'''),
}


def build(language, folder, env):
    spec = folder / 'openapi.json'
    spec.write_text(json.dumps(partner('openapi.json')))
    generated = execute([sys.executable, '-m', 'duavia_sdk', spec, language, '--out', folder], base / 'sdk', env)
    require(partner('portal/sdk/' + language).strip() == Path(generated).read_bytes().strip(),
            'Portal and CLI generated different SDKs')
    filename, program = programs[language]
    (folder / filename).write_text(program.replace('@object', key))
    if language == 'java':
        jdk = base / 'jdk/bin'
        execute([jdk / 'javac', 'Duavia.java', filename], folder, env)
        return [jdk / 'java', '-cp', '.', 'Client']
    if language == 'csharp':
        dotnet = base / 'dotnet/dotnet'
        env.update(DOTNET_CLI_HOME=str(cache / 'dotnet-home'), DOTNET_NOLOGO='1',
                   DOTNET_CLI_TELEMETRY_OPTOUT='1', NUGET_PACKAGES=str(cache / 'nuget'))
        (folder / 'Client.csproj').write_text('''<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net10.0</TargetFramework>
    <OutputType>Exe</OutputType>
    <RestoreSources>$(MSBuildProjectDirectory)</RestoreSources>
    <NuGetAudit>false</NuGetAudit>
  </PropertyGroup>
</Project>''')
        execute([dotnet, 'build', '--disable-build-servers', '-o', 'out'], folder, env)
        return [dotnet, 'out/Client.dll']
    return [{'python': sys.executable, 'js': 'node', 'php': 'php'}[language], filename]


def sdk(language):
    env = environment()
    with tempfile.TemporaryDirectory(dir=env['TMPDIR']) as work:
        folder = Path(work)
        args = build(language, folder, env)
        with record(language) as change:
            external = change.pop('external_id')
            env.update(**credentials(), DUAVIA_IDEMPOTENCY_KEY=str(uuid.uuid4()),
                       EXTERNAL_ID=external, BODY=json.dumps(change))
            item, receipt = json.loads(execute(args, folder, env))
            require(item == {'id': external, **change['expected']}, 'Incorrect SDK read')
            verify(receipt, external, change['data'])
