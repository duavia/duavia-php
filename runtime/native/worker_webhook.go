package main

import (
	"regexp"
	"strings"
)

type workerContact struct {
	key, op, remote string
	ids             []any
}

var workerContactIDs = map[string]*regexp.Regexp{
	"salesforce": regexp.MustCompile("^[A-Za-z0-9]{15}([A-Za-z0-9]{3})?$"),
	"sap":        regexp.MustCompile("^[A-Za-z0-9_-]{1,10}$"),
	"shopify":    regexp.MustCompile("^[0-9]+$"), "hubspot": regexp.MustCompile("^[0-9]+$"),
	"woocommerce": regexp.MustCompile("^[0-9]+$"),
}

func (c workerContact) result(db DB, reply M) workerOutcome {
	status := num(reply["status"])
	accepted := workerOutcome{"accepted", status, "", 0}
	if status == 202 {
		return workerOutcome{"failed", 202, "connector-pending", 0}
	}
	if c.op == "update" && c.key != "shopify" {
		return accepted
	}
	body := obj(decode(reply["body"]))
	remote := str(body["id"])
	switch c.key {
	case "shopify":
		for _, issue := range arr(body["errors"]) {
			if obj(obj(issue)["extensions"])["code"] == "THROTTLED" {
				return workerOutcome{"retry", status, "connector-throttled", 0}
			}
		}
		method := "customerCreate"
		if c.op == "update" {
			method = "customerUpdate"
		}
		data := obj(obj(body["data"])[method])
		remote = strings.TrimPrefix(str(obj(data["customer"])["id"]), "gid://shopify/Customer/")
		if len(arr(body["errors"])) > 0 || len(arr(data["userErrors"])) > 0 {
			remote = ""
		}
	case "sap":
		remote = str(obj(body["d"])["BusinessPartner"])
	case "salesforce":
		if !yes(body["success"]) {
			remote = ""
		}
	}
	if len(remote) > 160 || !workerContactIDs[c.key].MatchString(remote) || c.op == "update" && c.remote != remote {
		return workerOutcome{"failed", status, "connector-response", 0}
	}
	if c.op != "update" {
		err := exec(db, `INSERT INTO ixl_connector_ids(scope_id,connection_id,object_key,connector,endpoint_id,external_id,remote_id)
			VALUES(?,?,?,?,?,?,?)`, append(c.ids, remote)...)
		if err != nil {
			return workerOutcome{"blocked", status, "connector-identity", 0}
		}
	}
	return accepted
}
