<?php
declare(strict_types=1);

require_once __DIR__.'/index.php';
require_once __DIR__.'/designer.php';
require_once __DIR__.'/rest.php';
require_once __DIR__.'/openai.php';
require_once __DIR__.'/api.php';

set_exception_handler(static function (Throwable $error) {
    if ($error instanceof PDOException && $error->getCode() === '23000') fail(409,'constraint');
    error_log('Duavia '.get_class($error).' '.basename($error->getFile()).' '.$error->getLine());
    fail(503);
});

function work(string $command, array $params)
{
    $message = json_encode([$command,$params],JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PRESERVE_ZERO_FRACTION,256);
    if ($message === false) fail(400,'invalid-json');
    $message .= "\n";
    if (strlen($message)>16777216) fail(413,'limit');
    $file = $command==='network' ? '/network.sock' : '/jobs.sock';
    $socket = @stream_socket_client('unix://'.getenv('DUAVIA_HOME').$file,$code,$error,5);
    if (!$socket) fail(503,$command==='network' ? 'network-offline' : 'unavailable');
    stream_set_timeout($socket,285);
    $offset = 0;
    while ($offset < strlen($message)) {
        $n = fwrite($socket,substr($message,$offset));
        if (!$n) fail(503);
        $offset += $n;
    }
    $reply = json_decode(stream_get_contents($socket),false,256);
    fclose($socket);
    if (!is_array($reply) || count($reply)!==2 || !is_int($reply[0])) fail(503);
    if ($reply[0] !== 200) fail($reply[0],$reply[1]);
    return $reply[1];
}

function requestObject(string $raw)
{
    $result = json_decode($raw,false,128);
    if (!is_object($result)) fail(400,'invalid-body');
    return $result;
}

function installation(string $path, string $raw, string $origin)
{
    $home = getenv('DUAVIA_HOME');
    if (!in_array($origin,['https://localhost:8080','https://127.0.0.1:8080','https://localhost','https://127.0.0.1'],true)) {
        fail(404,'not-found');
    }
    if (!preg_match('#^/setup/(cli/)?([a-z]+)$#D',$path,$parts)) fail(404,'not-found');
    if ($_SERVER['REQUEST_METHOD'] !== 'POST') fail(405,'http-error');
    $data = requestObject($raw);
    if ($parts[1] !== '') {
        if (isset($_SERVER['HTTP_ORIGIN']) || !is_file($home.'/cli') ||
            !hash_equals(trim(file_get_contents($home.'/cli')),$_SERVER['HTTP_X_DUAVIA_CLI'] ?? '')) fail(403,'invalid-cli');
        sendJson(work('maintenance',[$parts[2],$data]));
    }
    if (is_file($home.'/config')) fail(404,'not-found');
    if (!is_file($home.'/token')) fail(404,'missing-token');
    if (($_SERVER['HTTP_ORIGIN'] ?? '') !== $origin) fail(403,'invalid-origin');
    if (!isset($data->token) || !is_string($data->token) ||
        !hash_equals(trim(file_get_contents($home.'/token')),$data->token)) fail(403,'invalid-token');
    if (time()-filemtime($home.'/token')>900) fail(403,'expired-token');
    unset($data->token);
    if (!empty($data->mysqlDsn) && !extension_loaded('pdo_odbc')) fail(422,'mysql-pdo-odbc');
    sendJson(work('install',[$parts[2],$data]));
}

$origin = 'https://'.($_SERVER['HTTP_HOST'] ?? '');
$path = $_SERVER['DOCUMENT_URI'];
$method = $_SERVER['REQUEST_METHOD'];
if ($method==='GET' && $path==='/setup/') $path='/setup';
if (isset($_SERVER['HTTP_CONTENT_ENCODING'])) fail(415,'unsupported-encoding');
$raw = file_get_contents('php://input');
if (strlen($raw)>1048576) fail(413,'limit');
if (strpos($path,'/setup/')===0) installation($path,$raw,$origin);
if ($path==='/setup') {
    if (!in_array($origin,['https://localhost:8080','https://127.0.0.1:8080'],true) ||
        is_file(getenv('DUAVIA_HOME').'/config')) {
        if ($method!=='GET') fail(404,'not-found');
        http_response_code(404);
        header('Content-Type: text/html; charset=utf-8');
        echo str_replace('<body>', '<body data-setup-blocked>', file_get_contents(dirname(__DIR__).'/static/index.html'));
        exit;
    }
} else {
    $settings = config();
    $api = strpos($path,'/api/')===0;
    if ($settings[$api?'apiOrigin':'adminOrigin'] !== $origin) fail(404,'not-found');
    if ($api) partnerRoute($path,$method,$origin);
    if ($api) publicApi(database($settings),$path,$method,$raw);
}
if (in_array($path,['/setup','/admin','/admin/'],true) && $method==='GET') {
    header('Content-Type: text/html; charset=utf-8');
    readfile(dirname(__DIR__).'/static/index.html');
    exit;
}
if (!preg_match('#^/admin/service/([a-zA-Z]{1,48})$#D',$path,$route)) fail(404,'not-found');
$action = $route[1];
$request = $action==='events' ? new stdClass() : requestObject($raw);
$body = json_decode($raw,true,128) ?: [];
$db = database($settings);
$actor = adminAccess($db,$settings,$action,$body);
if ($action==='network') {
    if ($actor['scope']!=='default' || !in_array('Admin',$actor['roles'],true)) fail(403,'permission');
    $op = $body['op'] ?? '';
    $params = [$actor,$request];
    if ($op==='suggest') {
        $key = getenv('DUAVIA_HOME').'/openai';
        if (!is_file($key)) fail(422,'network-ai');
        $params[] = decrypt(trim(file_get_contents($key)));
    }
    $result = work('network',$params);
    if (!in_array($op,['status','directory','preview','contract'],true)) adminAudit($db,$actor,'network.'.$op,'Network','ok');
    sendJson($result);
}
if ($action==='aiSettings' || $action==='aiSuggest') sendJson(openai($db,$actor,$action,$request));
if ($action==='integrationPlan' || $action==='integrationApply') {
    $lock = editorLock();
    sendJson(work('manage',[$actor,$action,aiPlanRequest($actor,$action,$request)]));
}
$planning = in_array($action,['plan','apply','partnerPlan','partnerApply'],true);
if ($planning && ($actor['scope']!=='default' || !in_array('Admin',$actor['roles'],true))) fail(403,'permission');
if ($planning || in_array($action,['draft','objectState','refreshSchema'],true)) $lock = editorLock();
if ($action==='draft') sendJson(saveDraft($db,$actor,$body));
if ($action==='designer') sendJson(designer($db,$actor,$body));
if ($action==='restMapping') sendJson(saveRest($db,$actor,$body));
unset($request->compiledObject);
if ($action==='partnerPlan') {
    if (!is_object($request->definition ?? null)) fail(422,'object-key');
    try {
        $compiled = compileObject($body['definition']);
    } catch (InvalidArgumentException $error) {
        fail(422,$error->getMessage());
    }
    $request = (object)array_intersect_key((array)$request,array_flip(['partner','ownership','user','password']));
    $request->object_key = $compiled['key'];
    $request->compiledObject = $compiled;
} elseif ($action==='partnerApply') {
    $request = (object)array_intersect_key((array)$request,array_flip(['object_key','ticket','confirmed','user','password']));
} elseif ($planning) {
    if (!is_string($body['object_key'] ?? null)) fail(422,'object-key');
    $request->compiledObject = readDraft($db,$body['object_key']);
}
sendJson(work('manage',[$actor,$action,$request]));
