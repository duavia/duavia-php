package main

import (
	"crypto/rand"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"fmt"
	guuid "github.com/google/uuid"
	"strconv"
	"strings"
	"time"
)

type M = map[string]any
type DB interface {
	Exec(string, ...any) (sql.Result, error)
	Query(string, ...any) (*sql.Rows, error)
	QueryRow(string, ...any) *sql.Row
}
type Fault struct {
	Status int
	Code   string
}

func (f *Fault) Error() string            { return f.Code }
func fault(status int, code string) error { return &Fault{status, code} }
func require(ok bool, code string) error {
	if !ok {
		return fault(422, code)
	}
	return nil
}
func fail(status int, code string) { panic(fault(status, code)) }
func str(v any) string {
	switch x := v.(type) {
	case nil:
		return ""
	case string:
		return x
	case []byte:
		return string(x)
	case time.Time:
		return x.Format("2006-01-02 15:04:05.999999")
	default:
		return fmt.Sprint(v)
	}
}
func obj(v any) M { x, _ := v.(M); return x }
func arr(v any) []any {
	switch x := v.(type) {
	case []any:
		return x
	case []M:
		out := make([]any, len(x))
		for i, v := range x {
			out[i] = v
		}
		return out
	case []string:
		out := make([]any, len(x))
		for i, v := range x {
			out[i] = v
		}
		return out
	}
	return nil
}
func num(v any) int { n, _ := strconv.Atoi(str(v)); return n }
func yes(v any) bool {
	switch str(v) {
	case "1", "true", "YES":
		return true
	}
	return false
}
func jsonText(v any) string {
	b, e := json.Marshal(v)
	if e != nil {
		fail(422, "invalid-json")
	}
	return string(b)
}
func decode(v any) any {
	var value any
	d := json.NewDecoder(strings.NewReader(str(v)))
	d.UseNumber()
	if d.Decode(&value) != nil || d.More() {
		return nil
	}
	return value
}
func randomBytes(n int) []byte { raw := make([]byte, n); rand.Read(raw); return raw }
func token() string            { return base64.RawURLEncoding.EncodeToString(randomBytes(32)) }
func uuid() string             { return guuid.NewString() }
func rows(db DB, query string, args ...any) ([]M, error) {
	result, err := db.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer result.Close()
	cols, err := result.Columns()
	if err != nil {
		return nil, err
	}
	output := []M{}
	entries := make([]any, len(cols))
	targets := make([]any, len(cols))
	for i := range cols {
		targets[i] = &entries[i]
	}
	for result.Next() {
		if err = result.Scan(targets...); err != nil {
			return nil, err
		}
		item := M{}
		for i, key := range cols {
			v := entries[i]
			switch v.(type) {
			case []byte, time.Time:
				v = str(v)
			}
			item[key] = v
		}
		output = append(output, item)
	}
	return output, result.Err()
}
func one(db DB, query string, args ...any) (M, error) {
	data, err := rows(db, query, args...)
	if err != nil || len(data) == 0 {
		return nil, err
	}
	return data[0], nil
}
func exec(db DB, query string, args ...any) error { _, err := db.Exec(query, args...); return err }
func transaction(db *sql.DB, fn func(*sql.Tx) error) error {
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if err = fn(tx); err != nil {
		return err
	}
	return tx.Commit()
}
