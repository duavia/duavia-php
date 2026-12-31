<?php
declare(strict_types=1);

use phpseclib3\Crypt\EC;
use phpseclib3\Crypt\Hash;
use phpseclib3\Crypt\RSA;

require_once __DIR__.'/cbor.php';

const ADMIN_ALGORITHMS = [-7,-8,-257,-35];

function adminDecode($value, int $max = 16384): string
{
    if (!is_string($value) || !$value || strlen($value)>2*$max) fail(401,'passkey');
    $bytes = base64_decode(strtr($value,'-_','+/'),true);
    if ($bytes === false || strlen($bytes)>$max || adminBase64($bytes) !== $value) fail(401,'passkey');
    return $bytes;
}

function adminCose(AdminCbor $reader, bool $registration)
{
    $key = $reader->map([1=>0,3=>1,-2=>2,-3=>2]);
    $alg = $key[3] ?? 0;
    if ($registration && !in_array($alg,ADMIN_ALGORITHMS,true)) fail(401,'passkey');
    $type = $key[1] ?? 0;
    $x = $key[-2] ?? '';
    $y = $key[-3] ?? '';
    $curve = $key[-1] ?? null;
    $curves = [-7=>[1,32,'P-256','sha256'],-35=>[2,48,'P-384','sha384'],-36=>[3,66,'P-521','sha512']];
    if ($type === 2 && isset($curves[$alg])) {
        list($id,$size,$name,$hash) = $curves[$alg];
        if ($curve !== $id || strlen($x) !== $size || strlen($y) !== $size) fail(401,'passkey');
        $jwk = ['kty'=>'EC','crv'=>$name,'x'=>adminBase64($x),'y'=>adminBase64($y)];
        return EC::loadFormat('JWK',json_encode($jwk))->withHash($hash)->withSignatureFormat('ASN1');
    }
    if ($type === 1 && $alg === -8 && $curve === 6 && strlen($x) === 32) {
        return EC::loadFormat('JWK',json_encode(['kty'=>'OKP','crv'=>'Ed25519','x'=>adminBase64($x)]));
    }
    $rsa = [-257=>'sha256',-258=>'sha384',-259=>'sha512',-37=>'sha256',-38=>'sha384',-39=>'sha512'];
    if ($type !== 3 || !isset($rsa[$alg]) || !is_string($curve) || strlen($curve)<256 || strlen($curve)>1024
        || !strlen($x) || strlen($x)>4 || !(ord($x[strlen($x)-1]) & 1) || $x === "\x01") fail(401,'passkey');
    $jwk = ['kty'=>'RSA','n'=>adminBase64($curve),'e'=>adminBase64($x)];
    $public = RSA::loadFormat('JWK',json_encode($jwk))->withHash($rsa[$alg]);
    return $alg <= -257 ? $public->withPadding(RSA::SIGNATURE_PKCS1)
        : $public->withPadding(RSA::SIGNATURE_PSS)->withMGFHash($rsa[$alg]);
}

function adminProof(array $credential, array $ceremony): array
{
    $registration = isset($ceremony['admin']);
    $response = $credential['response'] ?? null;
    if (($credential['type'] ?? '') !== 'public-key' || !is_array($response)
        || ($credential['id'] ?? '') !== ($credential['rawId'] ?? null)) fail(401,'passkey');
    $id = adminDecode($credential['id'],1023);
    $client = adminDecode($response['clientDataJSON'] ?? null);
    $context = json_decode($client,true,12);
    if (!is_array($context) || ($context['type'] ?? '') !== ($registration ? 'webauthn.create' : 'webauthn.get')
        || ($context['challenge'] ?? '') !== $ceremony['challenge'] || ($context['origin'] ?? '') !== $ceremony['origin']
        || ($context['crossOrigin'] ?? false) !== false || isset($context['topOrigin'])) fail(401,'passkey');
    if ($registration) {
        $reader = new AdminCbor(adminDecode($response['attestationObject'] ?? null));
        $object = $reader->map(['fmt'=>3,'attStmt'=>5,'authData'=>2]);
        $reader->finish();
        if (($object['fmt'] ?? '') !== 'none' || ($object['attStmt'] ?? null) !== []) fail(401,'passkey');
        $auth = $object['authData'] ?? '';
    } else {
        $auth = adminDecode($response['authenticatorData'] ?? null);
    }
    $hash = new Hash();
    if (strlen($auth)<37 || !hash_equals($hash->hash($ceremony['rp']),substr($auth,0,32))) fail(401,'passkey');
    $flags = ord($auth[32]);
    if (($flags & 5) !== 5 || ($flags & 24) === 16 || (bool)($flags & 64) !== $registration) fail(401,'passkey');
    $proof = ['id'=>$id,'count'=>unpack('N',substr($auth,33,4))[1]];
    if ($registration) {
        if (strlen($auth)<55 || unpack('n',substr($auth,53,2))[1] !== strlen($id)
            || substr($auth,55,strlen($id)) !== $id) fail(401,'passkey');
        $start = 55+strlen($id);
        $reader = new AdminCbor($auth,$start);
        try {
            adminCose($reader,true);
        } catch (Throwable $error) {
            fail(401,'passkey');
        }
        $proof['key'] = substr($auth,$start,$reader->position()-$start);
    } else {
        $reader = new AdminCbor($auth,37);
        $proof['signed'] = $auth.$hash->hash($client);
        $proof['handle'] = adminDecode($response['userHandle'] ?? null,64);
        $proof['signature'] = adminDecode($response['signature'] ?? null,1024);
    }
    if ($flags & 128) $reader->map();
    $reader->finish();
    return $proof;
}

function adminVerify(array $account, array $proof): bool
{
    if ($proof['handle'] !== $account['admin_id']) return false;
    $old = (int)$account['signature_count'];
    if (($old || $proof['count']) && $proof['count'] <= $old) return false;
    try {
        $reader = new AdminCbor($account['public_key']);
        $public = adminCose($reader,false);
        $reader->finish();
        return $public->verify($proof['signed'],$proof['signature']);
    } catch (Throwable $error) {
        return false;
    }
}
