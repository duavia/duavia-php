#pragma once
#include "admin.h"
#include "api.h"
#include <ctype.h>
J table_info(J result,const char *name,const char *engine);
void add_column(J table,J col);
void add_index(J table,J name,J column,bool unique,bool partial);
void add_foreign(J table,J name,J col,J target,J ref,J update,J remove,bool local);
void add_trigger(J table,J name,J event,J timing);
J normalize_row(J row);
void source_column(J table,J row);
void source_links(DB *db,const char *d,J tables,bool fk,bool triggers);
J mysql_tables(DB *db);
J sqlite_tables(DB *db);
static inline const char *qForeign(const char *d){
    if(eq(d,"mysql"))return "SELECT k.TABLE_NAME AS tbl,k.CONSTRAINT_NAME AS fk,k.COLUMN_NAME AS col,k.REFERENCED_TABLE_NAME AS target_table, k.REFERENCED_COLUMN_NAME AS target_column,k.REFERENCED_TABLE_SCHEMA=DATABASE() AS same_schema, r.UPDATE_RULE AS update_rule,r.DELETE_RULE AS delete_rule FROM information_schema.KEY_COLUMN_USAGE k JOIN information_schema.REFERENTIAL_CONSTRAINTS r ON r.CONSTRAINT_SCHEMA=k.CONSTRAINT_SCHEMA AND r.CONSTRAINT_NAME=k.CONSTRAINT_NAME AND r.TABLE_NAME=k.TABLE_NAME WHERE k.TABLE_SCHEMA=DATABASE() ORDER BY k.TABLE_NAME,k.CONSTRAINT_NAME,k.ORDINAL_POSITION";
    if(eq(d,"postgresql"))return "SELECT parent.relname AS tbl,k.conname AS fk,a.attname AS col,b.attname AS target_column, child.relname AS target_table,child.relnamespace=parent.relnamespace AS same_schema, k.confupdtype AS update_rule,k.confdeltype AS delete_rule FROM pg_catalog.pg_constraint k JOIN pg_catalog.pg_class parent ON parent.oid=k.conrelid JOIN pg_catalog.pg_class child ON child.oid=k.confrelid CROSS JOIN LATERAL unnest(k.conkey,k.confkey) WITH ORDINALITY AS keypair(src,dest,pos) JOIN pg_catalog.pg_attribute a ON a.attrelid=parent.oid AND a.attnum=keypair.src JOIN pg_catalog.pg_attribute b ON b.attrelid=child.oid AND b.attnum=keypair.dest WHERE k.contype='f' AND parent.relnamespace=quote_ident(current_schema())::regnamespace ORDER BY parent.relname,k.conname,keypair.pos";
    if(eq(d,"sqlserver"))return "SELECT OBJECT_NAME(f.parent_object_id) AS tbl,f.name AS fk,COL_NAME(k.parent_object_id,k.parent_column_id) AS col, OBJECT_NAME(f.referenced_object_id) AS target_table,COL_NAME(k.referenced_object_id,k.referenced_column_id) AS target_column, CASE WHEN OBJECT_SCHEMA_NAME(f.referenced_object_id)=SCHEMA_NAME() THEN 1 ELSE 0 END AS same_schema, f.update_referential_action_desc AS update_rule,f.delete_referential_action_desc AS delete_rule FROM sys.foreign_keys f JOIN sys.foreign_key_columns k ON k.constraint_object_id=f.object_id WHERE OBJECT_SCHEMA_NAME(f.parent_object_id)=SCHEMA_NAME() AND f.is_disabled=0 ORDER BY f.parent_object_id,f.object_id,k.constraint_column_id";
    if(eq(d,"oracle"))return "SELECT c.table_name AS tbl,c.constraint_name AS fk,k.column_name AS col,c.delete_rule,'NO ACTION' AS update_rule, p.table_name AS target_table,p.column_name AS target_column,CASE WHEN c.r_owner=USER THEN 1 ELSE 0 END AS same_schema FROM user_constraints c JOIN user_cons_columns k ON k.constraint_name=c.constraint_name JOIN all_cons_columns p ON p.owner=c.r_owner AND p.constraint_name=c.r_constraint_name AND p.position=k.position WHERE c.constraint_type='R' AND c.status='ENABLED' AND c.validated='VALIDATED' ORDER BY c.table_name,c.constraint_name,k.position";
    fail(422,"source-driver");
}
static inline const char *qTriggers(const char *d){
    if(eq(d,"mysql"))return "SHOW TRIGGERS";
    if(eq(d,"postgresql"))return "SELECT event_object_table AS tbl,trigger_name,event_manipulation AS event_name,action_timing AS timing_name FROM information_schema.triggers WHERE event_object_schema=current_schema() ORDER BY event_object_table,action_timing,event_manipulation,action_order,trigger_name";
    if(eq(d,"sqlserver"))return "SELECT OBJECT_NAME(t.parent_id) AS tbl,t.name AS trigger_name,e.type_desc AS event_name, CASE WHEN t.is_instead_of_trigger=1 THEN 'INSTEAD OF' ELSE 'AFTER' END AS timing_name FROM sys.triggers t JOIN sys.trigger_events e ON e.object_id=t.object_id WHERE t.parent_class=1 AND OBJECT_SCHEMA_NAME(t.parent_id)=SCHEMA_NAME() AND t.is_disabled=0 ORDER BY t.parent_id,e.type_desc,e.is_first DESC,e.is_last,t.name";
    if(eq(d,"oracle"))return "SELECT table_name AS tbl,trigger_name,trigger_type AS timing_name,triggering_event AS event_name FROM user_triggers WHERE base_object_type='TABLE' AND status='ENABLED' AND table_owner=USER ORDER BY table_name,trigger_name";
    fail(422,"source-driver");
}
static inline const char *qColumns(const char *d){
    if(eq(d,"oracle"))return "SELECT table_name AS tbl,column_name AS name,data_type AS declaration,char_length AS \"length\", data_precision AS prec,data_scale AS scale,nullable AS nullable,data_default AS defaultvalue, virtual_column AS generated,identity_column AS autoincrement FROM user_tab_columns ORDER BY table_name,column_id";
    if(eq(d,"postgresql"))return "SELECT table_name AS tbl,column_name AS name,udt_name AS declaration,character_maximum_length AS length, numeric_precision AS prec,numeric_scale AS scale,datetime_precision AS fraction,is_nullable AS nullable,column_default AS defaultvalue, is_generated='ALWAYS' AS generated,is_identity='YES' OR column_default LIKE 'nextval(%' AS autoincrement FROM information_schema.columns WHERE table_schema=current_schema() ORDER BY table_name,ordinal_position";
    if(eq(d,"sqlserver"))return "SELECT TABLE_NAME AS tbl,COLUMN_NAME AS name,DATA_TYPE AS declaration,CHARACTER_MAXIMUM_LENGTH AS length, NUMERIC_PRECISION AS prec,NUMERIC_SCALE AS scale,DATETIME_PRECISION AS fraction,IS_NULLABLE AS nullable,COLUMN_DEFAULT AS defaultvalue, COLUMNPROPERTY(OBJECT_ID(QUOTENAME(TABLE_SCHEMA)+'.'+QUOTENAME(TABLE_NAME)),COLUMN_NAME,'IsIdentity') AS autoincrement FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA=SCHEMA_NAME() ORDER BY TABLE_NAME,ORDINAL_POSITION";
    fail(422,"source-driver");
}
static inline const char *qIndexes(const char *d){
    if(eq(d,"oracle"))return "SELECT i.table_name AS tbl,i.index_name AS name,i.column_name AS col,x.uniqueness AS is_unique FROM user_ind_columns i JOIN user_indexes x ON i.index_name=x.index_name ORDER BY i.table_name,i.index_name,i.column_position";
    if(eq(d,"sqlserver"))return "SELECT OBJECT_NAME(i.object_id) AS tbl,i.name AS name,COL_NAME(i.object_id,k.column_id) AS col,i.is_unique,i.has_filter AS partial FROM sys.indexes i JOIN sys.index_columns k ON i.object_id=k.object_id AND i.index_id=k.index_id WHERE OBJECT_SCHEMA_NAME(i.object_id)=SCHEMA_NAME() AND k.key_ordinal>0 ORDER BY i.object_id,i.name,k.key_ordinal";
    if(eq(d,"postgresql"))return "SELECT t.relname AS tbl,idx.relname AS name,a.attname AS col,i.indisunique AS is_unique,i.indpred IS NOT NULL AS partial FROM pg_index i JOIN pg_class t ON t.oid=i.indrelid JOIN pg_class idx ON idx.oid=i.indexrelid CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum,pos) LEFT JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=k.attnum WHERE t.relnamespace=current_schema()::regnamespace AND k.pos<=i.indnkeyatts ORDER BY t.relname,idx.relname,k.pos";
    fail(422,"source-driver");
}
