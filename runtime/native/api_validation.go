package main

import (
	"encoding/json"
	"maps"
	"math/big"
	"regexp"
	"slices"
	"strings"
	"time"
	"unicode/utf8"
)

var apiDecimal = regexp.MustCompile(`^-?[0-9]+(?:\.[0-9]+)?$`)
var apiInteger = regexp.MustCompile(`^-?(?:0|[1-9][0-9]{0,19})$`)
var apiDatetime = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$`)

func apiValidate(field M, v any) error {
	key := str(field["key"])
	if field == nil {
		return fault(422, "unknown-field")
	}
	if v == nil {
		return require(yes(field["nullable"]), "null-"+key)
	}
	text, isString := v.(string)
	valid := false
	switch field["type"] {
	case "string":
		limit := num(field["length"])
		if limit == 0 && field["mapping"] != nil {
			limit = 160
		}
		valid = isString && (limit == 0 || utf8.RuneCountInString(text) <= limit)
	case "integer":
		switch v.(type) {
		case json.Number, int, int32, int64, uint64, float64:
			if apiInteger.MatchString(str(v)) {
				bits := num(field["bits"])
				if bits == 0 {
					bits = 64
				}
				if bits < 1 || bits > 64 {
					break
				}
				n, _ := new(big.Int).SetString(str(v), 10)
				if yes(field["unsigned"]) {
					valid = n.Sign() >= 0 && n.BitLen() <= bits
				} else {
					max := new(big.Int).Lsh(big.NewInt(1), uint(bits-1))
					valid = n.Cmp(max) < 0 && n.Cmp(max.Neg(max)) >= 0
				}
			}
		}
	case "decimal":
		if isString && len(text) <= 68 && apiDecimal.MatchString(text) {
			_, fraction, _ := strings.Cut(text, ".")
			digits := strings.TrimLeft(strings.ReplaceAll(text, ".", ""), "-0")
			precision := num(field["precision"])
			if precision == 0 {
				precision = 65
			}
			valid = (field["scale"] == nil || len(fraction) == num(field["scale"])) && len(digits) <= precision
		}
	case "boolean":
		_, valid = v.(bool)
	case "date":
		date, err := time.Parse("2006-01-02", text)
		valid = err == nil && date.Year() > 0
	case "datetime":
		dt, err := time.Parse(time.RFC3339Nano, text)
		valid = err == nil && dt.Year() > 0 && apiDatetime.MatchString(text)
		if valid && field["fraction"] != nil {
			precision := num(field["fraction"])
			if precision < 0 || precision > 6 {
				return fault(422, "invalid-"+key)
			}
			divisor := 1000
			for i := precision; i < 6; i++ {
				divisor *= 10
			}
			valid = dt.Nanosecond()%divisor == 0
		}
	}
	return require(valid, "invalid-"+key)
}

func apiNormalized(field M, value any) any {
	if value != nil && field["type"] == "datetime" {
		dt, err := time.Parse(time.RFC3339Nano, str(value))
		if err == nil {
			return dt.UTC().Format("2006-01-02T15:04:05.000000Z")
		}
	}
	return value
}

func apiCheck(db DB, scope, conn, key, op string, data, expected M) error {
	if !slices.Contains([]string{"create", "update", "delete"}, op) {
		return fault(422, "event-operation")
	}
	def, allowed, err := apiGrant(db, scope, conn, key, op)
	if err != nil {
		return err
	}
	read, _, err := apiGrantRule(db, scope, conn, key, "inbound", "read")
	if err != nil {
		return err
	}
	return apiWriteCheck(def, op, data, expected, allowed, read)
}

func apiWriteCheck(def M, op string, data, expected M, allowed, read []string) error {
	if data == nil || expected == nil {
		return fault(422, "invalid-document")
	}
	fields, rule := apiFields(def), apiOps(def, op)
	if !yes(def["writesConfirmed"]) || rule == nil || !apiSubset(slices.Collect(maps.Keys(data)), allowed) {
		return fault(403, "field-denied")
	}
	if op == "update" && len(data) == 0 {
		return fault(422, "empty-update")
	}
	if op == "delete" && len(data) != 0 {
		return fault(422, "delete-fields")
	}
	for _, k := range apiStrings(rule["required"]) {
		if _, ok := data[k]; !ok {
			return fault(422, "missing-required")
		}
	}
	mandatory := apiStrings(rule["expected"])
	for _, k := range mandatory {
		if _, ok := expected[k]; !ok {
			return fault(422, "missing-expected")
		}
	}
	permitted := apiIntersection(append(slices.Clone(mandatory), apiStrings(rule["expectedOnChange"])...), read)
	if !apiSubset(slices.Collect(maps.Keys(expected)), permitted) {
		return fault(403, "expected-denied")
	}
	for k, v := range data {
		if fields[k]["target"] == nil || yes(fields[k]["internal"]) {
			return fault(403, "read-only")
		}
		if err := apiValidate(fields[k], v); err != nil {
			return err
		}
	}
	for k, v := range expected {
		if err := apiValidate(fields[k], v); err != nil {
			return err
		}
	}
	return nil
}
