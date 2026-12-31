package main

import (
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
)

const admJournal = "ixl_ddl_steps"
const admMaskAlter = "ALTER TABLE ixl_permissions ADD COLUMN masks JSON"
const admQuote = "\x60"

type admStep struct {
	name, kind, ddl, statement, object string
	prior                              any
	recovered                          bool
}

type admMigration struct {
	server  *Server
	install DB
	source  M
	steps   []admStep
	remove  bool
}

func (m *admMigration) definitions() ([]admStep, error) {
	var definitions []admStep
	syntax := regexp.MustCompile("^CREATE (TABLE|TRIGGER) (ixl_[a-z0-9_]+)")
	for _, file := range []string{"schema", "admin", "cdc", "business_logic", "reconciliation", "source_cdc"} {
		content, err := os.ReadFile(filepath.Join(m.server.Root, "sql", file+".sql"))
		if err != nil {
			return nil, err
		}
		for _, piece := range strings.Split(strings.ReplaceAll(string(content), "\r\n", "\n"), ";") {
			ddl := strings.TrimSpace(piece)
			if ddl == "" {
				continue
			}
			parts := syntax.FindStringSubmatch(ddl)
			admCheck(len(parts) == 3, "migration-syntax")
			item := admStep{name: parts[2], kind: parts[1], ddl: ddl, statement: ddl}
			if item.name == admJournal {
				definitions = append([]admStep{item}, definitions...)
			} else {
				definitions = append(definitions, item)
			}
		}
	}
	return definitions, nil
}

func admColumns(ddl string) []string {
	keys := []string{}
	body := ddl[strings.IndexByte(ddl, '(')+1:strings.LastIndexByte(ddl, ')')] + ","
	start, depth := 0, 0
	for i, char := range body {
		if char == '(' {
			depth++
		}
		if char == ')' {
			depth--
		}
		if char != ',' || depth != 0 {
			continue
		}
		column := strings.Fields(body[start:i])[0]
		key, _, _ := strings.Cut(column, "(")
		start = i + 1
		switch key {
		case "PRIMARY", "INDEX", "FOREIGN", "CHECK", "UNIQUE":
		default:
			keys = append(keys, strings.Trim(key, admQuote))
		}
	}
	return keys
}

func admObserved(db DB, step admStep) (any, error) {
	var query string
	switch step.kind {
	case "TRIGGER":
		query = "SELECT ACTION_STATEMENT AS ddl FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE() AND TRIGGER_NAME=?"
	case "VIEW":
		query = "SELECT VIEW_DEFINITION AS ddl FROM information_schema.VIEWS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=?"
	case "TABLE":
		row, err := one(db, "SHOW CREATE TABLE "+admQuote+step.name+admQuote)
		if err != nil {
			return nil, err
		}
		return regexp.MustCompile(" AUTO_INCREMENT=[0-9]+").ReplaceAllString(str(row["Create Table"]), ""), nil
	}
	found, err := one(db, query, step.name)
	return found["ddl"], err
}

func (m *admMigration) verify(step admStep, actual any) error {
	if strings.HasPrefix(step.ddl, "DROP ") {
		return require(actual == nil, "object-removal-"+step.name)
	}
	if step.kind == "VIEW" {
		return require(actual != nil, "view-definition-"+step.name)
	}
	if step.kind == "TRIGGER" {
		return require(actual != nil && strings.HasSuffix(step.ddl, str(actual)), "trigger-definition-"+step.name)
	}
	columns, err := rows(m.install, `SELECT COLUMN_NAME AS name FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=? ORDER BY ORDINAL_POSITION`, step.name)
	if err != nil {
		return err
	}
	names := []string{}
	for _, entry := range columns {
		names = append(names, str(entry["name"]))
	}
	return require(strings.Contains(str(actual), "ENGINE=InnoDB") && slices.Equal(admColumns(step.ddl), names), "table-definition-"+step.name)
}

func (m *admMigration) inspect() error {
	objects, err := m.definitions()
	if err != nil {
		return err
	}
	expected, tables := map[string]bool{}, map[string]bool{}
	for _, step := range objects {
		expected[step.name] = true
	}
	existing, err := rows(m.install, `SELECT TABLE_NAME AS name FROM information_schema.TABLES
        WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE'`)
	if err != nil {
		return err
	}
	for _, table := range existing {
		key := str(table["name"])
		if !strings.HasPrefix(strings.ToLower(key), "ixl_") {
			continue
		}
		if !expected[key] {
			return fault(409, "unmanaged-table-"+key)
		}
		tables[key] = true
	}
	journal := map[string]M{}
	if tables[admJournal] {
		if !m.server.exists("install-source") && !m.server.exists("config") {
			return fault(409, "unmanaged-journal")
		}
		if m.server.exists("install-source") {
			value, err := m.server.open(m.server.read("install-source"))
			if err != nil {
				return err
			}
			admCheck(jsonText(decode(value)) == jsonText(m.source), "source-changed")
		}
		records, err := rows(m.install, `SELECT object_name,previous_ddl,desired_ddl,installed_ddl,status FROM ixl_ddl_steps
            WHERE object_key IS NULL ORDER BY started_at,step_no`)
		if err != nil {
			return err
		}
		for _, record := range records {
			journal[str(record["object_name"])] = record
		}
	}
	var pending M
	if m.server.exists("install-step") {
		raw, err := m.server.open(m.server.read("install-step"))
		if err != nil {
			return err
		}
		pending = obj(decode(raw))
	}
	if m.remove {
		if err := m.removeObjects(); err != nil {
			return err
		}
	}
	for _, step := range objects {
		if m.remove && step.kind == "TABLE" {
			continue
		}
		if step.kind != "TABLE" || tables[step.name] {
			step.prior, err = admObserved(m.install, step)
			if err != nil {
				return err
			}
		}
		if err := m.compare(step, journal[step.name], pending); err != nil {
			return err
		}
	}
	return nil
}
