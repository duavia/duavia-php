<?php
declare(strict_types=1);

final class AdminCbor
{
    private $input;
    private $offset;
    private $remaining = 512;

    public function __construct(string $input, int $offset = 0)
    {
        $this->input = $input;
        $this->offset = $offset;
    }

    private function take(int $length): string
    {
        if ($length > strlen($this->input)-$this->offset) fail(401,'passkey');
        $this->offset += $length;
        return $length ? substr($this->input,$this->offset-$length,$length) : '';
    }

    private function read(int $depth, int $expected = -1, array $types = [])
    {
        if ($depth > 8 || --$this->remaining < 0) fail(401,'passkey');
        $initial = ord($this->take(1));
        $type = $initial >> 5;
        $value = $initial & 31;
        if ($expected !== -1 && $expected !== $type) fail(401,'passkey');
        if ($type === 7 && $value >= 20 && $value <= 22) return [false,true,null][$value-20];
        if ($type > 5 || $value >= 27) fail(401,'passkey');
        if ($value >= 24) {
            $bytes = 1 << ($value-24);
            $value = unpack([1=>'C',2=>'n',4=>'N'][$bytes],$this->take($bytes))[1];
        }
        if ($type === 0) return $value;
        if ($type === 1) return -1-$value;
        if ($type === 2 || $type === 3) {
            $raw = $this->take($value);
            if ($type === 3 && !preg_match('//u',$raw)) fail(401,'passkey');
            return $raw;
        }
        $items = [];
        for ($i=0; $i<$value; $i++) {
            if ($type === 4) {
                $items[] = $this->read($depth+1);
                continue;
            }
            $key = $this->read($depth+1);
            if ((!is_int($key) && !(is_string($key) && !is_numeric($key))) || array_key_exists($key,$items)) {
                fail(401,'passkey');
            }
            $items[$key] = $this->read($depth+1,$types[$key] ?? -1);
        }
        return $items;
    }

    public function map(array $types = []): array
    {
        return $this->read(0,5,$types);
    }

    public function position(): int
    {
        return $this->offset;
    }

    public function finish()
    {
        if ($this->offset !== strlen($this->input)) fail(401,'passkey');
    }
}
