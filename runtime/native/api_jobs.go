package main

import (
	"bytes"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"io"
	"unicode/utf8"
)

func apiJSONValue(d *json.Decoder, level int) (any, error) {
	if level > 128 {
		return nil, fault(400, "invalid-json")
	}
	v, err := d.Token()
	if err != nil {
		return nil, err
	}
	switch v {
	case json.Delim('{'):
		result := M{}
		for d.More() {
			token, err := d.Token()
			if err != nil {
				return nil, err
			}
			key, ok := token.(string)
			if _, exists := result[key]; !ok || exists {
				return nil, fault(400, "duplicate-key")
			}
			value, err := apiJSONValue(d, level+1)
			if err != nil {
				return nil, err
			}
			result[key] = value
		}
		_, err = d.Token()
		return result, err
	case json.Delim('['):
		result := []any{}
		for d.More() {
			value, err := apiJSONValue(d, level+1)
			if err != nil {
				return nil, err
			}
			result = append(result, value)
		}
		_, err = d.Token()
		return result, err
	default:
		return v, nil
	}
}

func apiJSON(raw []byte) (M, error) {
	if !utf8.Valid(raw) {
		return nil, fault(400, "invalid-json")
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	value, err := apiJSONValue(decoder, 0)
	if err != nil || obj(value) == nil {
		return nil, fault(400, "invalid-json")
	}
	if _, err = decoder.Token(); err != io.EOF {
		return nil, fault(400, "invalid-json")
	}
	return obj(value), nil
}

func (s *Server) api(command string, args []any) (any, error) {
	if command == "validateProfile" && len(args) == 1 {
		return M{}, apiValidateMapping(s.SQL, obj(args[0]))
	}
	if !s.running() {
		return nil, fault(503, "unavailable")
	}
	count, known := map[string]int{"one": 4, "scan": 7, "project": 4, "receive": 8, "event": 4, "map": 7,
		"requestStatus": 3, "contract": 2, "mcp": 3, "portal": 3,
		"networkContract": 2, "networkEvent": 4, "networkWake": 2}[command]
	if !known {
		return nil, fault(404, "unknown-job")
	}
	if len(args) != count {
		return nil, fault(400, "invalid-request")
	}
	scope, conn := str(args[0]), str(args[1])
	if command == "mcp" || command == "map" || command == "portal" {
		pair := arr(args[0])
		if len(pair) != 2 {
			return nil, fault(403, "denied")
		}
		scope, conn = str(pair[0]), str(pair[1])
	}
	if !apiID(scope, 96) || !apiID(conn, 96) {
		return nil, fault(403, "denied")
	}
	switch command {
	case "networkContract", "networkEvent", "networkWake":
		return s.networkJob(command, scope, conn, args)
	case "contract":
		return s.apiContract(scope, conn)
	case "requestStatus":
		return apiRequestStatus(s.SQL, scope, conn, str(args[2]))
	case "mcp":
		return s.apiMCP(scope, conn, obj(args[1]), str(args[2]))
	case "portal":
		return s.apiPortal(scope, conn, str(args[1]), args[2])
	case "event":
		return s.apiEvent(scope, conn, str(args[2]), obj(args[3]))
	case "receive":
		return s.apiReceive(scope, conn, str(args[2]), str(args[3]), str(args[4]), args[5], obj(args[6]), obj(args[7]), nil, nil, nil)
	case "map":
		raw, err := base64.StdEncoding.Strict().DecodeString(str(args[5]))
		if err != nil || len(raw) > 1048576 {
			return nil, fault(400, "invalid-document")
		}
		return s.apiMapped(scope, conn, str(args[1]), str(args[2]), str(args[3]), obj(args[4]), raw, str(args[6]))
	}
	key, op := str(args[2]), "read"
	if command == "project" {
		op = "export"
	}
	var result any
	err := transaction(s.SQL, func(tx *sql.Tx) error {
		def, fields, err := apiGrant(tx, scope, conn, key, op)
		if err != nil {
			return err
		}
		switch command {
		case "one":
			result, err = apiRead(tx, scope, conn, key, def, fields, str(args[3]))
		case "scan":
			result, err = apiScan(tx, scope, conn, key, def, fields, args[3], args[4], args[5], num(args[6]))
		case "project":
			result, err = apiExport(tx, scope, conn, key, def, fields, arr(args[3]))
		}
		return err
	})
	return result, err
}
