package main

import (
	"errors"
	"github.com/go-sql-driver/mysql"
	"slices"
)

func apiRecord(db DB, scope, key, local string, lock bool) (M, error) {
	if !apiKey.MatchString(key) {
		return nil, fault(404, "not-found")
	}
	sql := "SELECT _data FROM " + apiQuote("ixl_src_"+key) + " WHERE _scope=? AND _key=?"
	args := []any{scope, local}
	if apiExternalSource() {
		sql = "SELECT data AS _data FROM ixl_source_rows WHERE scope_id=? AND object_key=? AND local_key=?"
		args = []any{scope, key, local}
	}
	if lock {
		sql += " FOR UPDATE"
	}
	row, err := one(db, sql, args...)
	if err != nil {
		return nil, err
	}
	if row == nil {
		return nil, fault(404, "not-found")
	}
	data := obj(decode(row["_data"]))
	if data == nil || str(data["id"]) != local {
		return nil, fault(404, "not-found")
	}
	return data, nil
}

func apiLocal(db DB, scope, connection, key, external string, lock bool) (string, error) {
	sql := `SELECT local_key,status FROM ixl_identity_map
        WHERE scope_id=? AND connection_id=? AND object_key=? AND external_id=?`
	if lock {
		sql += " FOR UPDATE"
	}
	row, err := one(db, sql, scope, connection, key, external)
	if err != nil {
		return "", err
	}
	if row == nil || row["status"] != "active" {
		return "", fault(404, "not-found")
	}
	return str(row["local_key"]), nil
}

func apiExternal(db DB, scope, connection, key, local, proposed string, history bool) (string, error) {
	query := `SELECT external_id,status FROM ixl_identity_map
        WHERE scope_id=? AND connection_id=? AND object_key=? AND local_key=?`
	row, err := one(db, query, scope, connection, key, local)
	if err != nil {
		return "", err
	}
	if row == nil {
		id := proposed
		if id == "" {
			id = uuid()
		}
		if !apiID(id, 160) {
			return "", fault(422, "invalid-external-id")
		}
		err = exec(db, `INSERT INTO ixl_identity_map(scope_id,connection_id,object_key,external_id,local_key,logical_identity)
            VALUES(?,?,?,?,?,MD5(?))`, scope, connection, key, id, local, local)
		if err == nil {
			return id, nil
		}
		var duplicate *mysql.MySQLError
		if !errors.As(err, &duplicate) || duplicate.Number != 1062 {
			return "", err
		}
		row, err = one(db, query+" FOR UPDATE", scope, connection, key, local)
		if err != nil {
			return "", err
		}
	}
	if row == nil || !history && row["status"] != "active" || proposed != "" && proposed != str(row["external_id"]) {
		return "", fault(409, "identity-conflict")
	}
	return str(row["external_id"]), nil
}

func apiProject(db DB, scope, connection string, def M, local string, data M, fields []string, history bool) (M, error) {
	out := M{}
	for key, field := range apiFields(def) {
		value, exists := data[key]
		if !exists || yes(field["internal"]) || !slices.Contains(fields, key) {
			continue
		}
		if mapping := str(field["mapping"]); value != nil && mapping != "" {
			identity := str(value)
			if key == "id" {
				identity = local
			}
			mapped, err := apiExternal(db, scope, connection, mapping, identity, "", history)
			if err != nil {
				return nil, err
			}
			value = mapped
		}
		out[key] = value
	}
	return apiMask(db, scope, connection, str(def["key"]), out)
}

func apiVisible(db DB, scope, conn, key string, data M, export bool) (bool, error) {
	rules := [][2]string{{"inbound", "read"}}
	if export {
		rules = append(rules, [2]string{"inbound", "export"}, [2]string{"outbound", "export"})
	}
	for _, pair := range rules {
		ok, err := apiMatches(db, scope, conn, key, pair[0], pair[1], data)
		if !ok || err != nil {
			return false, err
		}
	}
	return true, nil
}

func apiRead(db DB, scope, conn, key string, def M, fields []string, id string) (M, error) {
	local, err := apiLocal(db, scope, conn, key, id, false)
	if err != nil {
		return nil, err
	}
	data, err := apiRecord(db, scope, key, local, false)
	if err != nil {
		return nil, err
	}
	ok, err := apiVisible(db, scope, conn, key, data, false)
	if err != nil {
		return nil, err
	}
	if !ok {
		return nil, fault(404, "not-found")
	}
	return apiProject(db, scope, conn, def, local, data, fields, false)
}

func apiExport(db DB, scope, conn, key string, def M, fields []string, items []any) ([]M, error) {
	result := []M{}
	for _, item := range items {
		row := obj(item)
		data := obj(decode(row["data"]))
		ok, err := apiVisible(db, scope, conn, key, data, true)
		if err != nil {
			return nil, err
		}
		if !ok {
			continue
		}
		projected, err := apiProject(db, scope, conn, def, str(row["local_key"]), data, fields, true)
		if err != nil {
			return nil, err
		}
		result = append(result, projected)
	}
	return result, nil
}
