<?php
declare(strict_types=1);

require_once __DIR__.'/vendor/autoload.php';
require_once __DIR__.'/mysql.php';

function fail(int $status, string $code = 'unavailable', int $retryAfter = 3)
{
    $titles = [400=>'Bad Request',401=>'Unauthorized',403=>'Forbidden',404=>'Not Found',405=>'Method Not Allowed',
        409=>'Conflict',413=>'Content Too Large',415=>'Unsupported Media Type',422=>'Unprocessable Content',
        429=>'Too Many Requests',500=>'Internal Server Error',503=>'Service Unavailable'];
    http_response_code($status);
    header('Content-Type: application/problem+json');
    header('Cache-Control: no-store');
    if ($status === 429 || $status === 503) header('Retry-After: '.$retryAfter);
    echo json_encode(['type'=>'/problems/'.$code,'status'=>$status,'code'=>$code,'title'=>$titles[$status] ?? 'Error',
        'detail'=>str_replace('-',' ',$code),'instance'=>'/api/problems/'.bin2hex(random_bytes(16))]);
    exit;
}

function sendJson($data, int $status = 200)
{
    $json = json_encode($data);
    if ($json === false) fail(503);
    http_response_code($status);
    header('Content-Type: application/json');
    header('Cache-Control: no-store');
    echo $json;
    exit;
}

function masterSecret(): string
{
    $key = file_get_contents(getenv('DUAVIA_MASTER'));
    if ($key === false || strlen($key) !== 32) fail(503);
    return $key;
}

function legacyGcm(string $secret, string $nonce, string $aad)
{
    $cipher = new phpseclib3\Crypt\AES('gcm');
    $cipher->setKey($secret);
    $cipher->setNonce($nonce);
    $cipher->setAAD($aad);
    return $cipher;
}

function seal(string $input): string
{
    $secret = masterSecret();
    $id = md5($secret);
    $nonce = random_bytes(12);
    $aad = 'duavia.'.$id;
    if (PHP_VERSION_ID < 70100) {
        $cipher = legacyGcm($secret,$nonce,$aad);
        $encrypted = $cipher->encrypt($input);
        $tag = $cipher->getTag();
    } else {
        $encrypted = openssl_encrypt($input,'aes-256-gcm',$secret,OPENSSL_RAW_DATA,$nonce,$tag,$aad);
    }
    if ($encrypted === false || strlen($tag) !== 16) fail(503);
    return $id.'.'.strtr(base64_encode($nonce.$encrypted.$tag),'+/','-_');
}

function decrypt(string $input): string
{
    $result = unseal($input);
    if (!is_string($result)) fail(503);
    return $result;
}

function unseal(string $input)
{
    $secret = masterSecret();
    $aad = 'duavia';
    if (strpos($input, '.') !== false) {
        list($id, $input) = explode('.', $input, 2);
        if ($id !== md5($secret)) return false;
        $aad .= '.'.$id;
    }
    $bytes = base64_decode(strtr($input, '-_', '+/'), true);
    if ($bytes === false || strlen($bytes) < 28) return false;
    $nonce = substr($bytes,0,12);
    $tag = substr($bytes,-16);
    $ciphertext = substr($bytes,12,-16);
    if (PHP_VERSION_ID < 70100) {
        $cipher = legacyGcm($secret,$nonce,$aad);
        $cipher->setTag($tag);
        try {
            return $cipher->decrypt($ciphertext);
        } catch (phpseclib3\Exception\BadDecryptionException $error) {
            return false;
        }
    }
    return openssl_decrypt($ciphertext,'aes-256-gcm',$secret,OPENSSL_RAW_DATA,$nonce,$tag,$aad);
}

function decodeData(string $input): array
{
    $data = json_decode($input,true,64);
    if (json_last_error() !== JSON_ERROR_NONE || !is_array($data)) fail(503);
    return $data;
}

function health(): array
{
    $path = getenv('DUAVIA_HOME').'/health';
    if (!is_file($path)) fail(503);
    $state = decodeData(file_get_contents($path));
    if (time()-$state['at'] > 12) fail(503);
    return $state;
}

function config(): array
{
    $path = getenv('DUAVIA_HOME').'/config';
    if (!is_file($path)) fail(404,'not-found');
    return decodeData(decrypt(file_get_contents($path)));
}

function database(array $config): PDO
{
    $home = getenv('DUAVIA_HOME');
    $login = $config['runtime'];
    $version = (int)($config['mysqlVersion'] ?? 80400);
    $charset = $version < 50503 ? 'utf8' : 'utf8mb4';
    if (!empty($config['mysqlDsn'])) {
        $dsn = $config['mysqlDsn'];
        if (empty($config['legacyMysql']) || !preg_match('/\A[A-Za-z0-9._-]{1,64}\z/', $dsn) ||
            !preg_match('/\A[A-Za-z0-9._-]{1,57}\z/', $config['database'])) fail(503);
        $db = new DuaviaDatabase('odbc:DSN='.$dsn, $login['user'], $login['password'],
            [PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION, PDO::ATTR_CASE=>PDO::CASE_LOWER]);
        $db->legacy = true;
        $db->version = $version;
        $db->odbc = true;
        $db->exec('USE `'.$config['database'].'`');
        if ($version >= 40100) $db->exec('SET NAMES '.$charset);
        if ($version >= 40103) $db->exec("SET SESSION time_zone='+00:00'");
        return $db;
    }
    $mysql = PHP_VERSION_ID >= 80400 ? 'Pdo\Mysql::ATTR_' : 'PDO::MYSQL_ATTR_';
    $options = [PDO::ATTR_EMULATE_PREPARES=>$version < 40103,PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,
        constant($mysql.'FOUND_ROWS')=>true];
    if ($version >= 40103) $options[constant($mysql.'INIT_COMMAND')] = "SET time_zone='+00:00'";
    $socket = $config['mysqlSocket'] ?? null;
    if ($socket !== null) {
        $endpoint = "unix_socket=$socket";
    } else {
        $endpoint = "host={$config['host']};port={$config['port']}";
        $ca = empty($config['mysqlCa']) ? (ini_get('openssl.cafile') ?: openssl_get_cert_locations()['default_cert_file'])
                                       : $home.'/mysql-ca.pem';
        if (!is_readable($ca)) fail(503);
        $options[constant($mysql.'SSL_CA')] = $ca;
        if (defined($mysql.'SSL_VERIFY_SERVER_CERT')) {
            $options[constant($mysql.'SSL_VERIFY_SERVER_CERT')] = true;
        } elseif (defined($mysql.'READ_DEFAULT_FILE') && is_readable($home.'/mysql-verify.cnf')) {
            $options[constant($mysql.'READ_DEFAULT_FILE')] = $home.'/mysql-verify.cnf';
        } else {
            fail(503);
        }
    }
    $db = new DuaviaDatabase("mysql:$endpoint;dbname={$config['database']};charset=$charset",
        $login['user'],$login['password'],$options);
    $db->version = $version;
    $db->legacy = !empty($config['legacyMysql']);
    $status = $version < 50002 ? "SHOW STATUS LIKE 'Ssl_cipher'" : "SHOW SESSION STATUS LIKE 'Ssl_cipher'";
    if ($socket === null && !$db->query($status)->fetchColumn(1)) fail(503);
    return $db;
}
