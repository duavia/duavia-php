package main

import (
	"bytes"
	"crypto/md5"
	"encoding/hex"
	"encoding/json"
	"maps"
	"slices"
)

func workerDigest(data any) string {
	var b bytes.Buffer
	enc := json.NewEncoder(&b)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(data); err != nil {
		return ""
	}
	sum := md5.Sum(bytes.TrimSuffix(b.Bytes(), []byte("\n")))
	return hex.EncodeToString(sum[:])
}

func workerRoute(db DB, target M, scope, cid, key, op string) (string, M, M, error) {
	url := str(target["destination"])
	var mapping, snapshot M
	allow := true
	if target["channel"] == "network" {
		if url != networkMarker || !networkOp(op) {return "",nil,nil,nil}
		allow = false
	} else if url == networkMarker {
		return "",nil,nil,nil
	} else if target["channel"] == "cloudflare" {
		url = "cloudflare:" + workerDigest([]any{target["queue_url"], target["destination"]})
		allow = target["destination"] != nil
	} else if target["channel"] == "aws" && (target["topic_arn"] != nil || target["queue_url"] != nil) {
		url = jsonText([]any{target["topic_arn"], target["queue_url"], target["destination"]})
		allow = target["queue_url"] != nil
	}
	if allow {
		var err error
		mapping, err = apiMapping(db, scope, cid, key, "outbound", op)
		if err != nil {
			return "", nil, nil, err
		}
		if mapping == nil {
			entry, err := one(db, "SELECT 1 FROM ixl_rest_mappings WHERE scope_id=? AND connection_id=? AND object_key=? AND direction='outbound' LIMIT 1", scope, cid, key)
			if err != nil || entry != nil {
				return "", nil, nil, err
			}
		} else {
			saved := maps.Clone(mapping)
			delete(saved, "compiled")
			snapshot = M{"route": url, "mapping": saved}
			url = "rest:" + workerDigest(snapshot)
			delete(saved, "schema")
		}
	}
	masks, err := apiMasks(db, scope, cid, key)
	if err != nil {
		return "", nil, nil, err
	}
	if url != "" && len(masks) > 0 {
		url = "masked:" + workerDigest([]any{url, masks})
	}
	return url, mapping, snapshot, nil
}

func (s *Server) workerPermit(job M) (M, M, error) {
	scope, cid, key := str(job["scope_id"]), str(job["destination_id"]), str(job["object_key"])
	target, err := one(s.SQL, `SELECT c.* FROM ixl_connections c JOIN ixl_scopes s USING(scope_id)
		WHERE c.scope_id=? AND c.connection_id=? AND c.status='active' AND s.status='active'`, scope, cid)
	if err != nil || target == nil || !s.running() {
		return nil, nil, err
	}
	if job["request_id"] != nil {
		if target["channel"] == "network" || target["callback"] != job["routed_to"] {
			return nil, nil, nil
		}
		request, err := one(s.SQL, `SELECT operation FROM ixl_inbox WHERE request_id=? AND scope_id=?
			AND connection_id=? AND status IN ('applied','conflict','rejected')`, job["request_id"], scope, cid)
		if err != nil || request == nil {
			return nil, nil, err
		}
		fields, _, err := apiGrantRule(s.SQL, scope, cid, key, "inbound", str(request["operation"]))
		if fields == nil || err != nil {
			return nil, nil, err
		}
		return target, nil, nil
	}
	event, err := one(s.SQL, "SELECT * FROM ixl_outbox WHERE event_id=? AND scope_id=? AND object_key=?", job["event_id"], scope, key)
	if event == nil || err != nil || cid == event["origin_connection_id"] || event["destination_id"] != nil && cid != event["destination_id"] {
		return nil, nil, err
	}
	body, data := obj(decode(job["body"])), obj(decode(event["data"]))
	def, err := apiDefinition(s.SQL, key)
	if err != nil {
		return nil, nil, err
	}
	_, targets, err := workerTargets(s.SQL, event, data)
	if err != nil || targets[cid] == nil {
		return nil, nil, err
	}
	allowed := workerAllowed(event, def, obj(targets[cid]["acl"]))
	if !slices.Contains(allowed, "id") || body["operation"] != event["operation"] {
		return nil, nil, nil
	}
	for _, k := range []string{"data", "expected"} {
		for name := range obj(body[k]) {
			if !slices.Contains(allowed, name) {
				return nil, nil, nil
			}
		}
	}
	endpoint, mapping, snapshot, err := workerRoute(s.SQL, target, scope, cid, key, str(event["operation"]))
	if err != nil || endpoint != job["routed_to"] || jsonText(snapshot) != jsonText(body["_rest"]) {
		return nil, nil, err
	}
	return target, mapping, nil
}

func (s *Server) workerSecret(route M, kind string) (string, string, error) {
	item, err := one(s.SQL, `SELECT credential_id,material FROM ixl_credentials WHERE scope_id=? AND connection_id=?
		AND kind=? AND status='active' AND revoked_at IS NULL AND valid_from<=UTC_TIMESTAMP(6)
		AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6)) ORDER BY valid_from DESC,credential_id LIMIT 1`,
		route["scope_id"], route["connection_id"], kind)
	if err != nil || item == nil {
		return "", "", err
	}
	value, err := s.open(str(item["material"]))
	return str(item["credential_id"]), value, err
}

func workerPublic(body M) M {
	public := maps.Clone(body)
	delete(public, "_rest")
	return public
}
