<?php
declare(strict_types=1);
require_once __DIR__.'/admin_audit.php';

function restPath(string $path, bool $placeholder)
{
    if ($path === '' || $path[0] !== '/' || strpos($path,'//') !== false) fail(422,'invalid-path');
    if ($path === '/') return;
    foreach (explode('/',trim($path,'/')) as $part) {
        if ($placeholder && $part === '{id}') {
            $placeholder = false;
            continue;
        }
        $plain = preg_replace('/%[0-9a-fA-F]{2}/','a',$part);
        $text = rawurldecode($part);
        if (!preg_match('/\A[A-Za-z0-9._~!$&\x27()*+,=:@-]+\z/',$plain)
            || $text === '.' || $text === '..' || strpbrk($text,'/\\{}?#%') !== false
            || preg_match('/[\p{C}\p{Z}]/u',str_replace(' ','',$text)) !== 0) fail(422,'invalid-path');
    }
}

function restRoute(array $route, array $map)
{
    $base = $route['destination'];
    if ($route['channel'] !== 'https' && (!in_array($route['channel'],['aws','cloudflare'],true)
        || !$route['queue_url'])) fail(422,'invalid-endpoint');
    if (!is_string($base) || !preg_match('~\Ahttps://[!-\x7e]+\z~',$base)
        || strpbrk($base,'?#\\') !== false) fail(422,'invalid-endpoint');
    $url = parse_url($base);
    $sapPort = in_array($url['port'] ?? null,[44300,44309],true) && $route['channel'] === 'https' && ($map['connector'] ?? null) === 'sap';
    if (empty($url['host']) || isset($url['user']) || (($url['port'] ?? 443) !== 443 && !$sapPort)) fail(422,'invalid-endpoint');
    if (isset($url['path'])) restPath($url['path'],false);
    $path = $map['path'];
    if (strlen($path)>1024 || strlen(rtrim($base,'/').$path)>2048) fail(422,'invalid-path');
    restPath($path,true);
    $methods = $map['operation']==='delete' ? ['POST','DELETE'] : ['POST','PUT','PATCH'];
    if (!in_array($map['method'],$methods,true) || $map['method']==='DELETE' &&
        (strpos($path,'{id}')===false || $map['fields'])) fail(422,'invalid-mapping');
}

function restAllowed(array $map, array $ops, array $route): array
{
    $op = $map['operation'];
    if ($map['direction']==='outbound') {
        restRoute($route,$map);
        $allowed = $ops['read']['fields'] ?? [];
        return $op==='export' ? array_intersect($allowed,$ops['export']['fields'] ?? []) : $allowed;
    }
    if ($map['method']!=='POST' || $map['path']!=='') fail(422,'invalid-mapping');
    if (!isset($ops[$op])) fail(422,'invalid-operation');
    $rule = $ops[$op];
    $allowed = $op==='delete' ? [] : ($rule['fields'] ?? []);
    $keys = array_keys($map['fields']);
    $expected = $map['format']==='ixl' ? ($rule['expected'] ?? []) : [];
    if (array_diff($rule['required'] ?? [],$keys) || array_diff($expected,$keys)
        || $op!=='create' && !in_array('id',$keys,true)
        || $op==='update' && !array_intersect($allowed,$keys)) fail(422,'invalid-fields');
    return array_merge($allowed,$expected,['id']);
}

function restCompile(array $map, array $allowed): array
{
    $fields = $map['fields'];
    $format = $map['format'];
    if ((!$fields && $map['method']!=='DELETE') || array_diff(array_keys($fields),$allowed)) fail(422,'invalid-fields');
    if ($format==='xml') {
        if (!preg_match('/\A[A-Za-z_][A-Za-z0-9_-]{0,95}\z/',$map['root'])) fail(422,'invalid-xml-root');
    } elseif ($map['root']!=='') fail(422,'unexpected-root');
    $tree = $segments = [];
    foreach ($fields as $field=>$path) {
        if (!is_string($path) || strlen($path)>512) fail(422,'invalid-fields');
        $parts = explode('.',$path);
        if (count($parts)>16) fail(422,'invalid-fields');
        $segments[$field] = $parts;
        $node = &$tree;
        foreach ($parts as $i=>$part) {
            if (!preg_match('/\A[A-Za-z_][A-Za-z0-9_-]*\z/',$part)) fail(422,'invalid-fields');
            if ($format==='xml' && strlen($part)>96) fail(422,'invalid-xml-field');
            if ($i===count($parts)-1) {
                if (isset($node[$part])) fail(422,'invalid-fields');
                $node[$part] = $field;
            } else {
                if (!isset($node[$part])) $node[$part] = [];
                if (!is_array($node[$part])) fail(422,'invalid-fields');
                $node = &$node[$part];
            }
        }
        unset($node);
    }
    if ($format==='ixl') {
        if (($fields['id'] ?? null)!=='id' || array_diff($fields,$allowed)) fail(422,'invalid-fields');
    } elseif (!in_array($format,['xml','json','msgpack'],true)) {
        if ($map['method']==='DELETE') fail(422,'invalid-format');
        work('validateProfile',[$map]);
    }
    $compiled = ['tree'=>(object)$tree,'segments'=>(object)$segments,'route'=>explode('{id}',$map['path'],2)];
    $stored = ['paths'=>(object)$fields,'compiled'=>$compiled];
    if (isset($map['connector']) || isset($map['transforms'])) {
        if ($format!=='json') fail(422,'invalid-format');
        work('validateProfile',[$map]);
        $stored+=array_intersect_key($map,['connector'=>1,'transforms'=>1]);
    }
    if ($format==='ngds') $stored['schema'] = $map['schema'];
    return $stored;
}

function restSnapshot(PDO $db, string $where, array $ids)
{
    $row = adminRun($db,'SELECT connection_id,object_key,direction,operation,method,path,format,root,fields
        FROM ixl_rest_mappings WHERE '.$where,$ids)->fetch(PDO::FETCH_ASSOC);
    if (!$row) return null;
    $data = decodeData($row['fields']);
    if (is_array($data['compiled'] ?? null)) $row+=array_intersect_key($data,['connector'=>1,'transforms'=>1]);
    $row['fields'] = ($row['format']==='ngds' || is_array($data['compiled'] ?? null)) ? $data['paths'] : $data;
    if ($row['format']==='ngds') $row['schema_id'] = md5($data['schema']);
    return $row;
}

function saveRest(PDO $db, array $actor, array $body): array
{
    if (!in_array('Admin',$actor['roles'],true)) fail(403,'permission');
    $columns = ['object_key','direction','operation','method','path','fields','format','root'];
    if (array_diff(array_keys($body),array_merge($columns,['connection_id','schema','remove','connector','transforms']))) fail(422,'invalid-document');
    $connection = $body['connection_id'] ?? null;
    if (!is_string($connection) || !preg_match('/\A[A-Za-z0-9_-]{1,96}\z/',$connection)) fail(422,'invalid-id');
    $key = $body['object_key'] ?? null;
    if (!is_string($key) || !preg_match('/\A[A-Za-z][A-Za-z0-9_]{0,63}\z/',$key)) fail(422,'invalid-name');
    $direction = $body['direction'] ?? null;
    $op = $body['operation'] ?? null;
    if (!in_array($direction,['inbound','outbound'],true)
        || array_key_exists('remove',$body) && !is_bool($body['remove'])) fail(422,'invalid-mapping');
    if (!in_array($op,['create','update','delete'],true)
        && !($op==='export' && $direction==='outbound')) fail(422,'invalid-operation');
    $ids = [$actor['scope'],$connection,$key,$direction,$op];
    $where = 'scope_id=? AND connection_id=? AND object_key=? AND direction=? AND operation=?';
    $db->beginTransaction();
    $committed = false;
    register_shutdown_function(static function () use ($db,$actor,$connection,&$committed) {
        if ($committed) return;
        if ($db->inTransaction()) $db->rollBack();
        adminAudit($db,$actor,'restMapping',$connection,'denied');
        adminPublish($actor['scope']);
    });
    $route = adminRun($db,'SELECT channel,destination,queue_url FROM ixl_connections
        WHERE scope_id=? AND connection_id=? FOR UPDATE',[$actor['scope'],$connection])->fetch(PDO::FETCH_ASSOC);
    if (!$route) fail(404,'connection');
    $before = restSnapshot($db,$where,$ids);
    $map = [];
    if (!empty($body['remove'])) {
        if (!$before) fail(404,'not-found');
        adminRun($db,'DELETE FROM ixl_rest_mappings WHERE '.$where,$ids);
    } else {
        if (array_key_exists('connector',$body)) {
            if (!is_string($body['connector'])) fail(422,'invalid-connector');
            $map['connector']=$body['connector'];
        }
        if (array_key_exists('transforms',$body)) {
            if (!is_array($body['transforms'])) fail(422,'invalid-transform');
            $map['transforms']=(object)$body['transforms'];
        }
        foreach ($columns as $name) {
            $value = $body[$name] ?? null;
            if ($name==='fields' ? !is_array($value) : !is_string($value)) fail(422,'invalid-mapping');
            $map[$name] = $value;
        }
        if ($map['format']==='ngds') {
            $map['schema'] = $body['schema'] ?? null;
            if (!is_string($map['schema']) || strlen($map['schema'])>524288) fail(422,'invalid-ngds-schema');
        } elseif (array_key_exists('schema',$body)) fail(422,'invalid-format');
        $raw = adminRun($db,"SELECT definition FROM ixl_objects WHERE object_key=? AND status='active'
            FOR SHARE",[$key])->fetchColumn();
        if (!$raw) fail(404,'not-found');
        $allowed = restAllowed($map,decodeData($raw)['operations'],$route);
        $stored = json_encode(restCompile($map,$allowed),JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
        if ($stored===false) fail(422,'invalid-fields');
        $values = [$map['method'],$map['path'],$stored,$map['format'],$map['root']];
        if ($before !== null) {
            adminRun($db,'UPDATE ixl_rest_mappings SET method=?,path=?,fields=?,format=?,root=? WHERE '.$where,
                array_merge($values,$ids));
        } else {
            adminRun($db,'INSERT INTO ixl_rest_mappings(scope_id,connection_id,'.implode(',',$columns).')
                VALUES(?,?,?,?,?,?,?,?,?,?)',array_merge($ids,$values));
        }
        $map['fields'] = (object)$map['fields'];
    }
    $after = restSnapshot($db,$where,$ids);
    adminAudit($db,$actor,'restMapping',$connection,'ok',$before,$after);
    $db->commit();
    $committed = true;
    adminPublish($actor['scope']);
    return $map;
}
