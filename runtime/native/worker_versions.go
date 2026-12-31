package main

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/hex"
	"maps"
	"slices"
	"strconv"
	"strings"
)

func workerMaxLSN(db DB) ([]byte, error) {
	var end []byte
	err := db.QueryRow("SELECT sys.fn_cdc_get_max_lsn()").Scan(&end)
	if err == nil && (len(end) != 10 || bytes.Equal(end, make([]byte, 10))) {
		err = fault(409, "cdc-capture")
	}
	return end, err
}

func workerMaxSCN(db DB) (int64, error) {
	var end int64
	err := db.QueryRow("SELECT DBMS_FLASHBACK.GET_SYSTEM_CHANGE_NUMBER FROM dual").Scan(&end)
	return end, err
}

func (c *workerChanges) selectKeys(table, driver, empty string) string {
	keys := c.columns[table]
	if len(keys) == 0 {
		return empty
	}
	selected := make([]string, len(keys))
	for i, k := range keys {
		selected[i] = sourceQuote(driver, k)
	}
	return strings.Join(selected, ",")
}

func (c *workerChanges) load(ctx context.Context, db *sql.DB, table, query string, args ...any) error {
	data, err := db.QueryContext(ctx, query, args...)
	if err != nil {
		return err
	}
	defer data.Close()
	keys := c.columns[table]
	values := make([]any, len(keys))
	dest := make([]any, len(keys))
	for i := range keys {
		dest[i] = &values[i]
	}
	for data.Next() {
		if len(keys) == 0 {
			c.record(table, nil)
			break
		}
		if err = data.Scan(dest...); err != nil {
			return err
		}
		row := M{}
		for i, key := range keys {
			if values[i] != nil {
				row[key] = str(values[i])
			}
		}
		c.record(table, row)
	}
	return data.Err()
}

func (c *workerChanges) sqlserver(ctx context.Context, db *sql.DB, settings M, position string) (string, error) {
	end, err := workerMaxLSN(db)
	if err != nil {
		return "", err
	}
	last, err := hex.DecodeString(position)
	if err != nil || len(last) != 10 || bytes.Compare(last, end) > 0 {
		return "", fault(409, "cdc-position")
	}
	if bytes.Equal(last, end) {
		return position, nil
	}
	var start []byte
	err = db.QueryRowContext(ctx, "SELECT sys.fn_cdc_increment_lsn(?)", last).Scan(&start)
	if err != nil {
		return "", err
	}
	for _, table := range slices.Sorted(maps.Keys(c.targets)) {
		instance := str(obj(settings["instances"])[table])
		if instance == "" {
			return "", fault(409, "cdc-coverage")
		}
		var minimum []byte
		err = db.QueryRowContext(ctx, "SELECT sys.fn_cdc_get_min_lsn(?)", instance).Scan(&minimum)
		if err != nil {
			return "", err
		}
		if len(minimum) != 10 || bytes.Equal(minimum, make([]byte, 10)) || bytes.Compare(start, minimum) < 0 {
			return "", fault(409, "cdc-retention")
		}
		function := "cdc.[fn_cdc_get_all_changes_" + strings.ReplaceAll(instance, "]", "]]") + "]"
		query := "SELECT " + c.selectKeys(table, "sqlserver", "TOP (1) __$operation") + " FROM " + function + "(?,?,'all update old')"
		if err = c.load(ctx, db, table, query, start, end); err != nil {
			return "", err
		}
	}
	return hex.EncodeToString(end), nil
}

func (c *workerChanges) oracle(ctx context.Context, db *sql.DB, position string) (string, error) {
	end, err := workerMaxSCN(db)
	if err != nil {
		return "", err
	}
	start, err := strconv.ParseInt(position, 10, 64)
	if err != nil || start <= 0 || start > end {
		return "", fault(409, "cdc-position")
	}
	if start == end {
		return position, nil
	}
	for _, table := range slices.Sorted(maps.Keys(c.targets)) {
		query := "SELECT " + c.selectKeys(table, "oracle", "VERSIONS_STARTSCN") + " FROM " + sourceQuote("oracle", table) +
			" VERSIONS BETWEEN SCN :1 AND :2 WHERE (VERSIONS_STARTSCN>:3 OR VERSIONS_ENDSCN>:4)"
		if len(c.columns[table]) == 0 {
			query += " AND ROWNUM=1"
		}
		if err = c.load(ctx, db, table, query, start, end, start, start); err != nil {
			for _, code := range []string{"ORA-01466", "ORA-01555", "ORA-08180", "ORA-08181"} {
				if strings.Contains(err.Error(), code) {
					return "", fault(409, "cdc-retention")
				}
			}
			return "", err
		}
	}
	return str(end), nil
}
