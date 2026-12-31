package main

import (
	"context"
	"github.com/santhosh-tekuri/jsonschema/v6"
	"io"
	"maps"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

func localModel(origin string) string {
	addr, e := url.Parse(origin)
	admCheck(e == nil && addr.User == nil && (addr.Scheme == "http" || addr.Scheme == "https") && addr.Hostname() != "" && origin == addr.Scheme+"://"+addr.Host, "ai-config")
	ips, e := net.LookupIP(addr.Hostname())
	admCheck(e == nil && len(ips) > 0, "ai-config")
	for _, ip := range ips {
		admCheck(ip.IsPrivate() || ip.IsLoopback(), "ai-config")
	}
	return ips[0].String()
}
func (a admRequest) provider() (any, error) {
	b := a.body
	if a.action == "aiSettings" && len(b) > 0 {
		admCheck(apiSubset(slices.Collect(maps.Keys(b)), []string{"provider", "apiKey", "origin", "model"}) && admMatches("[A-Za-z0-9._~+/=-]{0,2048}", b["apiKey"]), "ai-config")
		raw := str(b["apiKey"])
		if b["provider"] != nil && b["provider"] != "OpenAI" {
			admCheck((b["provider"] == "vLLM" || b["provider"] == "Ollama") && admMatches("[A-Za-z0-9._:/-]{1,200}", b["model"]), "ai-config")
			b["origin"] = strings.TrimSuffix(str(b["origin"]), "/")
			localModel(str(b["origin"]))
			raw = jsonText(b)
		}
		if raw == "" {
			if e := a.remove("openai"); e != nil {
				return nil, e
			}
		} else if e := a.Server.save("openai", a.seal(raw)); e != nil {
			return nil, e
		}
	}
	if !a.exists("openai") {
		if a.action == "aiSettings" {
			return M{"connected": false}, nil
		}
		return nil, fault(422, "ai-config")
	}
	raw, e := a.open(a.read("openai"))
	if e != nil {
		return nil, e
	}
	cfg := M{"provider": "OpenAI", "apiKey": raw}
	if strings.HasPrefix(raw, "{") {
		cfg = obj(decode(raw))
	}
	if a.action == "aiSettings" {
		delete(cfg, "apiKey")
		cfg["connected"] = true
		return cfg, nil
	}
	contract, e := a.modelContract()
	if e != nil {
		return nil, e
	}
	return modelRequest(cfg, contract)
}
func (a admRequest) modelContract() (M, error) {
	raw, e := os.ReadFile(filepath.Join(a.Root, "contracts", "openai.json"))
	if e != nil {
		return nil, e
	}
	contract := obj(decode(raw))
	contract["input"] = a.body["input"]
	format := obj(obj(contract["text"])["format"])
	admCheck(format["type"] == "json_schema" && format["strict"] == true && contract["store"] == false, "ai-config")
	if integration := obj(a.body["integration"]); integration != nil {
		admCheck(len(integration) == 3 && apiID(integration["partner"], 96) && slices.Contains([]string{"own", "all"}, str(integration["access"])), "ai-selection")
		doc := str(integration["documentation"])
		admCheck(strings.TrimSpace(doc) != "" && len(doc) <= 262144 && !strings.ContainsRune(doc, 0), "ai-document")
		input := obj(decode(a.body["input"]))
		admCheck(strings.TrimSpace(str(input["description"])) != "", "ai-selection")
		maps.Copy(input, integration)
		contract["input"] = jsonText(input)
		raw, e = os.ReadFile(filepath.Join(a.Root, "contracts", "ai-integration.json"))
		if e != nil {
			return nil, e
		}
		spec := obj(decode(raw))
		props := obj(obj(format["schema"])["properties"])
		delete(props, "partner")
		owner := obj(obj(props["ownership"])["properties"])
		obj(owner["mode"])["enum"] = []string{str(integration["access"])}
		if integration["access"] == "all" {
			obj(owner["source"])["enum"] = []string{""}
			obj(owner["lookup"])["enum"] = []string{""}
		}
		maps.Copy(props, obj(spec["extensions"]))
		schema := func(p M) M {
			return M{"type": "object", "properties": p, "additionalProperties": false, "required": slices.Sorted(maps.Keys(p))}
		}
		format["name"] = "duavia_integration"
		format["schema"] = schema(M{"objects": M{"type": "array", "items": schema(props)}})
		contract["max_output_tokens"] = 16384
		contract["instructions"] = spec["instructions"]
	}
	return contract, nil
}
func modelRequest(cfg, contract M) (M, error) {
	transport := &http.Transport{DisableCompression: true}
	defer transport.CloseIdleConnections()
	client := &http.Client{Timeout: 180 * time.Second, Transport: transport, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	format := obj(obj(contract["text"])["format"])
	endpoint, data := "https://api.openai.com/v1/responses", contract
	if cfg["provider"] != "OpenAI" {
		origin := str(cfg["origin"])
		ip := localModel(origin)
		transport.DialContext = func(ctx context.Context, network, addr string) (net.Conn, error) {
			_, port, e := net.SplitHostPort(addr)
			if e != nil {
				return nil, e
			}
			return (&net.Dialer{Timeout: 6 * time.Second}).DialContext(ctx, network, net.JoinHostPort(ip, port))
		}
		data = M{"model": cfg["model"], "stream": false, "messages": []M{{"role": "system", "content": contract["instructions"]}, {"role": "user", "content": contract["input"]}}}
		if cfg["provider"] == "Ollama" {
			endpoint = origin + "/api/chat"
			data["format"] = format["schema"]
		} else {
			schema := maps.Clone(format)
			delete(schema, "type")
			endpoint = origin + "/v1/chat/completions"
			data["response_format"] = M{"type": "json_schema", "json_schema": schema}
		}
	}
	request, e := http.NewRequest("POST", endpoint, strings.NewReader(jsonText(data)))
	if e != nil {
		return nil, e
	}
	request.Header.Set("Content-Type", "application/json")
	if key := str(cfg["apiKey"]); key != "" {
		request.Header.Set("Authorization", "Bearer "+key)
	}
	response, e := client.Do(request)
	if e != nil {
		return nil, fault(503, "ai-request")
	}
	defer response.Body.Close()
	if response.StatusCode != 200 {
		return nil, fault(503, "ai-request")
	}
	raw, e := io.ReadAll(io.LimitReader(response.Body, 1048577))
	if e != nil || len(raw) > 1048576 {
		return nil, fault(422, "ai-response")
	}
	r := obj(decode(raw))
	var content any
	switch cfg["provider"] {
	case "OpenAI":
		admCheck(r["status"] == "completed" && r["error"] == nil, "ai-response")
		for _, part := range arr(r["output"]) {
			msg := obj(part)
			if msg["type"] == "reasoning" {
				continue
			}
			items := arr(msg["content"])
			admCheck(content == nil && msg["role"] == "assistant" && msg["status"] == "completed" && len(items) == 1 && obj(items[0])["type"] == "output_text", "ai-response")
			content = obj(items[0])["text"]
		}
	case "Ollama":
		admCheck(r["done"] == true && r["done_reason"] != "length", "ai-response")
		content = obj(r["message"])["content"]
	default:
		choices := arr(r["choices"])
		admCheck(len(choices) == 1 && obj(choices[0])["finish_reason"] == "stop", "ai-response")
		content = obj(obj(choices[0])["message"])["content"]
	}
	proposal := obj(decode(content))
	compiler := jsonschema.NewCompiler()
	const resource = "urn:duavia:suggestion"
	if e = compiler.AddResource(resource, decode(jsonText(format["schema"]))); e != nil {
		return nil, e
	}
	schema, e := compiler.Compile(resource)
	if e != nil {
		return nil, e
	}
	admCheck(schema.Validate(proposal) == nil, "ai-response")
	if format["name"] == "duavia_integration" {
		n := len(arr(proposal["objects"]))
		admCheck(n > 0 && n <= 8, "ai-no-match")
		return M{"integration": proposal}, nil
	}
	return M{"proposal": proposal}, nil
}
