package main

import (
	"context"
	"database/sql"
	"strings"
)

func (s *Server) expireLegacy(ctx context.Context,replay,dedup int) error {
	for _,rule:=range []struct{
		table,keys,stamp,joins,condition string
		days int
	}{
		{"ixl_export_items","batch_id,object_key,local_key","created_at",
			" JOIN ixl_exports x ON x.batch_id=t.batch_id LEFT JOIN ixl_outbox o ON o.batch_id=t.batch_id",
			"x.status='completed' AND o.event_id IS NULL",replay},
		{"ixl_exports","batch_id","created_at",
			" LEFT JOIN ixl_export_items i ON i.batch_id=t.batch_id LEFT JOIN ixl_outbox o ON o.batch_id=t.batch_id",
			"t.status='completed' AND i.batch_id IS NULL AND o.event_id IS NULL",dedup},
		{"ixl_inbox","request_id","updated_at",
			" LEFT JOIN ixl_deliveries d ON d.request_id=t.request_id LEFT JOIN ixl_exports x ON x.request_id=t.request_id",
			"t.status IN ('applied','conflict','rejected') AND d.delivery_id IS NULL AND x.batch_id IS NULL",dedup},
		{"ixl_causality","scope_id,root_event_id,object_key,logical_identity","applied_at",
			" LEFT JOIN ixl_outbox o ON o.scope_id=t.scope_id AND o.root_event_id=t.root_event_id LEFT JOIN ixl_inbox i ON i.request_id=t.request_id",
			"o.event_id IS NULL AND i.request_id IS NULL",dedup},
	}{
		keys:=strings.Split(rule.keys,",")
		query:="SELECT t."+strings.Join(keys,",t.")+" FROM "+rule.table+" t"+rule.joins+
			" WHERE t."+rule.stamp+"<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) AND "+rule.condition+" LIMIT 500 FOR UPDATE"
		remove:="DELETE FROM "+rule.table+" WHERE "+strings.Join(keys,"=? AND ")+"=?"
		err:=transaction(s.SQL,func(tx *sql.Tx)error{
			records,err:=rows(tx,query,rule.days)
			if err!=nil{return err}
			for _,record:=range records {
				if ctx.Err()!=nil{return ctx.Err()}
				if !s.running(){return fault(503,"paused")}
				args:=make([]any,len(keys))
				for i,key:=range keys {args[i]=record[key]}
				if err:=exec(tx,remove,args...);err!=nil{return err}
			}
			return nil
		})
		if err!=nil{return err}
	}
	return nil
}
