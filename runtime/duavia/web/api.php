<?php
declare(strict_types=1);

require_once __DIR__.'/client.php';
require_once __DIR__.'/exports.php';

function queryParam(string $key)
{
    if (!isset($_GET[$key])) return null;
    if (!is_string($_GET[$key])) fail(400,'invalid-request');
    return $_GET[$key];
}

function pageLimit(): int
{
    $limit = queryParam('limit') ?? '50';
    if (!ctype_digit($limit) || (int)$limit<1 || (int)$limit>200) fail(400,'invalid-limit');
    return (int)$limit;
}

function cursorFor(array $context)
{
    $value = queryParam('cursor');
    if ($value===null) return null;
    $plain = unseal($value);
    $cursor = is_string($plain) ? json_decode($plain,true) : null;
    if (!is_array($cursor) || array_keys($cursor)!==[0,1] || $cursor[0]!==$context) fail(400,'invalid-cursor');
    return $cursor[1];
}

function pageResult(array $context, array $items, $next)
{
    sendJson(['items'=>$items,'next_cursor'=>$next===null ? null : seal(json_encode([$context,$next]))]);
}

function expectedHeader()
{
    if (!isset($_SERVER['HTTP_IXL_EXPECTED'])) return null;
    $raw = base64_decode(strtr($_SERVER['HTTP_IXL_EXPECTED'],'-_','+/'),true);
    if ($raw===false || adminBase64($raw)!==$_SERVER['HTTP_IXL_EXPECTED']) fail(400,'bad-expected');
    return requestObject($raw);
}

function accepted($result)
{
    header('Location: /api/requests/'.$result->request_id,true,202);
    header('Retry-After: 3');
    sendJson($result,202);
}

function listOption(string $name, $value)
{
    if ($value===null) return null;
    $option = json_decode($value);
    if (json_last_error()!==JSON_ERROR_NONE) fail(400,'invalid-json');
    if ($name==='sort') {
        if (!is_array($option) || !$option || count($option)>8) fail(422,'invalid-sort');
        foreach ($option as $rule) {
            if (!is_object($rule) || !is_string($rule->field ?? null)
                || array_diff(array_keys((array)$rule),['field','desc'])
                || property_exists($rule,'desc') && !is_bool($rule->desc)) fail(422,'invalid-sort');
        }
    } elseif (!is_object($option)) fail(422,'filter-invalid');
    return $option;
}

function listObjects(array $client, string $key)
{
    $context = array_merge($client,[$key]);
    $params = $context;
    foreach (['filters','sort'] as $name) {
        $value = queryParam($name);
        $context[] = $value;
        $params[] = listOption($name,$value);
    }
    $params[] = cursorFor($context);
    $params[] = pageLimit();
    $page = work('scan',$params);
    pageResult($context,$page->items,$page->next);
}

function objectRoute(string $uri): array
{
    $path = explode('?',$uri,2)[0];
    if (!preg_match('#^/api/objects/([^/]+)(?:/([^/]+))?$#D',$path,$m)) fail(404,'not-found');
    return [rawurldecode($m[1]),isset($m[2]) ? rawurldecode($m[2]) : null];
}

function publicApi(PDO $db, string $path, string $method, string $raw)
{
    $client = principal($db);
    $objects = strpos($_SERVER['REQUEST_URI'],'/api/objects/')===0;
    if ($method==='GET' && !$objects) {
        if ($path==='/api/openapi.json') sendJson(work('contract',$client));
        if (preg_match('#^/api/requests/([^/]+)$#D',$path,$m)) {
            $row = adminRun($db,"SELECT i.result,i.status FROM ixl_inbox i JOIN ixl_permissions p
                USING(scope_id,connection_id,object_key,operation) WHERE i.scope_id=? AND i.connection_id=?
                AND i.request_id=? AND p.direction='inbound'",array_merge($client,[$m[1]]))->fetch(PDO::FETCH_ASSOC);
            if (!$row) fail(404,'not-found');
            sendJson($row['result'] ? json_decode($row['result']) : ['request_id'=>$m[1],'status'=>$row['status']]);
        }
        if (preg_match('#^/api/exports(?:/([^/]+)(/items)?)?$#D',$path,$m)) exportsApi($db,$client,$m);
    }
    $idem = $_SERVER['HTTP_IDEMPOTENCY_KEY'] ?? '';
    if ($method!=='GET' && (!is_string($idem) || $idem==='' || strpos($idem,',')!==false)) fail(400,'idempotency-key');
    if ($objects) return objectApi($client,$method,$raw,$idem);
    if ($method==='POST' && $path==='/api/webhooks/inbound') {
        verifyWebhook($db,$client,$raw,$idem);
        accepted(work('event',array_merge($client,[$idem,requestObject($raw)])));
    }
    if ($method==='POST' && preg_match('#^/api/mapped/([^/]+)/(create|update|delete)$#D',$path,$m)) {
        $media = $_SERVER['CONTENT_TYPE'] ?? '';
        if (!$media || strpos($media,',')!==false) fail(422,'invalid-document');
        accepted(work('map',[$client,$m[1],$m[2],$idem,expectedHeader(),base64_encode($raw),$media]));
    }
    fail(404,'not-found');
}

function objectApi(array $client, string $method, string $raw, string $idem)
{
    list($key,$id) = objectRoute($_SERVER['REQUEST_URI']);
    if ($method==='GET') {
        if ($id===null) listObjects($client,$key);
        sendJson(work('one',array_merge($client,[$key,$id])));
    }
    $op = ['POST'=>'create','PATCH'=>'update','DELETE'=>'delete'][$method] ?? null;
    if (!$op || ($id===null)!==($op==='create')) fail(405,'http-error');
    if ($op==='delete') {
        if ($raw!=='') fail(400,'invalid-body');
        $data = new stdClass();
        $expected = expectedHeader();
    } else {
        $obj = requestObject($raw);
        $allowed = ['data',$op==='create'?'external_id':'expected'];
        if (!isset($obj->data) || array_diff(array_keys((array)$obj),$allowed)) fail(422,'invalid-document');
        $data = $obj->data;
        $expected = $obj->expected ?? null;
        if ($op==='create') $id = $obj->external_id ?? null;
    }
    accepted(work('receive',array_merge($client,[$idem,$key,$op,$id,$data,$expected ?? new stdClass()])));
}
