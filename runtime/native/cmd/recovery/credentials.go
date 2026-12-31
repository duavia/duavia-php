package main

import (
	"database/sql"
	"strings"
)

type sealedField struct {
	table, primary, column string
	keyID                  bool
}
type record struct {
	first, second, encoded, keyID string
}

func (f sealedField) page(tx *sql.Tx, last *record) []record {
	columns := f.primary
	if !strings.Contains(columns, ",") {
		columns += ",''"
	}
	columns += "," + f.column
	if f.keyID {
		columns += ",key_id"
	} else {
		columns += ",''"
	}
	query := "SELECT " + columns + " FROM " + f.table + " WHERE " + f.column + " IS NOT NULL"
	args := []any{}
	if last != nil {
		condition, bindings := f.key(*last, ">")
		query += " AND " + condition
		args = bindings
	}
	rows, err := tx.Query(query+" ORDER BY "+f.primary+" LIMIT 100 FOR UPDATE", args...)
	check(err)
	defer rows.Close()
	list := []record{}
	for rows.Next() {
		var rec record
		check(rows.Scan(&rec.first, &rec.second, &rec.encoded, &rec.keyID))
		list = append(list, rec)
	}
	check(rows.Err())
	return list
}

func (f sealedField) key(row record, op string) (string, []any) {
	if strings.Contains(f.primary, ",") {
		first,second,_:=strings.Cut(f.primary,",")
		if op==">" {
			return "("+first+">? OR ("+first+"=? AND "+second+">?))",[]any{row.first,row.first,row.second}
		}
		return first+"=? AND "+second+"=?",[]any{row.first,row.second}
	}
	return f.primary + op + "?", []any{row.first}
}

func (f sealedField) replace(tx *sql.Tx, row record, next vault, value []byte) {
	condition, keys := f.key(row, "=")
	assignments := f.column + "=?"
	args := []any{next.seal(value)}
	columns := f.column
	if f.keyID {
		columns += ",key_id"
		assignments += ",key_id=?"
		args = append(args, next.id)
	} else {
		columns += ",''"
	}
	result, err := tx.Exec("UPDATE "+f.table+" SET "+assignments+" WHERE "+condition, append(args, keys...)...)
	check(err)
	count, err := result.RowsAffected()
	check(err)
	need(count == 1)
	var stored, keyID string
	check(tx.QueryRow("SELECT "+columns+" FROM "+f.table+" WHERE "+condition, keys...).Scan(&stored, &keyID))
	need((!f.keyID || keyID == next.id) && equal(value, next.open(stored)))
}

func (r *rotation) credentials(write bool) {
	for _, field := range []sealedField{
		{"ixl_credentials", "credential_id", "material", true},
		{"ixl_business_routes", "route_id", "token", false},
		{"ixl_reconciliations", "run_id", "cursor_data", false},
		{"ixl_reconciliation_rows", "run_id,external_id", "payload", false},
	} {
		var last *record
		for {
			count := 0
			r.transaction(func(tx *sql.Tx) {
				batch := field.page(tx, last)
				count = len(batch)
				for i, row := range batch {
					value := r.plain(row.encoded)
					if write && (!strings.HasPrefix(row.encoded, r.next.id+".") || field.keyID && row.keyID != r.next.id) {
						field.replace(tx, row, r.next, value)
					}
					last = &batch[i]
				}
			})
			if count < 100 {
				break
			}
		}
	}
}
