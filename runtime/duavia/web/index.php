<?php
declare(strict_types=1);
require __DIR__.'/metrics.php';

function fail(int $code): never
{
    http_response_code($code);
    exit;
}
function decrypt(string $input): string
{
    $secret = file_get_contents(getenv('DUAVIA_MASTER'));
    if ($secret === false || strlen($secret) !== 32) fail(503);
    $aad = 'duavia';
    if (str_contains($input, '.')) {
        [$id, $input] = explode('.', $input, 2);
        if ($id !== md5($secret)) fail(503);
        $aad .= '.'.$id;
    }
    $bytes = base64_decode(strtr($input, '-_', '+/'), true);
    if ($bytes === false || strlen($bytes) < 28) fail(503);
    $result = openssl_decrypt(substr($bytes,12,-16),'aes-256-gcm',$secret,OPENSSL_RAW_DATA,
        substr($bytes,0,12),substr($bytes,-16),$aad);
    return $result === false ? fail(503) : $result;
}
function authorized(PDO $db, string $scope, bool $stream): void
{
    $lookup = $db->prepare("SELECT s.csrf FROM ixl_sessions s JOIN ixl_admins a USING(admin_id)
        JOIN ixl_admin_roles r ON r.admin_id=a.admin_id WHERE r.scope_id=? AND s.verifier=?
        AND s.expires_at>UTC_TIMESTAMP(6) AND a.status='active' LIMIT 1");
    $lookup->execute([$scope,md5($_COOKIE['__Host-duavia']??'',true)]);
    $csrf = $lookup->fetchColumn();
    if (!$csrf) fail(401);
    if (!$stream && !hash_equals(decrypt($csrf),$_SERVER['HTTP_X_CSRF']??'')) fail(403);
}
function listenToActivity(PDO $db,string $scope,string $home): never
{
    $path = $home.'/sse-'.md5($scope).'-'.bin2hex(random_bytes(6));
    $socket = stream_socket_server('udg://'.$path,$error,$message,STREAM_SERVER_BIND);
    if (!$socket) fail(503);
    register_shutdown_function(static function () use ($path) {
        if (file_exists($path)) unlink($path);
    });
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
            authorized($db,$scope,true);
            echo "data: changed\n\n";
        } else {
            echo ": alive\n\n";
        }
        flush();
    }
    exit;
}
set_exception_handler(static function (Throwable $e) {fail(503);});
header('Cache-Control: no-store');
$home = getenv('DUAVIA_HOME');
if (!is_file($home.'/config')) fail(404);
$config = json_decode(decrypt(file_get_contents($home.'/config')),true,64,JSON_THROW_ON_ERROR);
$origin = 'https://'.$_SERVER['HTTP_HOST'];
if ($origin !== $config['adminOrigin'] || ($_SERVER['HTTP_ORIGIN']??$origin)!==$origin) fail(403);
$stream = $_SERVER['DOCUMENT_URI']==='/admin/service/events';
if ($_SERVER['REQUEST_METHOD']!==($stream?'GET':'POST')) fail(405);
$scope = $stream ? ($_GET['scope']??'') : ($_SERVER['HTTP_X_SCOPE']??'');
if (!is_string($scope) || $scope==='' || !isset($_COOKIE['__Host-duavia'])) fail(401);
$login = $config['runtime'];
$options = [PDO::ATTR_EMULATE_PREPARES=>false,PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,
    PDO::MYSQL_ATTR_SSL_VERIFY_SERVER_CERT=>true,PDO::MYSQL_ATTR_INIT_COMMAND=>"SET time_zone='+00:00'",
    PDO::MYSQL_ATTR_SSL_CA=>empty($config['mysqlCa'])?openssl_get_cert_locations()['default_cert_file']:$home.'/mysql-ca.pem'];
$db = new PDO("mysql:host={$config['host']};port={$config['port']};dbname={$config['database']};charset=utf8mb4",
    $login['user'],$login['password'],$options);
authorized($db,$scope,$stream);
if ($stream) listenToActivity($db,$scope,$home);
$state = json_decode(file_get_contents($home.'/health'),true,64,JSON_THROW_ON_ERROR);
if (time()-$state['at']>12) fail(503);
header('Content-Type: application/json');
echo json_encode(dashboard($db,$scope,$state),JSON_THROW_ON_ERROR);
