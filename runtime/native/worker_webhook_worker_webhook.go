package main

import (
	"context"
	"crypto/md5"
	"encoding/hex"
	"net/http"
	"net/url"
	"strings"
)

func (s *Server) workerWebhook(ctx context.Context, p *workerPipe, route, job, settings, mapping M) workerOutcome {
	event := obj(decode(job["body"]))
	id, address := str(job["event_id"]), str(route["destination"])
	if job["request_id"] != nil {
		id, address = str(job["request_id"]), str(route["callback"])
	}
	method, body, mime := "POST", []byte(str(job["body"])), "application/json"
	headers := M{"IXL-Correlation-Id": event["correlation_id"]}
	kind := "outbound"
	contact := workerContact{key: str(mapping["connector"]), op: str(event["operation"])}
	if contact.key != "salesforce" {
		headers["Idempotency-Key"] = id
	}
	limit := 0
	if contact.key != "" {
		kind = contact.key
		limit = 1 << 20
	}
	_, secret, err := s.workerSecret(route, kind)
	if err != nil {
		return workerFailure(err)
	}
	if secret != "" {
		switch kind {
		case "shopify":
			headers["X-Shopify-Access-Token"] = secret
		case "woocommerce":
			headers["Authorization"] = "Basic " + secret
		default:
			headers["Authorization"] = "Bearer " + secret
		}
	}
	if mapping != nil {
		if secret == "" {
			return workerOutcome{"blocked", 0, "outbound-credential", 0}
		}
		method = str(mapping["method"])
		data := obj(event["data"])
		path, alias := str(mapping["path"]), str(data["id"])
		if contact.key != "" {
			if workerContactIDs[contact.key] == nil {
				return workerOutcome{"blocked", 0, "connector", 0}
			}
			sum := md5.Sum([]byte(strings.TrimRight(address, "/")))
			contact.ids = []any{job["scope_id"], job["destination_id"], job["object_key"], kind, hex.EncodeToString(sum[:]), alias}
			found, err := one(s.SQL, `SELECT remote_id FROM ixl_connector_ids WHERE scope_id=? AND connection_id=?
				AND object_key=? AND connector=? AND endpoint_id=? AND external_id=?`, contact.ids...)
			if err != nil {
				return workerFailure(err)
			}
			if found != nil {
				if contact.op == "create" {
					return workerOutcome{"accepted", 0, "", 0}
				}
				alias = str(found["remote_id"])
			}
			if contact.op == "update" {
				if kind == "shopify" {
					alias = strings.TrimPrefix(alias, "gid://shopify/Customer/")
				}
				if !workerContactIDs[kind].MatchString(alias) {
					return workerOutcome{"failed", 0, "connector-id", 0}
				}
				contact.remote = alias
				mapping["remote"] = alias
				if kind == "sap" {
					path = strings.TrimSuffix(path, "/{id}") + "(BusinessPartner='" + alias + "')"
				}
			}
		}
		if strings.Contains(path, "{id}") && (alias == "" || alias == "." || alias == "..") {
			return workerOutcome{"failed", 0, "invalid-external-id", 0}
		}
		address = strings.TrimRight(address, "/") + strings.ReplaceAll(path, "{id}", strings.ReplaceAll(url.QueryEscape(alias), "+", "%20"))
		if method == "DELETE" {
			body, mime = nil, ""
		} else {
			mapping["event"] = event
			body, mime, err = apiEncode(mapping, data)
			if err != nil {
				return workerFailure(err)
			}
		}
	}
	u, err := url.Parse(address)
	if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.Fragment != "" {
		return workerOutcome{"blocked", 0, "invalid-endpoint", 0}
	}
	address = "https://" + u.Host + u.RequestURI()
	headers["Host"] = u.Host
	if mime != "" {
		headers["Content-Type"] = mime
	}
	if mapping == nil {
		k, material, err := s.workerSecret(route, "signature")
		if err != nil {
			return workerFailure(err)
		}
		if err = workerSigned(k, material, method, address, body, headers); err != nil {
			return workerFailure(err)
		}
	}
	connect, timeout := num(settings["connect_seconds"]), num(settings["timeout_seconds"])
	endpoint := workerExternal
	if kind == "sap" {
		if route["channel"] == "https" && job["request_id"] == nil {
			endpoint = workerSAP
		}
		service, _, _ := strings.Cut(address, "/A_BusinessPartner")
		preflight := M{"Authorization": headers["Authorization"], "X-CSRF-Token": "Fetch", "Host": u.Host}
		r, err := s.workerFetch(ctx, p, "GET", service+"/", preflight, nil, 0, connect, timeout, endpoint)
		if err != nil {
			return workerFailure(err)
		}
		csrf := str(obj(r["headers"])["x-csrf-token"])
		status := num(r["status"])
		if status < 200 || status >= 300 {
			return workerRejected(r)
		}
		if csrf == "" || strings.EqualFold(csrf, "fetch") || strings.EqualFold(csrf, "required") {
			return workerOutcome{"failed", status, "sap-csrf", 0}
		}
		cookies := []string{}
		for _, cookie := range apiStrings(r["cookies"]) {
			if parsed, err := http.ParseSetCookie(cookie); err == nil {
				cookies = append(cookies, parsed.Name+"="+parsed.Value)
			}
		}
		if len(cookies) > 0 {
			headers["Cookie"] = strings.Join(cookies, "; ")
		}
		headers["X-CSRF-Token"], headers["Accept"] = csrf, "application/json"
		if method == http.MethodPatch {
			headers["If-Match"] = "*"
		}
	}
	r, err := s.workerFetch(ctx, p, method, address, headers, body, limit, connect, timeout, endpoint)
	status := num(r["status"])
	if status > 0 && (status < 200 || status >= 300) {
		return workerRejected(r)
	}
	if err != nil {
		return workerFailure(err)
	}
	if contact.key != "" {
		return contact.result(s.SQL, r)
	}
	return workerOutcome{"accepted", status, "", 0}
}
