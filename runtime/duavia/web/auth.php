<?php
declare(strict_types=1);

require_once __DIR__.'/admin_audit.php';

function adminBase64(string $bytes): string
{
    return rtrim(strtr(base64_encode($bytes),'+/','-_'),'=');
}

function adminToken(): string
{
    return adminBase64(random_bytes(32));
}

function adminVerifier(): string
{
    $cookie = $_COOKIE['__Host-duavia'] ?? '';
    if (!is_string($cookie) || !preg_match('/^[a-zA-Z0-9_-]{43}$/D',$cookie)) fail(401,'session');
    return md5($cookie,true);
}

function adminSession(PDO $db): array
{
    $info = adminRun($db,"SELECT a.admin_id,a.login,s.csrf FROM ixl_sessions s JOIN ixl_admins a USING(admin_id)
        WHERE s.verifier=? AND s.expires_at>UTC_TIMESTAMP(6) AND a.status='active'",[adminVerifier()])->fetch(PDO::FETCH_ASSOC);
    if (!$info) fail(401,'session');
    $roles = adminRun($db,'SELECT scope_id,role FROM ixl_admin_roles WHERE admin_id=? ORDER BY scope_id',
        [$info['admin_id']])->fetchAll(PDO::FETCH_ASSOC);
    if (!$roles) fail(403,'permission');
    return ['admin'=>$info['admin_id'],'user'=>$info['login'],'roles'=>$roles,'csrf'=>decrypt($info['csrf'])];
}

function adminActor(PDO $db, string $scope, bool $events): array
{
    $session = adminSession($db);
    $roles = [];
    foreach ($session['roles'] as $entry) {
        if ($entry['scope_id'] === $scope) $roles[] = $entry['role'];
    }
    if (!$roles) fail(403,'permission');
    if (!$events) {
        if (!hash_equals($session['csrf'],$_SERVER['HTTP_X_CSRF'] ?? '')) fail(403,'csrf');
        $active = adminRun($db,'UPDATE ixl_sessions SET expires_at=UTC_TIMESTAMP(6)+INTERVAL 30 MINUTE
            WHERE verifier=? AND expires_at>UTC_TIMESTAMP(6)',[adminVerifier()]);
        if ($active->rowCount() !== 1) {
            if (!$db->odbc) fail(401,'session');
            $active->closeCursor();
            if (!adminRun($db,'SELECT 1 FROM ixl_sessions WHERE verifier=? AND expires_at>UTC_TIMESTAMP(6)',
                [adminVerifier()])->fetchColumn()) fail(401,'session');
        }
    }
    return ['admin'=>$session['admin'],'login'=>$session['user'],'scope'=>$scope,'roles'=>$roles];
}

function adminIssue(PDO $db, string $admin, string $login, bool $register): array
{
    $scopes = adminRun($db,'SELECT DISTINCT scope_id FROM ixl_admin_roles WHERE admin_id=?',
        [$admin])->fetchAll(PDO::FETCH_COLUMN);
    if (!$scopes) fail(403,'permission');
    $previous = $_COOKIE['__Host-duavia'] ?? '';
    if (is_string($previous) && strlen($previous) === 43) {
        adminRun($db,'DELETE FROM ixl_sessions WHERE verifier=?',[md5($previous,true)]);
    }
    $token = adminToken();
    adminRun($db,'DELETE FROM ixl_sessions WHERE expires_at<=UTC_TIMESTAMP(6)');
    adminRun($db,'INSERT INTO ixl_sessions(verifier,admin_id,csrf,expires_at)
        VALUES(?,?,?,UTC_TIMESTAMP(6)+INTERVAL 30 MINUTE)',[md5($token,true),$admin,seal(adminToken())]);
    foreach ($scopes as $scope) {
        adminAudit($db,['scope'=>$scope,'login'=>$login],$register ? 'enroll' : 'login',$login,'ok');
    }
    return [$token,$scopes];
}

function adminPublish(string $scope)
{
    foreach (glob(getenv('DUAVIA_HOME').'/sse-'.md5($scope).'-*') as $path) {
        $socket = @stream_socket_client('udg://'.$path,$code,$error,0);
        if (!$socket) continue;
        stream_set_blocking($socket,false);
        @fwrite($socket,'1');
        fclose($socket);
    }
}
