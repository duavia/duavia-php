package main

import (
	"net/url"
	"regexp"
	"slices"
	"strings"
	"unicode/utf8"
)

var admSegment = regexp.MustCompile("^[A-Za-z0-9._~!$&'()*+,=:@%-]+$")

func admPath(path string, placeholder bool) bool {
	if path == "/" {
		return true
	}
	if !strings.HasPrefix(path, "/") || strings.Contains(path, "//") {
		return false
	}
	for _, segment := range strings.Split(strings.Trim(path, "/"), "/") {
		if placeholder && segment == "{id}" {
			placeholder = false
			continue
		}
		decoded, err := url.PathUnescape(segment)
		if err != nil || !admSegment.MatchString(segment) || !utf8.ValidString(decoded) || !apiID(decoded, len(decoded)) ||
			decoded == "." || decoded == ".." || strings.ContainsAny(decoded, "/\\{}?#%") {
			return false
		}
	}
	return true
}

func admBase(address string) (string, error) {
	u, err := url.Parse(address)
	if err != nil || !admMatches("https://[!-~]+", address) || strings.ContainsAny(address, "?#\\") ||
		u.User != nil || u.Hostname() == "" || u.Port() != "" && u.Port() != "443" ||
		u.Path != "" && !admPath(u.EscapedPath(), false) {
		return "", fault(422, "invalid-endpoint")
	}
	return strings.TrimRight(address, "/"), nil
}

type admComparison struct {
	definition     M
	fields         []string
	base, contract string
}

func admCompareAccess(db DB, scope, id, key string) (admComparison, error) {
	var c admComparison
	def, allowed, err := apiGrant(db, scope, id, key, "read")
	if err != nil {
		return c, err
	}
	c.definition = def
	for name, f := range apiFields(def) {
		if !yes(f["internal"]) && slices.Contains(allowed, name) {
			c.fields = append(c.fields, name)
		}
	}
	if !slices.Contains(c.fields, "id") {
		return c, fault(403, "fields-denied")
	}
	slices.Sort(c.fields)
	row, err := one(db, `SELECT destination FROM ixl_connections WHERE scope_id=? AND connection_id=?
        AND channel='https' AND status='active'`, scope, id)
	if err != nil {
		return c, err
	}
	c.base, err = admBase(str(row["destination"]))
	if err != nil {
		return c, err
	}
	rule, err := apiRule(db, scope, id, key, "inbound", "read")
	if err != nil {
		return c, err
	}
	if rule == nil {
		return c, fault(403, "denied")
	}
	c.contract = digest(jsonText([]any{def, decode(rule["record_filter"]), c.fields, decode(rule["masks"]), c.base}))
	return c, nil
}
