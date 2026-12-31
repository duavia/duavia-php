package main

import (
	"fmt"
	"slices"
	"strconv"
	"strings"
)

type image struct {
	*shape
	joins, match, scope, id string
	col                     func(string, string) string
}

func castText(x string) string { return "CAST(" + x + " AS CHAR CHARACTER SET utf8mb4)" }
func localID(parts []string) string {
	terms := []string{}
	for _, arg := range parts {
		terms = append(terms, castText(arg))
	}
	return castText("JSON_ARRAY(" + strings.Join(terms, ",") + ")")
}
func (s *shape) project(changing, alias, prefix string, present bool) *image {
	p := &image{shape: s}
	aliases := map[string]string{s.root: "r"}
	if changing == s.root {
		aliases[s.root] = alias
	}
	p.col = func(table, col string) string {
		admCheck(aliases[table] != "", "missing-table")
		value := aliases[table] + "." + quoted(col)
		if table == changing {
			if !present {
				return "NULL"
			}
			if p.match != "" {
				return "IF(" + p.match + "," + value + ",NULL)"
			}
		}
		return value
	}
	for _, r := range s.links {
		a := prefix + strconv.Itoa(len(aliases))
		if r.table == changing {
			a = alias
		}
		aliases[r.table] = a
		on := []string{}
		for i, k := range r.left {
			on = append(on, p.col(r.parent, k)+"="+a+"."+quoted(r.right[i]))
		}
		test := strings.Join(on, " AND ")
		if r.table == changing {
			p.match = "FALSE"
			if present {
				p.match = "(" + test + ")"
			}
		} else {
			if r.optional || changing != "" {
				p.joins += " LEFT"
			}
			p.joins += " JOIN " + quoted(r.table) + " " + a + " ON " + test
		}
	}
	p.scope = "_utf8mb4'default'"
	if s.tenant != "" {
		p.scope = castText(p.col(s.root, s.tenant))
	}
	keys := []string{}
	for _, k := range s.identity {
		keys = append(keys, p.col(s.root, k))
	}
	p.id = localID(keys)
	return p
}
func (p *image) expression(f M, wire bool) string {
	if f["key"] == "id" {
		return p.id
	}
	args := p.expressions(f, p.col, "mysql")
	value := args[0]
	if f["mapping"] != nil {
		return "IF(" + value + " IS NULL,NULL," + localID(args) + ")"
	}
	if wire {
		switch f["type"] {
		case "decimal":
			return castText(value)
		case "date":
			return "DATE_FORMAT(" + value + ",'%Y-%m-%d')"
		case "datetime":
			if yes(f["instant"]) && activeVersion.Load()>=80022 {
				value = "CAST(" + value + " AT TIME ZONE '+00:00' AS DATETIME(6))"
			}
			return "DATE_FORMAT(" + value + ",'%Y-%m-%dT%H:%i:%s.%fZ')"
		case "boolean":
			return "CAST(IF(" + value + " IS NULL,NULL,IF(" + value + "=0,'false','true')) AS JSON)"
		}
	}
	return value
}
func (p *image) data(keys []string) string {
	members := []string{}
	for _, f := range p.fields {
		k := identifier(f["key"])
		if keys == nil || slices.Contains(keys, k) {
			members = append(members, "'"+k+"',"+p.expression(f, true))
		}
	}
	return "JSON_OBJECT(" + strings.Join(members, ",") + ")"
}
func (p *image) view() string {
	cols := []string{p.scope + " COLLATE "+mysqlCollation(int(activeVersion.Load()))+" AS _scope", "CAST(" + p.id + " AS BINARY) AS _key", p.data(nil) + " AS _data"}
	for _, f := range p.fields {
		cols = append(cols, p.expression(f, false)+" AS "+quoted(f["key"]))
	}
	return "CREATE OR REPLACE SQL SECURITY INVOKER VIEW " + quoted("ixl_src_"+p.key) + " AS SELECT " + strings.Join(cols, ",") + " FROM " + quoted(p.root) + " r" + p.joins
}
func (s *shape) capture(table, event string) string {
	direct := s.root == table
	old, now := s.project(table, "OLD", "a", event != "INSERT"), s.project(table, "NEW", "b", event != "DELETE")
	result, operation := now, "update"
	if direct && event == "DELETE" {
		result, operation = old, "delete"
	}
	if direct && event == "INSERT" {
		operation = "create"
	}
	joins, anchor := result.joins, "(SELECT 1 AS anchor) AS r"
	where := []string{}
	if !direct {
		anchor = quoted(s.root) + " r"
		where = append(where, "("+old.match+" OR "+now.match+")")
	}
	if operation == "update" {
		joins = old.joins + now.joins
		where = append(where, "NOT (CAST("+old.data(nil)+" AS BINARY) <=> CAST("+now.data(nil)+" AS BINARY))")
	}
	expected := "NULL"
	if operation != "create" && len(s.expected) > 0 {
		expected = old.data(s.expected)
	}
	stmt := "INSERT INTO ixl_outbox(event_id,root_event_id,correlation_id,scope_id,object_key,origin_connection_id,local_key,operation,data,expected) SELECT UUID(),COALESCE(ctx.root_event_id,''),COALESCE(ctx.correlation_id,'')," + result.scope + ",'" + s.key + "',ctx.origin_connection_id," + result.id + ",'" + operation + "'," + result.data(nil) + "," + expected + " FROM " + anchor + " LEFT JOIN ixl_write_context ctx ON ctx.connection_id=CONNECTION_ID() AND ctx.scope_id=" + result.scope + joins
	if len(where) > 0 {
		stmt += " WHERE " + strings.Join(where, " AND ")
	}
	stmt += " FOR SHARE"
	if direct && event == "UPDATE" {
		immutable := slices.Clone(s.identity)
		if s.tenant != "" {
			immutable = append(immutable, s.tenant)
		}
		tests := []string{}
		for _, k := range immutable {
			tests = append(tests, "NOT (CAST(OLD."+quoted(k)+" AS BINARY) <=> CAST(NEW."+quoted(k)+" AS BINARY))")
		}
		stmt = "BEGIN IF " + strings.Join(tests, " OR ") + " THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='immutable-object-key'; END IF; " + stmt + "; END"
	}
	return stmt
}
func (s *shape) statements(external bool) M {
	evt := "ixl_evt_" + s.key
	desired := M{evt: "CREATE OR REPLACE SQL SECURITY INVOKER VIEW " + quoted(evt) + " AS SELECT * FROM ixl_outbox WHERE object_key='" + s.key + "'"}
	if !external {
		desired["ixl_src_"+s.key] = s.project("", "", "v", true).view()
		for i, table := range s.tables {
			for _, event := range []string{"INSERT", "UPDATE", "DELETE"} {
				name := fmt.Sprintf("ixl_cap_%s_%d_%c", s.key, i, event[0])
				desired[name] = "CREATE TRIGGER " + quoted(name) + " AFTER " + event + " ON " + quoted(table) + " FOR EACH ROW " + s.capture(table, event)
			}
		}
	}
	return desired
}
