package main

import (
	"regexp"
	"strings"
)

type sourceVersion struct {
	major, minor, revision int
	schema                 string
}

func mysqlSourceVersion(db DB, internal bool) (sourceVersion, error) {
	row, err := one(db, "SELECT VERSION() AS server_version,DATABASE() AS dbname")
	if err != nil {
		return sourceVersion{}, err
	}
	info := lowerKeys(row)
	parts := dimensions.FindAllString(str(info["server_version"]), 3)
	if len(parts) < 3 {
		if internal {
			return sourceVersion{}, fault(422, "mysql-version")
		}
		return sourceVersion{}, fault(422, "source-version")
	}
	return sourceVersion{num(parts[0]), num(parts[1]), num(parts[2]), str(info["dbname"])}, nil
}

func (v sourceVersion) atLeast(major, minor, rev int) bool {
	return v.major > major || v.major == major && (v.minor > minor || v.minor == minor && v.revision >= rev)
}

const sourceLegacyName = `("[^"]+"|\x60[^\x60]+\x60|[\w$]+)`

var sourceLegacyFK = regexp.MustCompile(`(?im)^\s*(CONSTRAINT\s+` + sourceLegacyName + `\s+)?FOREIGN KEY\s*(` +
	sourceLegacyName + `\s*)?\(([^)]+)\)\s+REFERENCES\s+(` + sourceLegacyName + `\.)?` + sourceLegacyName +
	`\s*\(([^)]+)\)([^,\n]*)`)
var sourceLegacyAction = regexp.MustCompile(`ON\s+(UPDATE|DELETE)\s+(RESTRICT|CASCADE|SET NULL|NO ACTION|SET DEFAULT)`)

func mysqlLegacyReferences(db DB, table M, schema string) error {
	row, err := one(db, "SHOW CREATE TABLE "+quoted(table["name"]))
	if err != nil {
		return err
	}
	ddl := str(lowerKeys(row)["create table"])
	clean := func(word string) string { return strings.Trim(word, " \"\x60") }
	for i, parts := range sourceLegacyFK.FindAllStringSubmatch(ddl, -1) {
		name, owner, target := clean(parts[2]), clean(parts[7]), clean(parts[8])
		if name == "" {
			name = "fk_" + str(i)
		}
		left, right := strings.Split(parts[5], ","), strings.Split(parts[9], ",")
		if len(left) != len(right) {
			return fault(422, "invalid-reference")
		}
		rules := map[string]string{"UPDATE": "RESTRICT", "DELETE": "RESTRICT"}
		for _, action := range sourceLegacyAction.FindAllStringSubmatch(strings.ToUpper(parts[10]), -1) {
			rules[action[1]] = action[2]
		}
		for j, key := range left {
			foreignInfo(table, M{"name": name, "col": clean(key), "target": target, "ref": clean(right[j]),
				"onUpdate": rules["UPDATE"], "onDelete": rules["DELETE"], "localSchema": owner == "" || owner == schema})
		}
	}
	return nil
}
