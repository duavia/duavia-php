package main

import (
	"encoding/base64"
	"encoding/json"
	"errors"
	"slices"
	"strings"
	"unicode/utf8"
)

var apiVersions = []string{"2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26"}

const apiPrefix = "io.modelcontextprotocol/"

func apiProtocolName(value string) string {
	if strings.HasPrefix(value, "=?base64?") && strings.HasSuffix(value, "?=") {
		decoded, err := base64.StdEncoding.Strict().DecodeString(value[9 : len(value)-2])
		if err != nil || !utf8.Valid(decoded) {
			return ""
		}
		return string(decoded)
	}
	return value
}

func (s *Server) apiMCP(scope, conn string, headers M, encoded string) (any, error) {
	var id any
	server := M{"name": "Duavia", "version": "1"}
	capabilities := M{"tools": M{}}
	modern := false
	problem := func(code int, message string) (any, error) {
		status := 400
		if code == -32601 {
			status = 200
			if modern {
				status = 404
			}
		}
		issue := M{"code": code, "message": message}
		if code == -32022 {
			issue["data"] = M{"supported": apiVersions, "requested": headers["version"]}
		}
		return M{"status": status, "body": M{"jsonrpc": "2.0", "id": id, "error": issue}}, nil
	}
	complete := func(value M) (any, error) {
		if modern {
			value["resultType"] = "complete"
			value["_meta"] = M{apiPrefix + "serverInfo": server}
		}
		return M{"status": 200, "body": M{"jsonrpc": "2.0", "id": id, "result": value}}, nil
	}
	raw, err := base64.StdEncoding.Strict().DecodeString(encoded)
	if err != nil {
		return problem(-32700, "Parse error")
	}
	request, err := apiJSON(raw)
	if err != nil {
		return problem(-32700, "Parse error")
	}
	method, ok := request["method"].(string)
	if !ok || request["jsonrpc"] != "2.0" {
		return problem(-32600, "Invalid request")
	}
	if _, present := request["id"]; !present && strings.HasPrefix(method, "notifications/") {
		return M{"status": 202, "body": nil}, nil
	}
	switch v := request["id"].(type) {
	case string:
	case json.Number:
		if strings.ContainsAny(string(v), ".eE") {
			return problem(-32600, "Invalid request")
		}
	default:
		return problem(-32600, "Invalid request")
	}
	id = request["id"]
	params := obj(request["params"])
	if _, present := request["params"]; present && params == nil {
		return problem(-32602, "Invalid params")
	}
	meta := obj(params["_meta"])
	if _, present := params["_meta"]; present && meta == nil {
		return problem(-32602, "Invalid metadata")
	}
	version := str(headers["version"])
	body := meta[apiPrefix+"protocolVersion"]
	modern = body != nil || version == apiVersions[0] || method == "server/discover"
	if headers["version"] != nil && !slices.Contains(apiVersions, version) {
		return problem(-32022, "Unsupported protocol version")
	}
	if modern {
		if _, ok := body.(string); !ok || obj(meta[apiPrefix+"clientCapabilities"]) == nil {
			return problem(-32602, "Invalid metadata")
		}
		if body != version || version != apiVersions[0] || headers["method"] != method {
			return problem(-32020, "Header mismatch")
		}
		if method == "tools/call" && (str(headers["name"]) == "" || apiProtocolName(str(headers["name"])) != params["name"]) {
			return problem(-32020, "Header mismatch")
		}
	}
	if method == "initialize" && !modern {
		protocol, ok := params["protocolVersion"].(string)
		if !ok || obj(params["capabilities"]) == nil {
			return problem(-32602, "Invalid params")
		}
		if !slices.Contains(apiVersions[1:], protocol) {
			protocol = apiVersions[1]
		}
		return complete(M{"protocolVersion": protocol, "capabilities": capabilities, "serverInfo": server})
	}
	switch method {
	case "server/discover":
		return complete(M{"capabilities": capabilities, "supportedVersions": apiVersions})
	case "ping":
		return complete(M{})
	case "tools/list", "tools/call":
	default:
		return problem(-32601, "Method not found")
	}
	spec, err := s.apiContract(scope, conn)
	if err != nil {
		return nil, err
	}
	tools := apiTools(spec, false)
	if method == "tools/list" {
		result, err := s.apiListTools(scope, conn, params, tools)
		if err != nil {
			return problem(-32602, "invalid-cursor")
		}
		return complete(result)
	}
	name, ok := params["name"].(string)
	if !ok || tools[name] == nil {
		return problem(-32602, "Unknown tool")
	}
	args := obj(params["arguments"])
	if _, ok := params["arguments"]; !ok {
		args = M{}
	}
	if !apiToolValid(tools[name], args) {
		return problem(-32602, "invalid-arguments")
	}
	result, err := s.apiInvoke(scope, conn, name, args)
	if err != nil {
		var f *Fault
		if !errors.As(err, &f) {
			return nil, err
		}
		result = M{"status": f.Status, "code": f.Code}
	}
	return complete(M{"isError": err != nil, "content": []M{{"type": "text", "text": jsonText(result)}}, "structuredContent": result})
}
