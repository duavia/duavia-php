package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"io"
	"strings"
	"unicode/utf8"

	"github.com/go-mysql-org/go-mysql/replication"
)

var errInvalidEvent = errors.New("invalid replication event")

type output struct {
	database string
	file     string
	pos      uint32
	writer   *bufio.Writer
	encoder  *json.Encoder
}

func newOutput(c config, w io.Writer) *output {
	writer := bufio.NewWriter(w)
	return &output{c.Database, c.File, c.Pos, writer, json.NewEncoder(writer)}
}

func validFilename(name string) bool {
	return name != "" && len(name) <= 255 && utf8.ValidString(name) && !strings.ContainsAny(name, "\x00\r\n")
}

func (o *output) send(message any) error {
	if o.encoder.Encode(message) != nil || o.writer.Flush() != nil {
		return errors.New("output stream interrupted")
	}
	return nil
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
		if err := o.send(map[string]string{"type": "row", "id": id}); err != nil {
			return err
		}
	}
	return nil
}

func (o *output) commit(header *replication.EventHeader, ddl *string) error {
	if header.LogPos <= o.pos || header.LogPos < 4 {
		return errInvalidEvent
	}
	o.pos = header.LogPos
	return o.send(map[string]any{
		"type": "commit", "file": o.file, "pos": o.pos, "timestamp": header.Timestamp, "ddl": ddl,
	})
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
		return o.send(map[string]string{"type": "rollback"})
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
			if err := o.handle(nested); err != nil {
				return err
			}
		}
	}
	return nil
}
