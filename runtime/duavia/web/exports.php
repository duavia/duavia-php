<?php
declare(strict_types=1);

function deliveryStats(PDO $db, array $client, array $batch): array
{
    $totals = adminRun($db,"SELECT COUNT(CASE WHEN d.status='accepted' THEN 1 END) AS accepted,
        COUNT(CASE WHEN d.status='published' THEN 1 END) AS published,
        COUNT(CASE WHEN d.status IN ('blocked','failed','abandoned') THEN 1 END) AS failed
        FROM ixl_outbox o JOIN ixl_deliveries d ON d.event_id=o.event_id AND d.scope_id=o.scope_id
        WHERE o.scope_id=? AND d.destination_id=? AND o.batch_id=?",array_merge($client,[$batch['batch_id']]))
        ->fetch(PDO::FETCH_ASSOC);
    $batch['captured'] = (int)$batch['captured'];
    return $batch + array_map('intval',$totals) + ['pending'=>$batch['captured']-array_sum($totals)];
}

function visibleExport(array $row)
{
    $ops = decodeData($row['definition'])['operations'];
    foreach ([$ops['read']['fields'] ?? [],$ops['export']['fields'] ?? [],
              decodeData($row['read_fields']),decodeData($row['export_fields']),decodeData($row['out_fields'])] as $fields) {
        if (!in_array('id',$fields,true)) return null;
    }
    return array_intersect_key($row,array_flip(['batch_id','object_key','status','captured']));
}

function exportsApi(PDO $db, array $client, array $route)
{
    $limit = pageLimit();
    $sql = "SELECT e.batch_id,e.object_key,e.status,e.captured,o.definition,
        p.fields AS export_fields,r.fields AS read_fields,d.fields AS out_fields
        FROM ixl_exports e JOIN ixl_objects o USING(object_key)
        JOIN ixl_permissions p USING(scope_id,connection_id,object_key)
        JOIN ixl_permissions r USING(scope_id,connection_id,object_key)
        JOIN ixl_permissions d USING(scope_id,connection_id,object_key)
        WHERE e.scope_id=? AND e.connection_id=? AND o.status='active'
        AND p.direction='inbound' AND p.operation='export'
        AND r.direction='inbound' AND r.operation='read'
        AND d.direction='outbound' AND d.operation='export' ";
    if (!isset($route[1])) {
        $context = array_merge($client,['export-list']);
        $rows = adminRun($db,$sql.'AND e.batch_id>? ORDER BY e.batch_id LIMIT '.($limit+1),
            array_merge($client,[cursorFor($context) ?? '']))->fetchAll(PDO::FETCH_ASSOC);
        $items = [];
        foreach (array_slice($rows,0,$limit) as $row) {
            $entry = visibleExport($row);
            if ($entry) $items[] = deliveryStats($db,$client,$entry);
        }
        pageResult($context,$items,count($rows)>$limit ? $rows[$limit-1]['batch_id'] : null);
    }
    $batch = $route[1];
    $row = adminRun($db,$sql.'AND e.batch_id=?',array_merge($client,[$batch]))->fetch(PDO::FETCH_ASSOC);
    $entry = $row ? visibleExport($row) : null;
    if (!$entry) fail(404,'not-found');
    if (!isset($route[2])) sendJson(deliveryStats($db,$client,$entry));
    $context = array_merge($client,['items',$batch]);
    $rows = adminRun($db,'SELECT local_key,data FROM ixl_export_items
        WHERE scope_id=? AND connection_id=? AND batch_id=? AND local_key>? ORDER BY local_key LIMIT '.($limit+1),
        array_merge($client,[$batch,cursorFor($context) ?? '']))->fetchAll(PDO::FETCH_ASSOC);
    $items = work('project',array_merge($client,[$entry['object_key'],array_slice($rows,0,$limit)]));
    pageResult($context,$items,count($rows)>$limit ? $rows[$limit-1]['local_key'] : null);
}
