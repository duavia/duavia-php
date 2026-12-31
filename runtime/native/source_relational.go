package main

import "strings"

var sourceColumns = map[string]string{
	"oracle": `SELECT table_name AS tbl,column_name AS name,data_type AS declaration,char_length AS "length",
 data_precision AS prec,data_scale AS scale,nullable AS nullable,data_default AS defaultvalue,
 virtual_column AS generated,identity_column AS autoincrement FROM user_tab_columns ORDER BY table_name,column_id`,
	"postgresql": `SELECT table_name AS tbl,column_name AS name,udt_name AS declaration,character_maximum_length AS length,
 numeric_precision AS prec,numeric_scale AS scale,datetime_precision AS fraction,is_nullable AS nullable,column_default AS defaultvalue,
 is_generated='ALWAYS' AS generated,is_identity='YES' OR column_default LIKE 'nextval(%' AS autoincrement
 FROM information_schema.columns WHERE table_schema=current_schema() ORDER BY table_name,ordinal_position`,
	"sqlserver": `SELECT TABLE_NAME AS tbl,COLUMN_NAME AS name,DATA_TYPE AS declaration,CHARACTER_MAXIMUM_LENGTH AS length,
 NUMERIC_PRECISION AS prec,NUMERIC_SCALE AS scale,DATETIME_PRECISION AS fraction,IS_NULLABLE AS nullable,COLUMN_DEFAULT AS defaultvalue,
 COLUMNPROPERTY(OBJECT_ID(QUOTENAME(TABLE_SCHEMA)+'.'+QUOTENAME(TABLE_NAME)),COLUMN_NAME,'IsIdentity') AS autoincrement
 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA=SCHEMA_NAME() ORDER BY TABLE_NAME,ORDINAL_POSITION`,
}
var sourceIndexes = map[string]string{
	"oracle": `SELECT i.table_name AS tbl,i.index_name AS name,i.column_name AS col,x.uniqueness AS is_unique FROM user_ind_columns i
 JOIN user_indexes x ON i.index_name=x.index_name ORDER BY i.table_name,i.index_name,i.column_position`,
	"sqlserver": `SELECT OBJECT_NAME(i.object_id) AS tbl,i.name AS name,COL_NAME(i.object_id,k.column_id) AS col,i.is_unique,i.has_filter AS partial
 FROM sys.indexes i JOIN sys.index_columns k ON i.object_id=k.object_id AND i.index_id=k.index_id
 WHERE OBJECT_SCHEMA_NAME(i.object_id)=SCHEMA_NAME() AND k.key_ordinal>0 ORDER BY i.object_id,i.name,k.key_ordinal`,
	"postgresql": `SELECT t.relname AS tbl,idx.relname AS name,a.attname AS col,i.indisunique AS is_unique,i.indpred IS NOT NULL AS partial
 FROM pg_index i JOIN pg_class t ON t.oid=i.indrelid JOIN pg_class idx ON idx.oid=i.indexrelid
 CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum,pos) LEFT JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=k.attnum
 WHERE t.relnamespace=current_schema()::regnamespace AND k.pos<=i.indnkeyatts ORDER BY t.relname,idx.relname,k.pos`,
}

func relationalTables(db DB, driver string) ([]M, error) {
	tables := []M{}
	byName := map[string]M{}
	data, e := rows(db, sourceColumns[driver])
	if e != nil {
		return nil, e
	}
	for _, record := range data {
		r := lowerKeys(record)
		name := str(r["tbl"])
		if !validTable(name) {
			continue
		}
		if byName[name] == nil {
			byName[name] = tableInfo(name, driver)
			tables = append(tables, byName[name])
		}
		if driver == "oracle" {
			r["nullable"] = r["nullable"] == "Y"
			r["fraction"] = r["scale"]
		}
		if driver == "postgresql" && r["declaration"] == "timestamp" {
			r["declaration"] = "datetime"
		}
		if driver == "sqlserver" && strings.EqualFold(str(r["declaration"]), "timestamp") {
			r["declaration"] = "rowversion"
		}
		addColumn(byName[name], normalizeColumn(r))
	}
	indexes, e := rows(db, sourceIndexes[driver])
	if e != nil {
		return nil, e
	}
	for _, record := range indexes {
		i := lowerKeys(record)
		if t := byName[str(i["tbl"])]; t != nil {
			indexInfo(t, str(i["name"]), i["col"], yes(i["is_unique"]) || i["is_unique"] == "UNIQUE", yes(i["partial"]))
		}
	}
	if e = sourceReferences(db, driver, byName); e != nil {
		return nil, e
	}
	if e = sourceTriggerList(db, driver, byName); e != nil {
		return nil, e
	}
	return tables, nil
}
