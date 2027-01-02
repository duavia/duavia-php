<?php
declare(strict_types=1);

require_once __DIR__.'/webauthn.php';

function readPasskeyFile(string $path, bool $sealed = false): array
{
    $raw = file_get_contents($path);
    if ($raw === false) fail(503,'passkey-read');
    if ($sealed) $raw = unseal($raw);
    if (!is_string($raw)) fail(503,'passkey-state');
    $items = json_decode($raw,true,64);
    if (!is_array($items)) fail(503,'passkey-state');
    if ($sealed && (!is_string($items['token'] ?? null) || !is_int($items['expires'] ?? null))) fail(503,'passkey-state');
    return $items;
}

function adminTicket(string $ticket, array $new = []): array
{
    if (!preg_match('/^[A-Za-z0-9_-]{43}$/D',$ticket)) fail(401,'passkey');
    $home = getenv('DUAVIA_HOME');
    $lock = fopen($home.'/passkeys.lock','c');
    if (!$lock || !flock($lock,LOCK_EX)) fail(503,'passkey-lock');
    $path = $home.'/passkeys';
    $items = file_exists($path) ? readPasskeyFile($path) : [];
    $now = time();
    foreach ($items as $id=>$item) {
        if (!is_int($item['expires'] ?? null)) fail(503,'passkey-state');
        if ($item['expires'] <= $now) unset($items[$id]);
    }
    $id = md5($ticket);
    if ($new) {
        if (count($items) >= 512) fail(429,'busy');
        $items[$id] = $new + ['expires'=>$now+120];
    } else {
        if (!isset($items[$id])) fail(401,'passkey');
        $new = $items[$id];
        unset($items[$id]);
    }
    $data = json_encode($items);
    if ($data === false || file_put_contents($path.'.new',$data) !== strlen($data)
        || !rename($path.'.new',$path)) fail(503,'passkey-write');
    fclose($lock);
    return $new;
}

function adminKey(PDO $db, string $login, $key): string
{
    if (!is_string($key) || $key === '' || strlen($key)>256) fail(401,'passkey');
    $value = md5($key,true);
    $id = adminRun($db,"SELECT admin_id FROM ixl_admins WHERE login=? AND ((status='active' AND recovery=?)
        OR (status='pending' AND invite=? AND invite_until>UTC_TIMESTAMP(6))) FOR UPDATE",
        [$login,$value,$value])->fetchColumn();
    if (!$id) fail(401,'passkey');
    return $id;
}

function adminBegin(PDO $db, string $origin, array $body): array
{
    $rp = parse_url($origin,PHP_URL_HOST);
    $challenge = adminToken();
    $ceremony = ['rp'=>$rp,'origin'=>$origin,'challenge'=>$challenge];
    $options = ['challenge'=>$challenge,'timeout'=>120000];
    if (array_key_exists('login',$body)) {
        $login = $body['login'];
        if (!is_string($login) || !preg_match('/^[a-zA-Z0-9._@+-]{1,128}$/D',$login)) fail(422,'login');
        $first = !adminRun($db,'SELECT admin_id FROM ixl_admins LIMIT 1')->fetchColumn();
        $id = $first ? adminToken() : adminKey($db,$login,$body['key'] ?? null);
        $ceremony += ['admin'=>$id,'login'=>$login,'first'=>$first];
        $options['rp'] = ['name'=>'Duavia','id'=>$rp];
        $options['user'] = ['id'=>adminBase64($id),'name'=>$login,'displayName'=>$login];
        $options['attestation'] = 'none';
        $options['authenticatorSelection'] = ['residentKey'=>'required','requireResidentKey'=>true,'userVerification'=>'required'];
        foreach (ADMIN_ALGORITHMS as $alg) $options['pubKeyCredParams'][] = ['type'=>'public-key','alg'=>$alg];
    } else {
        $options += ['rpId'=>$rp,'userVerification'=>'required'];
    }
    $ticket = adminToken();
    adminTicket($ticket,$ceremony);
    return ['ticket'=>$ticket,'options'=>json_encode(['publicKey'=>$options])];
}

function adminRegister(PDO $db, array $ceremony, $key, array $proof): array
{
    $admin = $ceremony['admin'];
    $login = $ceremony['login'];
    $recovery = adminToken();
    $params = [$proof['id'],$proof['key'],$proof['count'],md5($recovery,true)];
    if ($ceremony['first']) {
        if (!adminRun($db,"SELECT scope_id FROM ixl_scopes WHERE scope_id='default' FOR UPDATE")->fetchColumn()) fail(409,'scope');
        if (adminRun($db,'SELECT admin_id FROM ixl_admins LIMIT 1 FOR UPDATE')->fetchColumn()) fail(409,'account');
        $path = getenv('DUAVIA_HOME').'/enrollment';
        if (!is_string($key) || !is_file($path)) fail(403,'invalid-enrollment');
        $enrollment = readPasskeyFile($path,true);
        if ($enrollment['expires'] < time() || !hash_equals($enrollment['token'],$key)) fail(403,'invalid-enrollment');
        adminRun($db,"INSERT INTO ixl_admins(admin_id,login,credential_id,public_key,signature_count,status,recovery,created_at)
            VALUES(?,?,?,?,?,'active',?,UTC_TIMESTAMP(6))",array_merge([$admin,$login],$params));
        adminRun($db,"INSERT INTO ixl_admin_roles(scope_id,admin_id,role) VALUES ('default',?,'Admin')",[$admin]);
    } else {
        if ($admin !== adminKey($db,$login,$key)) fail(401,'passkey');
        $params[] = $admin;
        adminRun($db,"UPDATE ixl_admins SET credential_id=?,public_key=?,signature_count=?,status='active',
            recovery=?,invite=NULL,invite_until=NULL WHERE admin_id=?",$params);
        adminRun($db,'DELETE FROM ixl_sessions WHERE admin_id=?',[$admin]);
    }
    return [$admin,$login,$recovery];
}

function adminFinish(PDO $db, string $origin, array $body)
{
    if (!is_string($body['ticket'] ?? null) || !is_array($body['credential'] ?? null)) fail(401,'passkey');
    $ceremony = adminTicket($body['ticket']);
    if ($ceremony['origin'] !== $origin) fail(401,'passkey');
    $proof = adminProof($body['credential'],$ceremony);
    $db->beginTransaction();
    try {
        $registration = isset($ceremony['admin']);
        if ($registration) {
            list($admin,$login,$recovery) = adminRegister($db,$ceremony,$body['key'] ?? null,$proof);
        } else {
            $account = adminRun($db,"SELECT admin_id,login,signature_count,HEX(public_key) AS public_key FROM ixl_admins
                WHERE credential_id=? AND status='active' FOR UPDATE",[$proof['id']])->fetch(PDO::FETCH_ASSOC);
            if (!$account || !is_string($account['public_key'])) fail(401,'passkey');
            $account['public_key'] = hex2bin($account['public_key']);
            if ($account['public_key']===false || !adminVerify($account,$proof)) fail(401,'passkey');
            $admin = $account['admin_id'];
            $login = $account['login'];
            adminRun($db,'UPDATE ixl_admins SET signature_count=? WHERE admin_id=?',[$proof['count'],$admin]);
        }
        list($token,$scopes) = adminIssue($db,$admin,$login,$registration);
        $db->commit();
    } catch (Throwable $e) {
        if ($db->inTransaction()) $db->rollBack();
        throw $e;
    }
    if (!empty($ceremony['first'])) unlink(getenv('DUAVIA_HOME').'/enrollment');
    header('Set-Cookie: __Host-duavia='.$token.'; Path=/; Secure; HttpOnly; SameSite=Strict');
    foreach ($scopes as $scope) adminPublish($scope);
    return $registration ? ['recovery'=>$recovery] : new stdClass();
}
