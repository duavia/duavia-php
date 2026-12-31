package main

import (
	"context"
	"slices"
)

func (s *Server) outboxPoint(point M,init bool) (M,error) {
	origin:=mysqlOrigin(s.Config)
	if point==nil {
		if !init {return nil,fault(409,"reconciliation-required")}
		err:=exec(s.SQL,"INSERT INTO ixl_cdc_offsets(slot,source_uuid,binlog_file,binlog_pos) VALUES(1,?,'outbox',4)",origin)
		if err!=nil{return nil,err}
		return one(s.SQL,"SELECT * FROM ixl_cdc_offsets WHERE slot=1")
	}
	if point["source_uuid"]!=origin || point["binlog_file"]!="outbox" {
		return nil,fault(409,"source-changed")
	}
	return point,nil
}

func (s *Server) captureOutbox(ctx context.Context) error {
	point,err:=s.workerPoint(true)
	if err!=nil {
		if _,ok:=err.(*Fault); !ok {return err}
	}
	if err!=nil || yes(point["blocked"]) {
		if e:=s.save("reconcile","1");e!=nil{return e}
		s.update(M{"cdc":"reconciliation_required"})
		if err!=nil{return err}
		return fault(409,"reconciliation-required")
	}
	for ctx.Err()==nil && s.running() {
		pending,err:=rows(s.SQL,"SELECT event_id FROM ixl_outbox WHERE planned_at IS NULL ORDER BY outbox_order LIMIT 200")
		if err!=nil{return err}
		scopes:=map[string]bool{}
		for _,row:=range pending {
			if ctx.Err()!=nil || !s.running(){return ctx.Err()}
			scope,err:=s.workerPlan(nil,M{"id":row["event_id"]})
			if err!=nil{return err}
			if scope!="" {scopes[scope]=true}
		}
		for scope:=range scopes {s.publish(scope)}
		s.update(M{"cdc":"running","cdc_lag_ms":0})
		if len(pending)<200 {return nil}
	}
	return ctx.Err()
}

func (s *Server) planOutbox(tx *workerTx,event,def,data M,list []M,targets map[string]M) error {
	for _,acl:=range list {
		if !s.running(){return fault(503,"paused")}
		id:=str(acl["id"])
		if id==event["origin_connection_id"] || event["destination_id"]!=nil && id!=event["destination_id"] {
			continue
		}
		fields:=workerAllowed(event,def,acl)
		if !slices.Contains(fields,"id"){continue}
		if err:=workerEnqueue(tx,event,def,data,obj(targets[id]["route"]),fields);err!=nil{return err}
	}
	pos:=M{"file":"outbox","pos":4,"row":num(event["outbox_order"])}
	return workerOne(tx,"UPDATE ixl_outbox SET planned_at=UTC_TIMESTAMP(6),cdc_position=? WHERE event_id=? AND planned_at IS NULL",
		jsonText(pos),event["event_id"])
}

func outboxEffect(db DB,scope,key,local,root,operation,payload string) error {
	prior,err:=one(db,"SELECT request_id FROM ixl_causality WHERE scope_id=? AND root_event_id=? AND object_key=? AND logical_identity=MD5(?) FOR UPDATE",scope,root,key,local)
	if err!=nil{return err}
	if prior!=nil {
		err=exec(db,"UPDATE ixl_causality SET effect=? WHERE scope_id=? AND root_event_id=? AND object_key=? AND logical_identity=MD5(?)",
			payload,scope,root,key,local)
	} else {
		err=exec(db,"INSERT INTO ixl_causality(scope_id,root_event_id,object_key,logical_identity,operation,effect) VALUES(?,?,?,MD5(?),?,?)",
			scope,root,key,local,operation,payload)
	}
	if err!=nil || operation!="delete" {return err}
	return exec(db,"UPDATE ixl_identity_map SET status='deleted' WHERE scope_id=? AND object_key=? AND local_key=?",scope,key,local)
}
