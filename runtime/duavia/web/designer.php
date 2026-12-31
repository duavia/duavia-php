<?php
declare(strict_types=1);

require_once __DIR__.'/admin_audit.php';

function editorLock()
{
    $lock = fopen(getenv('DUAVIA_HOME').'/editor.lock', 'c');
    if (!$lock || !flock($lock, LOCK_EX)) fail(503);
    return $lock;
}

function designerAllowed(array $actor): bool
{
    return $actor['scope'] === 'default' &&
        (in_array('Admin', $actor['roles'], true) || in_array('Designer', $actor['roles'], true));
}

function designer(PDO $db, array $actor, array $body): array
{
    if (!designerAllowed($actor)) fail(403, 'permission');
    $key = $body['object_key'] ?? null;
    if ($key !== null && (!is_string($key) || !preg_match('/\A[a-z][a-z0-9_]{0,37}\z/', $key))) fail(422, 'object-key');
    $entry = adminRun($db, 'SELECT draft,definition,status FROM ixl_objects WHERE object_key=?', [$key])->fetch(PDO::FETCH_ASSOC);
    if ($entry) {
        foreach (['draft','definition'] as $name) {
            if ($entry[$name] === null) continue;
            $item = json_decode($entry[$name]);
            if (!is_object($item)) fail(503);
            unset($item->execution);
            $entry[$name] = json_encode($item);
        }
    }
    $references = [];
    $query = $db->query('SELECT object_key,definition FROM ixl_objects WHERE definition IS NOT NULL ORDER BY object_key');
    while ($row = $query->fetch(PDO::FETCH_ASSOC)) {
        $definition = decodeData($row['definition']);
        $references[] = ['key'=>$row['object_key'], 'table'=>$definition['root']];
    }
    $raw = file_get_contents(getenv('DUAVIA_HOME').'/metadata');
    if ($raw === false) fail(503);
    return ['catalog'=>decodeData(decrypt($raw)), 'entry'=>$entry ?: new stdClass(), 'references'=>$references];
}

function objectPath($path): array
{
    if (!is_string($path) || !preg_match('/\A([a-zA-Z][a-zA-Z0-9_]{0,63})\.([a-zA-Z][a-zA-Z0-9_]{0,63})\z/', $path, $parts)
        || strncasecmp($parts[1], 'ixl_', 4) === 0) {
        throw new InvalidArgumentException('invalid-source');
    }
    return [$parts[1], $parts[2]];
}

function compileObject(array $definition): array
{
    $key = $definition['key'] ?? null;
    if (!is_string($key) || !preg_match('/\A[a-z][a-z0-9_]{0,37}\z/', $key)) {
        throw new InvalidArgumentException('object-key');
    }
    $label = $definition['label'] ?? null;
    if (!is_string($label) || !preg_match('/\A.{1,160}\z/us', $label)) {
        throw new InvalidArgumentException('invalid-label');
    }
    $fields = $definition['fields'] ?? [];
    if (!is_array($fields) || array_values($fields) !== $fields) throw new InvalidArgumentException('invalid-fields');
    $plan = $used = [];
    foreach ($fields as $i=>$field) {
        if (!is_array($field)) throw new InvalidArgumentException('invalid-fields');
        if (($field['calc'] ?? null) === []) $definition['fields'][$i]['calc'] = new stdClass();
        $name = $field['key'] ?? '';
        if ($name === '') continue;
        if (!is_string($name) || !preg_match('/\A[a-zA-Z][a-zA-Z0-9_]{0,63}\z/', $name)
            || isset($used[strtolower($name)])) throw new InvalidArgumentException('invalid-fields');
        $used[strtolower($name)] = true;
        $step = [];
        foreach (['source'=>'read','target'=>'write'] as $input=>$output) {
            if (isset($field[$input]) && $field[$input] !== '') $step[$output] = objectPath($field[$input]);
        }
        if (isset($field['calc'])) {
            $args = $field['calc']['args'] ?? [];
            if (!is_array($field['calc']) || !is_array($args) || $args !== array_values($args)) {
                throw new InvalidArgumentException('invalid-fields');
            }
            $step['args'] = [];
            foreach ($args as $path) {
                if ($path === '') {
                    $step['args'] = [];
                    break;
                }
                $step['args'][] = objectPath($path);
            }
        }
        $plan[$name] = $step ?: new stdClass();
    }
    if (($definition['identity']['tenant'] ?? null) === []) $definition['identity']['tenant'] = new stdClass();
    foreach (['operations','identity'] as $group) {
        if (!isset($definition[$group])) continue;
        if (!is_array($definition[$group]) && !is_object($definition[$group])) throw new InvalidArgumentException('invalid');
        if ($definition[$group] === []) $definition[$group] = new stdClass();
    }
    foreach (($definition['operations'] ?? []) as $op=>$rule) {
        if ($rule === []) $definition['operations'][$op] = new stdClass();
    }
    $definition['execution'] = ['fields'=>$plan ?: new stdClass()];
    return $definition;
}

function readDraft(PDO $db, string $key): array
{
    if (!preg_match('/\A[a-z][a-z0-9_]{0,37}\z/', $key)) fail(422, 'object-key');
    $raw = adminRun($db, 'SELECT draft FROM ixl_objects WHERE object_key=? AND draft IS NOT NULL', [$key])->fetchColumn();
    if ($raw === false) fail(409, 'draft');
    $definition = decodeData($raw);
    if (($definition['key'] ?? null) !== $key) fail(409, 'draft');
    try {
        return compileObject($definition);
    } catch (InvalidArgumentException $error) {
        fail(422, $error->getMessage());
    }
}

function draftSnapshot(PDO $db, string $key)
{
    $row = adminRun($db, 'SELECT status,draft,definition FROM ixl_objects WHERE object_key=? FOR UPDATE',
        [$key])->fetch(PDO::FETCH_ASSOC);
    if (!$row) return null;
    $snapshot = ['status'=>$row['status']];
    foreach (['draft','definition'] as $group) {
        if ($row[$group] === null) continue;
        $item = json_decode($row[$group], true);
        if (!is_array($item['fields'] ?? null) || !is_array($item['operations'] ?? null)) continue;
        $fields = [];
        foreach ($item['fields'] as $field) {
            $name = $field['key'] ?? null;
            if (is_string($name) && preg_match('/\A[a-zA-Z][a-zA-Z0-9_]{0,63}\z/', $name)) $fields[] = $name;
        }
        $operations = array_intersect(['create','delete','export','read','update'], array_keys($item['operations']));
        $snapshot[$group] = ['fields'=>$fields, 'operations'=>array_values($operations)];
    }
    return $snapshot;
}

function saveDraft(PDO $db, array $actor, array $body): array
{
    $key = is_string($body['object_key'] ?? null) ? $body['object_key'] : '';
    try {
        if (!designerAllowed($actor)) throw new DomainException('permission');
        if (array_key_exists('createOnly',$body) && !is_bool($body['createOnly'])) throw new InvalidArgumentException('invalid');
        $definition = $body['definition'] ?? null;
        if (!is_array($definition) || ($definition['key'] ?? null) !== $key) {
            throw new InvalidArgumentException('object-key');
        }
        $json = json_encode(compileObject($definition));
        if ($json === false) throw new InvalidArgumentException('invalid');
        $db->beginTransaction();
        $before = draftSnapshot($db, $key);
        if ($before !== null && empty($body['createOnly'])) {
            adminRun($db, 'UPDATE ixl_objects SET draft=?,label=IF(definition IS NULL,?,label),updated_at=UTC_TIMESTAMP(6)
                WHERE object_key=?', [$json,$definition['label'],$key]);
        } else {
            adminRun($db, 'INSERT INTO ixl_objects(object_key,label,draft,updated_at) VALUES(?,?,?,UTC_TIMESTAMP(6))',
                [$key,$definition['label'],$json]);
        }
        adminAudit($db, $actor, 'draft', $key, 'ok', $before, draftSnapshot($db, $key));
        $db->commit();
    } catch (Throwable $error) {
        if ($db->inTransaction()) $db->rollBack();
        adminAudit($db, $actor, 'draft', $key, 'denied');
        adminPublish($actor['scope']);
        if ($error instanceof DomainException) fail(403, 'permission');
        if ($error instanceof InvalidArgumentException) fail(422, $error->getMessage());
        if ($error instanceof PDOException && $error->getCode() === '23000') fail(409, 'conflict');
        throw $error;
    }
    adminPublish($actor['scope']);
    return [];
}
