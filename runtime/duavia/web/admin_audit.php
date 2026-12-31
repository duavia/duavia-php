<?php
declare(strict_types=1);

function adminAudit(PDO $db, array $actor, string $action, string $resource, string $result, $before = null, $after = null)
{
    $changes = null;
    if ($result === 'ok' && $before !== $after) {
        $changes = json_encode(['before'=>$before, 'after'=>$after]);
        if ($changes === false) throw new InvalidArgumentException('invalid');
    }
    if (!preg_match('/\A[A-Za-z0-9._@+-]{1,128}\z/', $resource)) $resource = $action;
    adminRun($db, 'INSERT INTO ixl_audit(scope_id,actor,operation,resource,result,correlation_id,changes,created_at)
        VALUES(?,?,?,?,?,?,?,UTC_TIMESTAMP(6))', [$actor['scope'], $actor['login'], $action, $resource, $result, adminToken(), $changes]);
}
