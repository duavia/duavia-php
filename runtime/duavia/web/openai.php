<?php
declare(strict_types=1);
require_once __DIR__.'/admin_audit.php';

function aiCheck($ok, string $code = 'ai-response', int $status = 422)
{
    if (!$ok) throw new DomainException($code,$status);
}

function aiKey($key): bool
{
    return is_string($key) && preg_match('#\A[A-Za-z0-9._~+/=-]{1,2048}\z#',$key);
}

function aiStrings($values): bool
{
    if (!is_array($values) || !$values) return false;
    foreach ($values as $v) if (!is_string($v) || $v==='') return false;
    return true;
}

function aiSettings(string $file, stdClass $body): array
{
    if (!(array)$body) return ['connected'=>is_file($file)];
    $key = $body->apiKey ?? null;
    aiCheck(count((array)$body)===1 && ($key==='' || aiKey($key)), 'ai-config');
    if ($key==='') {
        aiCheck(!is_file($file) || @unlink($file),'ai-config',503);
        return ['connected'=>false];
    }
    $data = seal($key);
    $tmp = $file.'.'.bin2hex(random_bytes(16));
    $mask = umask(0077);
    $fp = @fopen($tmp,'xb');
    umask($mask);
    aiCheck($fp!==false,'ai-config',503);
    try {
        aiCheck(fwrite($fp,$data)===strlen($data) && fflush($fp),'ai-config',503);
        if (function_exists('fsync')) aiCheck(fsync($fp),'ai-config',503);
        fclose($fp);
        aiCheck(@rename($tmp,$file),'ai-config',503);
    } finally {
        if (is_resource($fp)) fclose($fp);
        if (is_file($tmp)) @unlink($tmp);
    }
    return ['connected'=>true];
}

function aiSelection(stdClass $body): array
{
    $language = $body->language ?? null;
    $description = property_exists($body,'description') ? $body->description : '';
    $manual = property_exists($body,'tables');
    $names = $body->tables ?? null;
    aiCheck(!array_diff(array_keys((array)$body),['language','description','tables'])
        && in_array($language,['en','ro','de','fr','it','es'],true)
        && is_string($description) && preg_match('/\A.{0,3000}\z/us',$description)
        && ($manual ? aiStrings($names) && count($names)<=8 && count(array_unique($names))===count($names)
            : preg_match('/[^\s\x{FEFF}]/u',$description)),'ai-selection');
    $raw = @file_get_contents(getenv('DUAVIA_HOME').'/metadata');
    aiCheck($raw!==false,'ai-config',503);
    $catalog = json_decode(decrypt($raw),true);
    aiCheck(is_array($catalog['tables'] ?? null),'ai-config',503);
    $tables = [];
    foreach ($catalog['tables'] as $table) {
        $name = $table['name'];
        if (is_string($name) && preg_match('/\A[A-Za-z][A-Za-z0-9_]{0,63}\z/',$name)
            && strncasecmp($name,'ixl_',4)!==0) $tables[$name] = $table;
    }
    if (!$manual) $names = array_keys($tables);
    aiCheck($names,'ai-no-match');
    $members = array_fill_keys($names,true);
    $root = $manual ? $names[0] : null;
    $selected = [];
    foreach ($names as $name) {
        aiCheck(isset($tables[$name]),'ai-selection');
        $table = $tables[$name];
        $columns = $indexes = $foreignKeys = [];
        foreach ($table['columns'] as $c) {
            aiCheck(aiStrings([$c['name'],$c['type']]),'ai-selection');
            $columns[] = ['name'=>$c['name'],'type'=>$c['type'],'nullable'=>in_array($c['nullable'],[true,'YES'],true)];
        }
        foreach ($table['indexes'] as $i) {
            if (!empty($i['partial']) || !aiStrings([$i['name']]) || !aiStrings($i['columns'])) continue;
            $indexes[] = ['name'=>$i['name'],'unique'=>(bool)$i['unique'],'columns'=>$i['columns']];
        }
        foreach ($table['foreignKeys'] as $fk) {
            if (empty($fk['local']) || !isset($members[$fk['target']]) || !aiStrings([$fk['name']])
                || !aiStrings($fk['columns']) || !aiStrings($fk['references'])) continue;
            $foreignKeys[] = ['name'=>$fk['name'],'target'=>$fk['target'],
                'columns'=>$fk['columns'],'references'=>$fk['references']];
        }
        $selected[] = compact('name','columns','indexes','foreignKeys');
    }
    $input = json_encode(['language'=>$language,'description'=>$description,'root'=>$root,'tables'=>$selected],
        JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    aiCheck($input!==false && strlen($input)<=600*1024,'ai-catalog');
    return [$input,$members,$root];
}

function aiProposal(string $raw, array $members, $root, string $description): stdClass
{
    $result = json_decode($raw);
    aiCheck(($result->status ?? '')==='completed' && !isset($result->error) && !isset($result->incomplete_details)
        && is_array($result->output ?? null));
    $content = null;
    foreach ($result->output as $item) {
        if (($item->type ?? '')==='reasoning' && ($item->status ?? 'completed')==='completed') continue;
        aiCheck($content===null && ($item->type ?? '')==='message' && ($item->role ?? '')==='assistant'
            && ($item->status ?? '')==='completed' && is_array($item->content ?? null) && count($item->content)===1);
        $content = $item->content[0];
        aiCheck(($content->type ?? '')==='output_text' && is_string($content->text ?? null));
    }
    aiCheck($content!==null);
    $proposal = json_decode($content->text);
    aiCheck(is_object($proposal) && count((array)$proposal)===7 && is_string($proposal->root ?? null)
        && is_string($proposal->partner ?? null)
        && is_string($proposal->key ?? null) && is_string($proposal->label ?? null)
        && is_array($proposal->relations ?? null) && count($proposal->relations)<=7
        && is_array($proposal->identity ?? null) && is_array($proposal->fields ?? null));
    aiCheck($proposal->identity || $proposal->fields,'ai-no-match');
    $partner = $proposal->partner;
    if ($partner!=='') {
        aiCheck($proposal->fields && preg_match('/\A(?!\s)[^\p{Cc}\p{Cf}\p{Zl}\p{Zp}]{1,96}(?<!\s)\z/u',$partner)
            && preg_match('/(?<![\p{L}\p{N}\p{M}_])'.preg_quote($partner,'/').'(?![\p{L}\p{N}\p{M}_])/u',$description),
            'ai-no-match');
    }
    aiCheck(isset($members[$proposal->root]) && ($root===null || $root===$proposal->root)
        && preg_match('/\A[a-z][a-z0-9_]{0,37}\z/',$proposal->key) && $proposal->label!=='' && aiStrings($proposal->identity));
    foreach ($proposal->relations as $link) {
        aiCheck(is_object($link) && count((array)$link)===2 && aiStrings([$link->parent ?? null,$link->foreignKey ?? null]));
    }
    foreach ($proposal->fields as $field) {
        aiCheck(is_object($field) && count((array)$field)===2 && aiStrings([$field->key ?? null,$field->source ?? null]));
    }
    return $proposal;
}

function aiSuggest(PDO $db, string $file, stdClass $body): array
{
    $encrypted = @file_get_contents($file);
    aiCheck($encrypted!==false,'ai-config');
    $key = decrypt($encrypted);
    aiCheck(aiKey($key),'ai-config');
    $contract = @file_get_contents(__DIR__.'/../contracts/openai.json');
    aiCheck($contract!==false,'ai-config',503);
    $request = json_decode($contract);
    aiCheck(($request->store ?? null)===false && ($request->text->format->type ?? '')==='json_schema'
        && ($request->text->format->strict ?? null)===true,'ai-config',503);
    list($request->input,$members,$root) = aiSelection($body);
    $options = stream_context_create([
        'http'=>['method'=>'POST','header'=>["Authorization: Bearer ".$key,'Content-Type: application/json','Connection: close'],
            'content'=>json_encode($request),'timeout'=>60,'follow_location'=>0,'max_redirects'=>0,'ignore_errors'=>true],
        'ssl'=>['verify_peer'=>true,'verify_peer_name'=>true,'peer_name'=>'api.openai.com']
    ]);
    $raw = @file_get_contents('https://api.openai.com/v1/responses',false,$options,0,1048577);
    $headers = function_exists('http_get_last_response_headers') ? http_get_last_response_headers() : ($http_response_header ?? []);
    $status = (int)(explode(' ',$headers[0] ?? '')[1] ?? 0);
    aiCheck(!in_array($status,[401,403],true),'ai-config');
    aiCheck($status===200 && $raw!==false,'ai-request',503);
    aiCheck(strlen($raw)<=1048576);
    $proposal = aiProposal($raw,$members,$root,$body->description ?? '');
    $found = adminRun($db,"SELECT 1 FROM ixl_objects WHERE object_key=?
        AND (?=0 OR status<>'paused' OR draft IS NOT NULL OR definition IS NOT NULL)",
        [$proposal->key,(int)($proposal->partner!=='')])->fetchColumn();
    aiCheck($found===false,'ai-selection');
    return ['proposal'=>$proposal];
}

function openai(PDO $db, array $actor, string $action, stdClass $body): array
{
    $file = getenv('DUAVIA_HOME').'/openai';
    try {
        aiCheck($actor['scope']==='default' && in_array('Admin',$actor['roles'],true),'permission',403);
        $value = $action==='aiSettings' ? aiSettings($file,$body) : aiSuggest($db,$file,$body);
    } catch (Throwable $error) {
        adminAudit($db,$actor,$action,'OpenAI','denied');
        if ($error instanceof DomainException) fail($error->getCode(),$error->getMessage());
        fail(503,'ai-config');
    }
    adminAudit($db,$actor,$action,'OpenAI','ok');
    if ($action!=='aiSettings' || isset($body->apiKey)) adminPublish($actor['scope']);
    return $value;
}
