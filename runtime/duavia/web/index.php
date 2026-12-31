<?php
declare(strict_types=1);

require_once __DIR__.'/common.php';
require_once __DIR__.'/metrics.php';
require_once __DIR__.'/auth.php';
require_once __DIR__.'/passkeys.php';

function adminAccess(PDO $db, array $config, string $action, array $body): array
{
    $events = $action === 'events';
    $origin = 'https://'.($_SERVER['HTTP_HOST'] ?? '');
    if ($origin !== $config['adminOrigin'] || ($_SERVER['HTTP_ORIGIN'] ?? ($events ? $origin : '')) !== $origin) {
        fail(403,'origin');
    }
    if ($_SERVER['REQUEST_METHOD'] !== ($events ? 'GET' : 'POST')) fail(405,'http-error');
    $state = health();
    if (empty($state['exclusive'])) fail(503,'not-exclusive');
    if ($action === 'start') sendJson(adminBegin($db,$origin,$body));
    if ($action === 'finish') sendJson(adminFinish($db,$origin,$body));
    if ($action === 'session') {
        $session = adminSession($db);
        unset($session['admin']);
        sendJson($session);
    }
    $scope = $events ? ($_GET['scope'] ?? '') : ($_SERVER['HTTP_X_SCOPE'] ?? '');
    if (!is_string($scope) || $scope === '') fail(403,'permission');
    $actor = adminActor($db,$scope,$events);
    if ($action === 'logout') {
        adminRun($db,'DELETE FROM ixl_sessions WHERE verifier=?',[adminVerifier()]);
        header('Set-Cookie: __Host-duavia=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Strict');
        sendJson(new stdClass());
    }
    if ($events) listenToActivity($db,$scope,getenv('DUAVIA_HOME'));
    if ($action === 'dashboard') sendJson(dashboard($db,$scope,$state));
    return $actor;
}

function listenToActivity(PDO $db,string $scope,string $home)
{
    $path = $home.'/sse-'.md5($scope).'-'.bin2hex(random_bytes(6));
    $socket = stream_socket_server('udg://'.$path,$error,$message,STREAM_SERVER_BIND);
    if (!$socket) fail(503);
    register_shutdown_function(static function () use ($path) {
        if (file_exists($path)) unlink($path);
    });
    header('Cache-Control: no-store');
    header('Content-Type: text/event-stream');
    header('X-Accel-Buffering: no');
    set_time_limit(0);
    echo "retry: 2000\ndata: ready\n\n";
    flush();
    while (!connection_aborted()) {
        $read = [$socket];
        $write = $except = null;
        $activity = stream_select($read,$write,$except,15);
        if ($activity === false) break;
        if ($activity) {
            stream_socket_recvfrom($socket,1);
            adminActor($db,$scope,true);
            echo "data: changed\n\n";
        } else {
            echo ": alive\n\n";
        }
        flush();
    }
    exit;
}
