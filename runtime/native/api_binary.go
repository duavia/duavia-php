package main

import (
	"bytes"
	"encoding/json"
	"math"
	"strconv"
	"unicode/utf8"

	"github.com/vmihailenco/msgpack/v5"
)

func apiPack(data M) ([]byte, error) {
	values, err := apiPackMap(data)
	if err != nil {
		return nil, err
	}
	return msgpack.Marshal(values)
}

func apiPackMap(data M) (M, error) {
	result := M{}
	for k, v := range data {
		var err error
		switch item := v.(type) {
		case M:
			v, err = apiPackMap(item)
		case json.Number:
			if n, e := item.Int64(); e == nil {
				v = n
			} else {
				v, err = strconv.ParseUint(item.String(), 10, 64)
			}
		}
		if err != nil {
			return nil, apiMalformed
		}
		result[k] = v
	}
	return result, nil
}

func apiBinaryValue(dec *msgpack.Decoder, depth int) (any, error) {
	code, err := dec.PeekCode()
	if err != nil || depth > 16 {
		return nil, apiMalformed
	}
	switch {
	case code == 0xde || code == 0xdf || code >= 0x80 && code <= 0x8f:
		size, err := dec.DecodeMapLen()
		if err != nil || size < 0 || size > 4096 {
			return nil, apiMalformed
		}
		result := M{}
		for range size {
			k, err := apiBinaryText(dec)
			if err != nil {
				return nil, err
			}
			if _, duplicate := result[k]; duplicate {
				return nil, apiMalformed
			}
			v, err := apiBinaryValue(dec, depth+1)
			if err != nil {
				return nil, err
			}
			result[k] = v
		}
		return result, nil
	case code >= 0xa0 && code <= 0xbf || code >= 0xd9 && code <= 0xdb:
		return apiBinaryText(dec)
	case code == 0xc0:
		return nil, dec.DecodeNil()
	case code == 0xc2 || code == 0xc3:
		return dec.DecodeBool()
	case code <= 0x7f || code >= 0xe0 || code >= 0xcc && code <= 0xd3:
		v, err := dec.DecodeInterface()
		if err != nil {
			return nil, apiMalformed
		}
		return json.Number(str(v)), nil
	case code == 0xca || code == 0xcb:
		n, err := dec.DecodeFloat64()
		if err != nil || math.IsNaN(n) || math.IsInf(n, 0) {
			return nil, apiMalformed
		}
		return n, nil
	}
	return nil, apiMalformed
}

func apiBinaryText(dec *msgpack.Decoder) (string, error) {
	code, err := dec.PeekCode()
	if err != nil || !(code >= 0xa0 && code <= 0xbf || code >= 0xd9 && code <= 0xdb) {
		return "", apiMalformed
	}
	text, err := dec.DecodeString()
	if err != nil || !utf8.ValidString(text) {
		return "", apiMalformed
	}
	return text, nil
}

func apiUnpackBinary(raw []byte) (M, error) {
	r := bytes.NewReader(raw)
	v, err := apiBinaryValue(msgpack.NewDecoder(r), 0)
	if err != nil || r.Len() != 0 || obj(v) == nil {
		return nil, apiMalformed
	}
	return obj(v), nil
}
