package main

import (
	"errors"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/go-mysql-org/go-mysql/replication"
)

var errInvalidEvent = errors.New("invalid replication event")

type output struct {
	database string
	file     string
	pos      uint32
	wire     *protocol
	pending  []string
	last     time.Time
}

func newOutput(c config, wire *protocol) *output {
	return &output{database: c.Database, file: c.File, pos: c.Pos, wire: wire, last: time.Now()}
}

func validFilename(name string) bool {
	return name != "" && len(name) <= 255 && utf8.ValidString(name) && !strings.ContainsAny(name, "\x00\r\n")
}

func (o *output) outboxInsert(row *replication.RowsEvent) bool {
	return row.Type() == replication.EnumRowsEventTypeInsert &&
		string(row.Table.Schema) == o.database && string(row.Table.Table) == "ixl_outbox"
}

func (o *output) decodeRows(row *replication.RowsEvent, data []byte) (err error) {
	defer func() {
		if recover() != nil {
			err = errInvalidEvent
		}
	}()
	start, err := row.DecodeHeader(data)
	if err != nil || row.Table == nil {
		return errInvalidEvent
	}
	if !o.outboxInsert(row) {
		return nil
	}
	return row.DecodeData(start, data)
}

func (o *output) rows(event *replication.RowsEvent) error {
	if !o.outboxInsert(event) {
		return nil
	}
	if len(event.Rows) == 0 {
		return errInvalidEvent
	}
	for _, row := range event.Rows {
		if len(row) == 0 {
			return errInvalidEvent
		}
		var id string
		switch v := row[0].(type) {
		case string:
			id = v
		case []byte:
			id = string(v)
		}
		if id == "" || !utf8.ValidString(id) {
			return errInvalidEvent
		}
		o.pending = append(o.pending, id)
	}
	return nil
}

func (o *output) commit(header *replication.EventHeader, ddl *string) error {
	if header.LogPos <= o.pos || header.LogPos < 4 {
		return errInvalidEvent
	}
	o.pos = header.LogPos
	if len(o.pending) == 0 && ddl == nil && time.Since(o.last) < 30*time.Second {
		return nil
	}
	for row, id := range o.pending {
		if err := o.plan(id, row); err != nil {
			return err
		}
	}
	if err := o.wire.confirm(map[string]any{
		"type": "checkpoint", "file": o.file, "pos": o.pos, "timestamp": header.Timestamp, "ddl": ddl,
	}); err != nil {
		return err
	}
	o.pending = nil
	o.last = time.Now()
	return nil
}

func (o *output) query(header *replication.EventHeader, event *replication.QueryEvent) error {
	statement := strings.TrimSpace(string(event.Query))
	words := strings.Fields(strings.TrimSuffix(statement, ";"))
	if len(words) == 0 {
		return nil
	}
	switch strings.ToUpper(words[0]) {
	case "ROLLBACK":
		if len(words) > 1 && strings.EqualFold(words[1], "TO") {
			return nil
		}
		o.pending = nil
		return nil
	case "COMMIT":
		return o.commit(header, nil)
	case "ALTER", "CREATE", "DROP", "RENAME":
		if strings.Contains(strings.ToLower(statement), "ixl_outbox") {
			if !utf8.ValidString(statement) {
				return errInvalidEvent
			}
			return o.commit(header, &statement)
		}
	}
	return nil
}

func (o *output) handle(event *replication.BinlogEvent) error {
	switch value := event.Event.(type) {
	case *replication.RowsEvent:
		return o.rows(value)
	case *replication.QueryEvent:
		return o.query(event.Header, value)
	case *replication.XIDEvent:
		return o.commit(event.Header, nil)
	case *replication.RotateEvent:
		name := string(value.NextLogName)
		if !validFilename(name) {
			return errInvalidEvent
		}
		if name != o.file {
			o.file, o.pos = name, 0
		}
	case *replication.TransactionPayloadEvent:
		for _, nested := range value.Events {
			switch nested.Event.(type) {
			case *replication.TransactionPayloadEvent, *replication.RotateEvent:
				return errInvalidEvent
			}
			inner := *nested
			inner.Header = event.Header
			if err := o.handle(&inner); err != nil {
				return err
			}
		}
	}
	return nil
}
