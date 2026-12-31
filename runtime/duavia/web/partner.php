<?php
declare(strict_types=1);

function partnerRoute(string $path, string $method, string $origin)
{
    if ($path!=='/api/mcp' && $path!=='/api/portal' && strpos($path,'/api/portal/')!==0) return;
    if (isset($_SERVER['HTTP_ORIGIN']) && $_SERVER['HTTP_ORIGIN']!==$origin) fail(403,'origin');
    if ($path==='/api/mcp' && $method!=='POST') {
        header('Allow: POST');
        fail(405,'http-error');
    }
    if ($method!=='GET') return;
    $files = ['index.html'=>'text/html','style.css'=>'text/css','app.mjs'=>'text/javascript',
        'views.mjs'=>'text/javascript','labels.mjs'=>'text/javascript'];
    $file = substr($path,strlen('/api/portal/')) ?: 'index.html';
    if (!isset($files[$file])) return;
    header("Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'");
    header('Referrer-Policy: no-referrer');
    header('Content-Type: '.$files[$file].'; charset=utf-8');
    readfile(dirname(__DIR__).'/portal/'.$file);
    exit;
}

function partnerApi(array $client, string $path, string $method, string $raw)
{
    if ($method==='POST') {
        $type = explode(';',$_SERVER['CONTENT_TYPE'] ?? '',2)[0];
        if (strcasecmp(trim($type),'application/json')!==0) fail(415,'unsupported-media-type');
        if ($path==='/api/mcp') {
            $headers = ['version'=>$_SERVER['HTTP_MCP_PROTOCOL_VERSION'] ?? null,
                'method'=>$_SERVER['HTTP_MCP_METHOD'] ?? null,'name'=>$_SERVER['HTTP_MCP_NAME'] ?? null];
            $reply = work('mcp',[$client,$headers,base64_encode($raw)]);
            if ($reply->status!==202) sendJson($reply->body,$reply->status);
            http_response_code(202);
            exit;
        }
        if (in_array($path,['/api/portal/sandbox','/api/portal/tests'],true)) {
            sendJson(work('portal',[$client,basename($path),requestObject($raw)]));
        }
    }
    if ($method==='GET') {
        if ($path==='/api/portal/history') {
            sendJson(work('portal',[$client,'history',['limit'=>pageLimit(),'cursor'=>queryParam('cursor')]]));
        }
        if ($path==='/api/portal/operations') sendJson(work('portal',[$client,'operations',null]));
        if (preg_match('#^/api/portal/sdk/([a-z]+)$#D',$path,$match)) {
            $file = work('portal',[$client,'sdk',$match[1]]);
            header('Cache-Control: no-store');
            header('Content-Type: text/plain; charset=utf-8');
            header('Content-Disposition: attachment; filename="'.$file->filename.'"');
            echo $file->content;
            exit;
        }
    }
    fail(404,'not-found');
}
