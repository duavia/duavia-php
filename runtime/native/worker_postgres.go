package main

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/binary"
	"fmt"
	"slices"
	"unicode/utf8"
)

type workerFrame struct {
	data    []byte
	invalid bool
}

func (f *workerFrame) take(count int) []byte {
	if count < 0 || len(f.data) < count {
		f.invalid = true
		return nil
	}
	b := f.data[:count]
	f.data = f.data[count:]
	return b
}
func (f *workerFrame) number(count int) int {
	data := f.take(count)
	if data == nil {
		return 0
	}
	switch count {
	case 1:
		return int(data[0])
	case 2:
		return int(binary.BigEndian.Uint16(data))
	case 4:
		return int(binary.BigEndian.Uint32(data))
	}
	f.invalid = true
	return 0
}
func (f *workerFrame) name() string {
	end := bytes.IndexByte(f.data, 0)
	if end < 0 || !utf8.Valid(f.data[:end]) {
		f.invalid = true
		return ""
	}
	return string(f.take(end + 1)[:end])
}

type workerRelation struct {
	table  string
	fields []string
}

func (f *workerFrame) relation(schema string, changes *workerChanges) workerRelation {
	ns, table := f.name(), f.name()
	if ns != schema {
		table = ""
	}
	f.take(1)
	fields := make([]string, f.number(2))
	for i := range fields {
		f.take(1)
		name, oid := f.name(), f.number(4)
		f.take(4)
		if f.invalid {
			break
		}
		switch oid {
		case 20, 21, 23, 25, 1042, 1043, 2950:
			if slices.Contains(changes.columns[table], name) {
				fields[i] = name
			}
		}
	}
	return workerRelation{table, fields}
}

func (f *workerFrame) tuple(rel workerRelation) M {
	if f.number(2) != len(rel.fields) {
		f.invalid = true
		return nil
	}
	values := M{}
	for _, name := range rel.fields {
		switch f.number(1) {
		case 'n', 'u':
			continue
		case 't':
			data := f.take(f.number(4))
			if name != "" {
				if !utf8.Valid(data) {
					f.invalid = true
					return nil
				}
				values[name] = string(data)
			}
		default:
			f.invalid = true
			return nil
		}
		if f.invalid {
			return nil
		}
	}
	return values
}

func (c *workerChanges) postgres(ctx context.Context, db *sql.DB, settings M, position string) (string, error) {
	var advanced, end string
	slot := str(settings["slot"])
	err := db.QueryRowContext(ctx, "SELECT end_lsn::text FROM pg_replication_slot_advance($1,$2::pg_lsn)", slot, position).Scan(&advanced)
	if err != nil {
		return "", err
	}
	if err = db.QueryRowContext(ctx, "SELECT pg_current_wal_flush_lsn()::text").Scan(&end); err != nil {
		return "", err
	}
	req, err := db.QueryContext(ctx, `SELECT data FROM pg_logical_slot_peek_binary_changes($1,$2::pg_lsn,4000,
   'proto_version','1','publication_names',$3)`, slot, end, settings["publication"])
	if err != nil {
		return "", err
	}
	defer req.Close()
	relations := map[int]workerRelation{}
	pending := false
	invalid := fault(409, "cdc-frame")
	for req.Next() {
		var data []byte
		if err = req.Scan(&data); err != nil {
			return "", err
		}
		frame := workerFrame{data: data}
		kind := frame.number(1)
		switch kind {
		case 'B':
			if pending {
				return "", invalid
			}
			pending = true
		case 'C':
			if !pending {
				return "", invalid
			}
			frame.take(9)
			hi, lo := frame.number(4), frame.number(4)
			end = fmt.Sprintf("%X/%X", hi, lo)
			pending = false
		case 'R':
			oid := frame.number(4)
			relations[oid] = frame.relation(str(settings["schema"]), c)
		case 'T':
			count := frame.number(4)
			frame.take(1)
			if count > len(frame.data)/4 {
				return "", invalid
			}
			for range count {
				rel, ok := relations[frame.number(4)]
				if !ok {
					return "", invalid
				}
				c.record(rel.table, nil)
			}
		case 'I', 'U', 'D':
			rel, ok := relations[frame.number(4)]
			if !ok || !pending {
				return "", invalid
			}
			marker := frame.number(1)
			if marker == 'K' || marker == 'O' {
				c.record(rel.table, frame.tuple(rel))
				if kind == 'D' {
					break
				}
				marker = frame.number(1)
			}
			if marker != 'N' {
				return "", invalid
			}
			c.record(rel.table, frame.tuple(rel))
		case 'Y', 'O':
		default:
			return "", invalid
		}
		if frame.invalid {
			return "", invalid
		}
	}
	if err = req.Err(); err != nil {
		return "", err
	}
	if pending {
		return "", fault(409, "cdc-transaction")
	}
	return end, nil
}
