package main

import (
	"database/sql"
	"maps"
	"slices"
	"strings"
	"time"
)

func (w *workerMutation) predicate(keys M) (string, []any, error) {
	conditions, values := []string{}, []any{}
	if len(keys) == 0 {
		return "", nil, fault(422, "missing-key")
	}
	for _, key := range slices.Sorted(maps.Keys(keys)) {
		if keys[key] == nil {
			return "", nil, fault(422, "missing-key")
		}
		conditions = append(conditions, sourceQuote(w.driver, key)+"=?")
		values = append(values, keys[key])
	}
	return " WHERE " + strings.Join(conditions, " AND "), values, nil
}

func (w *workerMutation) lookup(table string, keys M) (bool, error) {
	where, args, err := w.predicate(keys)
	if err != nil {
		return false, err
	}
	q := "SELECT 1 FROM " + sourceQuote(w.driver, table) + where
	if w.driver != "sqlite" && w.driver != "sqlserver" {
		q += " FOR UPDATE"
	}
	result, err := rows(w.store, sourceBind(w.driver, q), args...)
	if err != nil {
		return false, err
	}
	if len(result) > 1 {
		return false, fault(409, "ambiguous-key")
	}
	return len(result) == 1, nil
}

func (w *workerMutation) dbValue(value any) any {
	if date, ok := value.(workerDate); ok {
		if w.driver == "oracle" {
			v, _ := time.Parse("2006-01-02", string(date))
			return v
		}
		return string(date)
	}
	if dt, ok := value.(time.Time); ok && w.driver == "sqlite" {
		return dt.Format("2006-01-02 15:04:05.000000")
	}
	if flag, ok := value.(bool); ok && w.driver == "oracle" {
		if flag {
			return 1
		}
		return 0
	}
	return value
}

func (w *workerMutation) insert(table string, values M, generated string) (string, error) {
	cols, markers, args := []string{}, []string{}, []any{}
	for _, key := range slices.Sorted(maps.Keys(values)) {
		cols = append(cols, sourceQuote(w.driver, key))
		markers = append(markers, "?")
		args = append(args, w.dbValue(values[key]))
	}
	q := "INSERT INTO " + sourceQuote(w.driver, table)
	if len(cols) > 0 || w.driver == "mysql" || w.driver == "mysql-odbc" || w.driver == "mariadb" {
		q += " (" + strings.Join(cols, ",") + ")"
	}
	if w.driver == "sqlserver" && generated != "" {
		q += " OUTPUT INSERTED." + sourceQuote(w.driver, generated)
	}
	if len(cols) == 0 && w.driver == "oracle" && generated != "" {
		q += " (" + sourceQuote(w.driver, generated) + ") VALUES (DEFAULT)"
	} else if len(cols) == 0 && !strings.HasSuffix(q, ")") {
		q += " DEFAULT VALUES"
	} else {
		q += " VALUES (" + strings.Join(markers, ",") + ")"
	}
	if generated == "" {
		return "", exec(w.store, sourceBind(w.driver, q), args...)
	}
	var id string
	switch w.driver {
	case "postgresql", "sqlserver":
		if w.driver == "postgresql" {
			q += " RETURNING " + sourceQuote(w.driver, generated)
		}
		err := w.store.QueryRow(sourceBind(w.driver, q), args...).Scan(&id)
		return id, err
	case "oracle":
		q += " RETURNING " + sourceQuote(w.driver, generated) + " INTO ?"
		err := exec(w.store, sourceBind(w.driver, q), append(args, sql.Out{Dest: &id})...)
		return id, err
	case "mysql-odbc":
		if err := exec(w.store, q, args...); err != nil {
			return "", err
		}
		err := w.store.QueryRow("SELECT LAST_INSERT_ID()").Scan(&id)
		return id, err
	}
	result, err := w.store.Exec(q, args...)
	if err != nil {
		return "", err
	}
	key, err := result.LastInsertId()
	return str(key), err
}

func (w *workerMutation) assignment(key string, value any) string {
	c := sourceQuote(w.driver, key)
	if _, ok := value.(workerDate); !ok {
		return c + "=?"
	}
	switch w.driver {
	case "sqlite":
		return c + "=? || COALESCE(SUBSTR(" + c + ",11),'')"
	case "postgresql":
		return c + "=CAST(? AS date)+COALESCE(CAST(CAST(" + c + " AS timestamp) AS time),TIME '00:00:00')"
	case "sqlserver":
		current := "ISNULL(" + c + ",'19000101')"
		return c + "=DATEADD(day,DATEDIFF(day,CAST(" + current + " AS date),CAST(? AS date))," + current + ")"
	case "oracle":
		return c + "=CAST(? AS TIMESTAMP(9))+COALESCE(CAST(" + c + " AS TIMESTAMP(9))-CAST(TRUNC(" + c + ") AS TIMESTAMP(9)),INTERVAL '0' SECOND)"
	}
	if mysql40() {
		return c+"=CONCAT(?,COALESCE(IF(LENGTH("+c+")=14,DATE_FORMAT("+c+",' %H:%i:%s'),SUBSTR("+c+",11)),''))"
	}
	return c + "=CONCAT(?,COALESCE(SUBSTR(" + c + ",11),''))"
}

func (w *workerMutation) change(table string, keys, changes M) error {
	where, params, err := w.predicate(keys)
	if err != nil {
		return err
	}
	q := "DELETE FROM " + sourceQuote(w.driver, table)
	if w.op == "update" {
		if len(changes) == 0 {
			return nil
		}
		assignments, args := []string{}, []any{}
		for _, key := range slices.Sorted(maps.Keys(changes)) {
			assignments = append(assignments, w.assignment(key, changes[key]))
			args = append(args, w.dbValue(changes[key]))
		}
		q = "UPDATE " + sourceQuote(w.driver, table) + " SET " + strings.Join(assignments, ",")
		params = append(args, params...)
	}
	result, err := w.store.Exec(sourceBind(w.driver, q+where), params...)
	if err != nil {
		return err
	}
	count, err := result.RowsAffected()
	if err != nil {
		return err
	}
	if count > 1 || w.op == "delete" && table == w.def["root"] && count != 1 {
		return fault(409, "record-missing")
	}
	if count == 0 && w.op == "update" {
		exists, err := w.lookup(table, keys)
		if err != nil {
			return err
		}
		if !exists {
			return fault(409, "missing-owned-row")
		}
	}
	return nil
}
