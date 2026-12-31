<?php
declare(strict_types=1);

function dashboard(PDO $pdo, string $scope, array $state): array
{
    $metrics = [
        'runtime' => (bool)$state['running'], 'cdc' => $state['cdc'], 'lag' => (int)$state['cdc_lag_ms'],
        'paused' => (bool)$state['paused'], 'exclusive' => (bool)$state['exclusive']
    ];
    $run = static function (string $sql, array $params = []) use ($pdo, $scope): array {
        $statement = adminRun($pdo,$sql,$params ?: [$scope]);
        return $statement->fetchAll(PDO::FETCH_ASSOC);
    };
    $now = new DateTimeImmutable('now', new DateTimeZone('UTC'));
    $start = $now->setTime((int)$now->format('H'), (int)$now->format('i'))->modify('-59 minutes');
    $since = $start->format('Y-m-d H:i:s');
    $until = $start->modify('+60 minutes')->format('Y-m-d H:i:s');
    $history = [];
    $stream = [];
    for ($i = 0; $i < 60; $i++) {
        $history[] = ['time' => $start->modify("+$i minutes")->format(DATE_ATOM), 'inbox' => 0, 'outbox' => 0];
    }
    foreach (['connections', 'inbox', 'deliveries', 'exports'] as $view) {
        $metrics[$view] = $run("SELECT status,COUNT(*) AS total FROM ixl_$view WHERE scope_id=? GROUP BY status");
        foreach ($metrics[$view] as $i => $item) {
            $metrics[$view][$i]['total'] = (int)$item['total'];
        }
    }
    $metrics['outbox'] = $run("SELECT COUNT(*) AS total,MIN(created_at) AS oldest
        FROM ixl_outbox WHERE scope_id=? AND planned_at IS NULL")[0];
    $metrics['outbox']['total'] = (int)$metrics['outbox']['total'];
    if ($metrics['outbox']['oldest'] !== null) {
        $first = new DateTimeImmutable($metrics['outbox']['oldest'], new DateTimeZone('UTC'));
        $metrics['outbox']['oldest'] = max(0, $now->getTimestamp() - $first->getTimestamp());
    }
    $metrics['expired'] = (int)$run("SELECT COUNT(*) AS amount FROM ixl_deliveries WHERE scope_id=? AND status='processing'
        AND lease_until<UTC_TIMESTAMP(6)")[0]['amount'];
    $metrics['position'] = $run("SELECT planned_at,cdc_position FROM ixl_outbox WHERE scope_id=? AND planned_at IS NOT NULL
        ORDER BY planned_at DESC LIMIT 1");
    $metrics['activity'] = $run("SELECT actor,operation,resource,result,created_at,correlation_id FROM ixl_audit
        WHERE scope_id=? ORDER BY created_at DESC LIMIT 7");
    foreach (['inbox','outbox'] as $table) {
        $points = $run("SELECT DATE_FORMAT(created_at,'%Y-%m-%d %H:%i:00') AS bucket,COUNT(*) AS amount
            FROM ixl_$table WHERE scope_id=? AND created_at>=? AND created_at<? GROUP BY bucket",
            [$scope,$since,$until]);
        foreach ($points as $row) {
            $bucket = new DateTimeImmutable($row['bucket'], new DateTimeZone('UTC'));
            $index = intdiv($bucket->getTimestamp() - $start->getTimestamp(),60);
            $history[$index][$table] = (int)$row['amount'];
        }
        $status = $table === 'inbox' ? 'status' : "IF(planned_at IS NULL,'pending','planned') AS status";
        $items = $run("SELECT created_at,object_key,operation,correlation_id,$status
            FROM ixl_$table WHERE scope_id=? ORDER BY created_at DESC LIMIT 8");
        foreach ($items as $item) {
            $item['created_at'] = str_replace(' ', 'T', $item['created_at']) . 'Z';
            $stream[] = ['view' => $table] + $item;
        }
    }
    usort($stream, static function (array $a, array $b): int {
        return strcmp($b['created_at'], $a['created_at']);
    });
    $metrics['stream'] = array_slice($stream, 0, 8);
    $metrics['history'] = $history;
    return ['metrics' => $metrics, 'queues' => (object)($state['queue_metrics'][$scope] ?? [])];
}
