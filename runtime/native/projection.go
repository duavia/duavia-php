package main

import (
	"database/sql"
	"encoding/json"
	"github.com/shopspring/decimal"
	"strconv"
	"strings"
	"time"
)

func sourceValue(f M, value any) (any, error) {
	if value == nil {
		return nil, nil
	}
	raw := str(value)
	if mysql40() && len(raw)==14 && (f["type"]=="date" || f["type"]=="datetime"){
		if stamp,err:=time.Parse("20060102150405",raw);err==nil {
			raw=stamp.Format("2006-01-02 15:04:05")
		}
	}
	switch f["type"] {
	case "integer":
		n := json.Number(raw)
		if !json.Valid([]byte(raw)) {
			return nil, fault(422, "invalid-number")
		}
		return n, nil
	case "decimal":
		v, e := decimal.NewFromString(raw)
		if e != nil {
			return nil, e
		}
		if f["scale"] != nil {
			return v.StringFixed(int32(num(f["scale"]))), nil
		}
		return v.String(), nil
	case "boolean":
		return yes(value) || raw == "\x01", nil
	case "date":
		if len(raw) < 10 {
			return nil, fault(422, "invalid-date")
		}
		return raw[:10], nil
	case "datetime":
		dt, ok := value.(time.Time)
		if !ok {
			for _, format := range []string{time.RFC3339Nano, "2006-01-02 15:04:05", "2006-01-02T15:04:05", "2006-01-02"} {
				v, e := time.Parse(format, raw)
				if e == nil {
					dt = v
					ok = true
					break
				}
			}
		}
		if !ok {
			return nil, fault(422, "invalid-datetime")
		}
		return dt.UTC().Format("2006-01-02T15:04:05.000000Z"), nil
	}
	return raw, nil
}
func sourceIdentity(values []any) any {
	keys := []string{}
	for _, v := range values {
		if v == nil {
			return nil
		}
		keys = append(keys, jsonText(str(v)))
	}
	return "[" + strings.Join(keys, ", ") + "]"
}
func (s *Server) sourceRecords(db DB, d M, visit func(string, M) error) error {
	return s.projectRows(db, d, "", "", visit)
}
func (s *Server) sourceRecord(db DB, d M, scope, local string) (M, error) {
	if scope == "" || local == "" {
		return nil, fault(422, "source-key")
	}
	var found M
	e := s.projectRows(db, d, scope, local, func(_ string, row M) error {
		if found != nil {
			return fault(409, "duplicate-source-key")
		}
		found = row
		return nil
	})
	return found, e
}
func (s *Server) projectRows(db DB, d M, scope, local string, visit func(string, M) error) error {
	shape := shapeOf(d)
	driver := str(obj(s.Config["source"])["driver"])
	q := func(n string) string { return sourceQuote(driver, n) }
	alias := map[string]string{}
	for i, name := range shape.tables {
		alias[name] = "t" + strconv.Itoa(i)
	}
	col := func(table, key string) string {
		admCheck(alias[table] != "", "missing-table")
		return alias[table] + "." + q(key)
	}
	from := " FROM " + q(shape.root) + " t0"
	for _, link := range shape.links {
		on := []string{}
		for i, k := range link.left {
			on = append(on, col(link.parent, k)+"="+col(link.table, link.right[i]))
		}
		if link.optional {
			from += " LEFT"
		}
		from += " JOIN " + q(link.table) + " " + alias[link.table] + " ON " + strings.Join(on, " AND ")
	}
	selected := []string{}
	if shape.tenant != "" {
		selected = append(selected, col(shape.root, shape.tenant))
	}
	starts := []int{}
	for _, f := range shape.fields {
		starts = append(starts, len(selected))
		selected = append(selected, shape.expressions(f, col, driver)...)
	}
	starts = append(starts, len(selected))
	args := []any{}
	if local != "" {
		keys := arr(decode(local))
		if len(keys) != len(shape.identity) {
			return fault(422, "source-key")
		}
		terms := []string{}
		for i, name := range shape.identity {
			terms = append(terms, col(shape.root, name)+"=?")
			args = append(args, keys[i])
		}
		if shape.tenant != "" {
			terms = append(terms, col(shape.root, shape.tenant)+"=?")
			args = append(args, scope)
		} else if scope != "default" {
			return nil
		}
		from += " WHERE " + strings.Join(terms, " AND ")
		if _,transactional:=db.(*sql.Tx);transactional && yes(obj(s.Config["source"])["internal"]) {
			from+=" FOR UPDATE"
		}
	} else if s.watchMysqlSource() {
		from+=" LOCK IN SHARE MODE"
	}
	result, e := db.Query(sourceBind(driver, "SELECT "+strings.Join(selected, ",")+from), args...)
	if e != nil {
		return e
	}
	defer result.Close()
	return shape.visit(result, starts, visit)
}
func (sh *shape) visit(result *sql.Rows, starts []int, visit func(string, M) error) error {
	data := make([]any, starts[len(starts)-1])
	scan := make([]any, len(data))
	for i := range scan {
		scan[i] = &data[i]
	}
	for result.Next() {
		if e := result.Scan(scan...); e != nil {
			return e
		}
		record := M{}
		scope := "default"
		if sh.tenant != "" {
			scope = str(data[0])
		}
		for i, f := range sh.fields {
			values := data[starts[i]:starts[i+1]]
			key := str(f["key"])
			if f["mapping"] != nil {
				record[key] = sourceIdentity(values)
			} else {
				v, e := sourceValue(f, values[0])
				if e != nil {
					return e
				}
				record[key] = v
			}
		}
		if record["id"] == nil || len(str(record["id"])) > 1024 || scope == "" || len(scope) > 96 {
			return fault(422, "source-key")
		}
		if e := visit(scope, record); e != nil {
			return e
		}
	}
	return result.Err()
}
