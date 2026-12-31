<?php
declare(strict_types=1);

function clientRateLimit(PDO $db, array $sql, string $ip)
{
    $rpm = (int)adminRun($db,$sql['limit'])->fetchColumn();
    if ($rpm<=0) return;
    $db->beginTransaction();
    try {
        if ($db->legacy) adminRun($db,$sql['init'],[$ip]);
        adminRun($db,$sql['count'],$db->legacy ? [$rpm,$ip] : [$ip,$rpm]);
        $observed = adminRun($db,$sql['observed'],[$ip])->fetch(PDO::FETCH_ASSOC);
        $db->commit();
    } catch (Throwable $error) {
        if ($db->inTransaction()) $db->rollBack();
        throw $error;
    }
    if (!isset($observed['hits'],$observed['retry_after'])) fail(503);
    if ((int)$observed['hits']>$rpm) fail(429,'rate-limit',max(1,(int)$observed['retry_after']));
}

function principal(PDO $db): array
{
    $state = health();
    if (empty($state['running']) || is_file(getenv('DUAVIA_HOME').'/paused')) fail(503, 'unavailable');
    $ip = filter_var($_SERVER['REMOTE_ADDR'] ?? '',FILTER_VALIDATE_IP);
    if ($ip===false) fail(403,'ip-denied');
    $sql = decodeData(file_get_contents(__DIR__.'/../contracts/ip-access.json'));
    if ($db->legacy) {
        $sql = ['limit'=>$sql['limit']] + $sql['legacy'];
        $ip = inet_pton($ip);
        if ($ip === false) fail(403,'ip-denied');
        if (strlen($ip)===16 && substr($ip,0,12)===str_repeat("\0",10)."\xff\xff") $ip = substr($ip,12);
    }
    clientRateLimit($db,$sql,$ip);
    $header = $_SERVER['HTTP_AUTHORIZATION'] ?? '';
    if (!preg_match('/\ABearer ([a-z0-9_-]{1,96})\.([^,\s]+)\z/i', $header, $token)) fail(401, 'unauthorized');
    $query = adminRun($db,"SELECT a.scope_id,a.connection_id,a.material FROM ixl_credentials a
        JOIN ixl_connections b USING(scope_id,connection_id) JOIN ixl_scopes s ON s.scope_id=a.scope_id
        WHERE a.credential_id=? AND a.kind='bearer' AND a.status='active' AND b.status='active'
        AND s.status='active' AND a.valid_from<=UTC_TIMESTAMP(6) AND a.revoked_at IS NULL
        AND (a.expires_at IS NULL OR a.expires_at>UTC_TIMESTAMP(6))",[$token[1]]);
    $row = $query->fetch(PDO::FETCH_ASSOC);
    $query->closeCursor();
    if (!$row || !hash_equals(decrypt($row['material']), $token[2])) fail(401, 'unauthorized');
    $ranges = $db->legacy ? [$ip,$ip] : [$ip];
    $access = adminRun($db,$sql['allowed'],array_merge($ranges,[$row['scope_id'],$row['connection_id']]))->fetch(PDO::FETCH_ASSOC);
    if (!isset($access['listed'])) fail(503);
    if ((int)$access['listed']>0 && (int)($access['permitted'] ?? 0)===0) fail(403,'ip-denied');
    return [$row['scope_id'], $row['connection_id']];
}

function clientSigningKey(PDO $db, array $client, string $keyId): string
{
    if (!preg_match('/\A[A-Za-z0-9_-]{1,96}\z/', $keyId)) fail(401, 'signature');
    $query = adminRun($db,"SELECT material FROM ixl_credentials
        WHERE scope_id=? AND connection_id=? AND credential_id=? AND kind='signature'
        AND status='active' AND revoked_at IS NULL AND valid_from<=UTC_TIMESTAMP(6)
        AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6))",[$client[0], $client[1], $keyId]);
    $material = $query->fetchColumn();
    if (!$material) fail(401, 'signature');
    $key = base64_decode(decrypt($material), true);
    if ($key === false || strlen($key) !== 32) fail(401, 'signature');
    return $key;
}

function clientVerifyDigest(string $digest, string $raw)
{
    $hashes = ['sha-256'=>'sha256', 'sha-512'=>'sha512'];
    foreach (explode(',', $digest) as $entry) {
        if (!preg_match('#\A(sha-[0-9]+)=:([A-Za-z0-9+/]+={0,2}):\z#', trim($entry, " \t"), $part)
            || !isset($hashes[$part[1]])) fail(401, 'signature');
        $actual = base64_decode($part[2], true);
        $expected = hash($hashes[$part[1]], $raw, true);
        if ($actual === false || !hash_equals($expected, $actual)) fail(401, 'signature');
        unset($hashes[$part[1]]);
    }
}

function clientString(string $input, int &$offset): string
{
    if (($input[$offset] ?? null) !== '"') fail(401, 'signature');
    $value = '';
    while (isset($input[++$offset])) {
        $char = $input[$offset];
        if ($char === '"') {
            ++$offset;
            return $value;
        }
        if ($char === '\\') {
            $char = $input[++$offset] ?? '';
            if ($char !== '"' && $char !== '\\') fail(401, 'signature');
        }
        if (ord($char) < 32 || ord($char) > 126) fail(401, 'signature');
        $value .= $char;
    }
    fail(401, 'signature');
}

function clientParameters(string $input, int $offset, string &$canonical): array
{
    $params = [];
    while ($offset < strlen($input)) {
        if (!preg_match('/\G; *([a-z]+)=/', $input, $match, 0, $offset)) fail(401, 'signature');
        $name = $match[1];
        if (isset($params[$name])) fail(401, 'signature');
        $offset += strlen($match[0]);
        $canonical .= ';'.$name.'=';
        if ($name === 'created' || $name === 'expires') {
            if (!preg_match('/\G\d{1,15}/', $input, $integer, 0, $offset)) fail(401, 'signature');
            $params[$name] = (int)$integer[0];
            $canonical .= $params[$name];
            $offset += strlen($integer[0]);
        } else {
            if (!in_array($name, ['alg','nonce','keyid','tag'], true)) fail(401, 'signature');
            $start = $offset;
            $params[$name] = clientString($input, $offset);
            $canonical .= substr($input, $start, $offset - $start);
        }
    }
    $now = microtime(true);
    if (!isset($params['keyid'], $params['created']) || ($params['alg'] ?? '') !== 'hmac-sha256'
        || $params['created'] > $now+5 || $params['created'] < $now-305
        || isset($params['expires']) && $params['expires'] < $now-5) fail(401, 'signature');
    return $params;
}

function clientSignatureBase(string $input, string $idem): array
{
    if (!preg_match('/\A([a-z*][a-z0-9_.*-]*)=\(([^)]*)\)/', $input, $match)) fail(401, 'signature');
    $ids = preg_split('/ +/', trim($match[2], ' '));
    $required = ['"@method"', '"@target-uri"', '"content-digest"', '"idempotency-key"'];
    if (array_diff($required, $ids) || count(array_unique($ids)) !== count($ids)) fail(401, 'signature');
    $canonical = '('.implode(' ', $ids).')';
    $params = clientParameters($input, strlen($match[0]), $canonical);
    $host = $_SERVER['HTTP_HOST'];
    $uri = $_SERVER['REQUEST_URI'];
    $url = explode('?', $uri, 2);
    $values = ['@method'=>$_SERVER['REQUEST_METHOD'], '@target-uri'=>'https://'.$host.$uri,
        '@authority'=>strtolower($host), '@scheme'=>'https', '@path'=>$url[0], '@query'=>'?'.($url[1] ?? ''),
        'content-digest'=>$_SERVER['HTTP_CONTENT_DIGEST'], 'idempotency-key'=>$idem];
    $base = '';
    foreach ($ids as $id) {
        if (!preg_match('/\A"(@?[a-z0-9.-]+)"\z/', $id, $part)) fail(401, 'signature');
        $field = $part[1];
        $key = strtoupper(str_replace('-', '_', $field));
        if ($key !== 'CONTENT_TYPE' && $key !== 'CONTENT_LENGTH') $key = 'HTTP_'.$key;
        $value = $values[$field] ?? $_SERVER[$key] ?? null;
        if (!is_string($value) || strpbrk($value, "\r\n") !== false) fail(401, 'signature');
        $base .= $id.': '.$value."\n";
    }
    return [$match[1], $params, $base.'"@signature-params": '.$canonical];
}

function verifyWebhook(PDO $db, array $client, string $raw, string $idem)
{
    foreach (['SIGNATURE','SIGNATURE_INPUT','CONTENT_DIGEST','IDEMPOTENCY_KEY','HOST'] as $name) {
        if (!isset($_SERVER['HTTP_'.$name])) fail(401, 'signed-header');
    }
    if ($_SERVER['HTTP_IDEMPOTENCY_KEY'] !== $idem || strpos($idem, ',') !== false
        || strpos($_SERVER['HTTP_HOST'], ',') !== false) fail(401, 'signed-header');
    list($label, $params, $base) = clientSignatureBase($_SERVER['HTTP_SIGNATURE_INPUT'], $idem);
    if (!preg_match('#\A([a-z*][a-z0-9_.*-]*)=:([A-Za-z0-9+/]+={0,2}):\z#', $_SERVER['HTTP_SIGNATURE'], $match)
        || $match[1] !== $label) fail(401, 'signature');
    $signature = base64_decode($match[2], true);
    $key = clientSigningKey($db, $client, $params['keyid']);
    if ($signature === false || !hash_equals(hash_hmac('sha256', $base, $key, true), $signature)) fail(401, 'signature');
    clientVerifyDigest($_SERVER['HTTP_CONTENT_DIGEST'], $raw);
    if (!preg_match('#\A[A-Za-z0-9._~+/=-]{1,160}\z#', $params['nonce'] ?? '')) fail(401, 'nonce');
    $duration = ($params['expires'] ?? 0) - $params['created'];
    if ($duration <= 0 || $duration > 300) fail(401, 'signature-expired');
    try {
        adminRun($db,'INSERT INTO ixl_webhook_nonces(scope_id,connection_id,signer_id,nonce,expires_at)
            VALUES(?,?,?,?,?)',[$client[0], $client[1], $params['keyid'], $params['nonce'],
            gmdate('Y-m-d H:i:s', $params['expires']+30)]);
    } catch (PDOException $error) {
        if (($error->errorInfo[1] ?? null) == 1062 || $error->getCode()==='23000') fail(401, 'reused-nonce');
        throw $error;
    }
}
