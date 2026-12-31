<?php
declare(strict_types=1);

function aiMentions(string $description, string $phrase, bool $verbatim=false): bool
{
    $word = '[\p{L}\p{N}\p{M}_]';
    return preg_match('/(?<!'.$word.')'.preg_quote($phrase,'/').'(?!'.$word.')/u'.($verbatim?'':'i'),$description)===1;
}

function aiAcrossPartners(string $description): bool
{
    $raw = @file_get_contents(__DIR__.'/../contracts/partner-scope.json');
    $scope = json_decode((string)$raw);
    aiCheck(aiStrings($scope->across ?? null) && aiStrings($scope->restricted ?? null),'ai-config',503);
    foreach ($scope->restricted as $word) if (aiMentions($description,$word)) return false;
    foreach ($scope->across as $phrase) if (aiMentions($description,$phrase)) return true;
    return false;
}

function aiPartner(stdClass $proposal, array $members, string $description)
{
    $partner = $proposal->partner;
    $owner = $proposal->ownership;
    aiCheck(count((array)$owner)===3 && is_string($owner->mode ?? null)
        && is_string($owner->source ?? null) && is_string($owner->lookup ?? null));
    $empty = $owner->source==='' && $owner->lookup==='';
    if ($partner==='') {
        aiCheck($owner->mode==='none' && $empty,'ai-no-match');
        return;
    }
    aiCheck($proposal->fields && preg_match('/\A(?!\s)[^\p{Cc}\p{Cf}\p{Zl}\p{Zp}]{1,96}(?<!\s)\z/u',$partner)
        && aiMentions($description,$partner,true),'ai-no-match');
    if ($owner->mode==='all') {
        aiCheck($empty && aiAcrossPartners($description),'ai-no-match');
        return;
    }
    aiCheck($owner->mode==='own' && $owner->source!=='','ai-no-match');
    foreach ([$owner->source,$owner->lookup] as $path) {
        if ($path==='') continue;
        aiCheck(preg_match('/\A([A-Za-z][A-Za-z0-9_]{0,63})\.[A-Za-z][A-Za-z0-9_]{0,63}\z/',$path,$match)
            && isset($members[$match[1]]),'ai-no-match');
    }
    foreach ($proposal->fields as $field) {
        aiCheck(strcasecmp($field->key,'duaviaOwner')!==0 && $field->source!==$owner->source
            && $field->source!==$owner->lookup,'ai-no-match');
    }
}
