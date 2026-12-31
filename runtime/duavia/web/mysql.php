<?php
declare(strict_types=1);

final class DuaviaDatabase extends PDO
{
    public $version;
    public $legacy = false;
    public $odbc = false;

    public function statementSql(string $sql): string
    {
        if (!$this->legacy) return $sql;
        $utc = $this->version >= 40101 ? 'UTC_TIMESTAMP()' : "'".gmdate('Y-m-d H:i:s')."'";
        return str_replace(['UTC_TIMESTAMP(6)', 'FOR SHARE'], [$utc, 'LOCK IN SHARE MODE'], $sql);
    }

    public function runOdbc(string $sql, array $params): PDOStatement
    {
        $parts = explode('?', $sql);
        if (count($parts) !== count($params) + 1) fail(503);
        $statement = $parts[0];
        foreach ($params as $i => $value) {
            if ($value === null) $encoded = 'NULL';
            elseif (is_int($value)) $encoded = (string)$value;
            elseif (is_string($value)) $encoded = $value === '' ? "''" : "X'".bin2hex($value)."'";
            else fail(503);
            $statement .= $encoded.$parts[$i + 1];
        }
        return $this->query($statement);
    }
}

function adminRun(PDO $db, string $sql, array $params = []): PDOStatement
{
    $sql = $db->statementSql($sql);
    if ($db->odbc) return $db->runOdbc($sql,$params);
    $query = $db->prepare($sql);
    $query->execute($params);
    return $query;
}
