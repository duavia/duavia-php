<?php
declare(strict_types=1);
require_once __DIR__.'/admin_audit.php';
require_once __DIR__.'/ai_partner.php';

function aiCheck($ok, string $code = 'ai-response', int $status = 422)
{
    if (!$ok) throw new DomainException($code,$status);
}

function aiStrings($values): bool
{
    if (!is_array($values) || !$values) return false;
    foreach ($values as $v) if (!is_string($v) || $v==='') return false;
    return true;
}

function aiSelection(stdClass $body): array
{
    $language = $body->language ?? null;
    $description = property_exists($body,'description') ? $body->description : '';
    $manual = property_exists($body,'tables');
    $names = $body->tables ?? null;
    aiCheck(!array_diff(array_keys((array)$body),['language','description','tables','integration'])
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
            $columns[] = ['name'=>$c['name'],'type'=>$c['type'],'nullable'=>in_array($c['nullable'],[true,'YES'],true),
                'generated'=>!empty($c['generated']),'autoIncrement'=>!empty($c['autoIncrement']),
                'hasDefault'=>isset($c['defaultValue'])];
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

function aiProposal($proposal, array $members, $root, string $description): stdClass
{
    aiCheck(is_object($proposal) && count((array)$proposal)===8 && is_string($proposal->root ?? null)
        && is_string($proposal->partner ?? null) && is_object($proposal->ownership ?? null)
        && is_string($proposal->key ?? null) && is_string($proposal->label ?? null)
        && is_array($proposal->relations ?? null) && count($proposal->relations)<=7
        && is_array($proposal->identity ?? null) && is_array($proposal->fields ?? null));
    aiCheck($proposal->identity || $proposal->fields,'ai-no-match');
    aiCheck(isset($members[$proposal->root]) && ($root===null || $root===$proposal->root)
        && preg_match('/\A[a-z][a-z0-9_]{0,37}\z/',$proposal->key) && $proposal->label!=='' && aiStrings($proposal->identity));
    foreach ($proposal->relations as $link) {
        aiCheck(is_object($link) && count((array)$link)===2 && aiStrings([$link->parent ?? null,$link->foreignKey ?? null]));
    }
    foreach ($proposal->fields as $field) {
        aiCheck(is_object($field) && count((array)$field)===2 && aiStrings([$field->key ?? null,$field->source ?? null]));
    }
    aiPartner($proposal,$members,$description);
    return $proposal;
}

function openai(PDO $db, array $actor, string $action, stdClass $body)
{
    if ($actor['scope']!=='default' || !in_array('Admin',$actor['roles'],true)) fail(403,'permission');
    if ($action==='aiSettings') return work('manage',[$actor,$action,$body]);
    try {
        list($input,$members,$root) = aiSelection($body);
        $source = (object)['input'=>$input];
        if (property_exists($body,'integration')) $source->integration = $body->integration;
        $result = work('manage',[$actor,$action,$source]);
        if (isset($result->integration)) return $result;
        $proposal = aiProposal($result->proposal ?? null,$members,$root,$body->description ?? '');
        $found = adminRun($db,"SELECT 1 FROM ixl_objects WHERE object_key=?
            AND (?=0 OR status<>'paused' OR draft IS NOT NULL OR definition IS NOT NULL)",
            [$proposal->key,(int)($proposal->partner!=='')])->fetchColumn();
        aiCheck($found===false,'ai-selection');
        return $result;
    } catch (DomainException $error) {
        adminAudit($db,$actor,$action,'AI','denied');
        fail($error->getCode(),$error->getMessage());
    }
}

function aiPlanRequest(array $actor, string $action, stdClass $body): stdClass
{
    if ($actor['scope']!=='default' || !in_array('Admin',$actor['roles'],true)) fail(403,'permission');
    if ($action==='integrationApply') {
        return (object)array_intersect_key((array)$body,array_flip(['user','password','confirmed','ticket','token']));
    }
    if (!is_array($body->objects ?? null) || !$body->objects || count($body->objects)>8) fail(422,'ai-response');
    foreach ($body->objects as $entry) {
        if (!is_object($entry->definition ?? null)) fail(422,'ai-response');
        try {
            $entry->definition = compileObject(json_decode(json_encode($entry->definition),true));
        } catch (InvalidArgumentException $error) {
            fail(422,$error->getMessage());
        }
    }
    return (object)array_intersect_key((array)$body,array_flip(['user','password','partner','destination','access','objects']));
}
