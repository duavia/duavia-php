package main

import (
	"context"
	"net/netip"
	"strings"
	"time"
	"unicode/utf8"
)

func admNetwork(value string) (string, []byte, []byte) {
	var prefix netip.Prefix
	if strings.Contains(value, "/") {
		parsed, err := netip.ParsePrefix(value)
		admCheck(err == nil && parsed.Masked() == parsed, "invalid-allowed-ips")
		prefix = parsed
	} else {
		addr, err := netip.ParseAddr(value)
		admCheck(err == nil && addr.Zone() == "", "invalid-allowed-ips")
		prefix = netip.PrefixFrom(addr, addr.BitLen())
	}
	if prefix.Addr().Is4In6() {
		admCheck(prefix.Bits() >= 96, "invalid-allowed-ips")
		prefix = netip.PrefixFrom(prefix.Addr().Unmap(), prefix.Bits()-96)
	}
	begin, end := prefix.Addr().AsSlice(), prefix.Addr().AsSlice()
	for bit := prefix.Bits(); bit < len(end)*8; bit++ {
		end[bit/8] |= byte(1 << (7 - bit%8))
	}
	label := prefix.String()
	if prefix.IsSingleIP() {
		label = prefix.Addr().String()
	}
	return label, begin, end
}

func (a admRequest) networks(id string, raw any) error {
	values, ok := raw.([]any)
	if typed, valid := raw.([]string); valid {
		values = []any{}
		for _, value := range typed {
			values = append(values, value)
		}
		ok = true
	}
	admCheck(ok, "invalid-allowed-ips")
	if err := exec(a.db, "DELETE FROM ixl_connection_networks WHERE scope_id=? AND connection_id=?", a.scope, id); err != nil {
		return err
	}
	distinct := map[string]bool{}
	for _, value := range values {
		label, first, last := admNetwork(admText(value))
		if distinct[label] {
			continue
		}
		distinct[label] = true
		if err := exec(a.db, `INSERT INTO ixl_connection_networks(scope_id,connection_id,network,first_ip,last_ip)
            VALUES(?,?,?,?,?)`, a.scope, id, label, first, last); err != nil {
			return err
		}
	}
	return nil
}

func (a admRequest) connection() (M, error) {
	channel, key := admText(a.body["channel"]), admText(a.body["connection_key"])
	admCheck((channel == "https" || channel == "aws" || channel == "cloudflare" || channel == "network") &&
		strings.TrimSpace(key) != "" && utf8.RuneCountInString(key) <= 96, "connection-key")
	id := admText(a.body["connection_id"])
	update := id != ""
	if update {
		found, err := one(a.db, "SELECT channel FROM ixl_connections WHERE scope_id=? AND connection_id=? FOR UPDATE", a.scope, id)
		if err != nil {
			return nil, err
		}
		if found == nil {
			return nil, fault(404, "connection")
		}
		if found["channel"] != channel {
			for _, query := range []string{
				"SELECT 1 FROM ixl_deliveries WHERE scope_id=? AND destination_id=? AND status NOT IN ('accepted','published','abandoned')",
				"SELECT 1 FROM ixl_inbox WHERE scope_id=? AND connection_id=? AND status IN ('pending','processing')",
				"SELECT 1 FROM ixl_outbox WHERE scope_id=? AND destination_id=? AND planned_at IS NULL",
			} {
				pending, err := one(a.db, query+" LIMIT 1 FOR UPDATE", a.scope, id)
				if err != nil {return nil, err}
				if pending != nil {return nil, fault(409, "pending-deliveries")}
			}
		}
	} else {
		id = token()
	}
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	route := M{"scope_id": a.scope, "connection_id": id, "channel": channel}
	if channel == "network" {
		if err := a.networkRoute(id, update); err != nil {return nil, err}
		route["destination"] = networkMarker
	}
	for _, name := range []string{"destination", "callback"} {
		if channel == "network" {break}
		if raw := a.body[name]; raw != nil && raw != "" {
			endpoint := admText(raw)
			admCheck(len(endpoint) <= 2048, "invalid-endpoint")
			policy := workerExternal
			if name == "destination" && channel == "https" {
				policy = workerSAP
			}
			if _, err := workerIP(ctx, endpoint, policy); err != nil {
				return nil, err
			}
			route[name] = endpoint
		}
	}
	var auth M
	var err error
	if channel == "aws" || channel == "cloudflare" {
		if channel == "cloudflare" {
			auth, err = a.cloudflare(route)
		} else {
			auth, err = a.aws(route)
		}
		if err != nil {
			return nil, err
		}
		if err = a.workerValidateQueues(ctx, route, auth); err != nil {
			return nil, err
		}
		for _, field := range []string{"queue_url", "inbound_queue_url"} {
			if queue := route[field]; queue != nil {
				existing, err := one(a.db, `SELECT connection_id FROM ixl_connections WHERE NOT (scope_id=? AND connection_id=?)
                    AND (queue_url=? OR inbound_queue_url=?) LIMIT 1 FOR UPDATE`, a.scope, id, queue, queue)
				if err != nil {
					return nil, err
				}
				if existing != nil {
					return nil, fault(409, "queue-owner")
				}
			}
		}
	}
	args := []any{key, channel, route["destination"], route["callback"], route["topic_arn"], route["queue_url"],
		route["inbound_queue_url"], route["sns_dlq"], route["sqs_dlq"], yes(a.body["relay"]), a.scope, id}
	if update {
		sapOnly := usesSAPPort(str(route["destination"]))
		query := "SELECT 1 FROM ixl_rest_mappings WHERE scope_id=? AND connection_id=? AND direction='outbound' LIMIT 1"
		if sapOnly {
			query = "SELECT fields FROM ixl_rest_mappings WHERE scope_id=? AND connection_id=? AND direction='outbound'"
		}
		mappings, err := rows(a.db, query, a.scope, id)
		if err != nil {
			return nil, err
		}
		if len(mappings) > 0 {
			admCheck((channel == "https" || route["queue_url"] != nil) && route["destination"] != nil &&
				!strings.ContainsAny(str(route["destination"]), "?#\\ "), "invalid-endpoint")
			if sapOnly {
				for _, item := range mappings {
					admCheck(apiUnpack(item)["connector"] == "sap", "invalid-endpoint")
				}
			}
		}
		if err = exec(a.db, `UPDATE ixl_connections SET connection_key=?,channel=?,destination=?,callback=?,topic_arn=?,
            queue_url=?,inbound_queue_url=?,sns_dlq=?,sqs_dlq=?,relay=? WHERE scope_id=? AND connection_id=?`, args...); err != nil {
			return nil, err
		}
	} else {
		err = exec(a.db, `INSERT INTO ixl_connections(connection_key,channel,destination,callback,topic_arn,queue_url,
            inbound_queue_url,sns_dlq,sqs_dlq,relay,scope_id,connection_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)`, args...)
		if err != nil {
			return nil, err
		}
	}
	if err = a.queueSecret(id, channel, auth); err != nil {
		return nil, err
	}
	if raw, ok := a.body["allowed_ips"]; ok {
		if err = a.networks(id, raw); err != nil {
			return nil, err
		}
	}
	return M{"connection_id": id}, nil
}
