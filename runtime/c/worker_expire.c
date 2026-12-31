#include "worker.h"

static bool beyond(J durable,J pos){
    const char *now=V(durable,"binlog_file"),*then=V(pos,"file");
    if(eq(now,then))return num(get(durable,"binlog_pos"))>num(get(pos,"pos"));
    const char *a=strrchr(now,'.'),*b=strrchr(then,'.');
    return a&&b&&a-now==b-then&&!strncmp(now,then,a-now)&&
        apiPattern("^[0-9]+$",a+1)&&apiPattern("^[0-9]+$",b+1)&&strtoull(a+1,NULL,10)>strtoull(b+1,NULL,10);
}

static void remove_delivery(J row){
    execute(sql,"DELETE FROM ixl_delivery_attempts WHERE delivery_id=?",get(row,"delivery_id"));
    execute(sql,"DELETE FROM ixl_deliveries WHERE delivery_id=?",get(row,"delivery_id"));
}

static void captures(J days){
    J offset=one(sql,"SELECT binlog_file,binlog_pos FROM ixl_cdc_offsets WHERE slot=1 AND blocked=FALSE");
    if(!offset)return;
    J list=rows(sql,"SELECT o.event_id,o.cdc_position FROM ixl_outbox o "
        "WHERE o.planned_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) "
        "AND NOT EXISTS (SELECT 1 FROM ixl_deliveries d WHERE d.event_id=o.event_id "
        "AND (d.status NOT IN ('accepted','published','abandoned') OR d.updated_at>=DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY))) "
        "ORDER BY o.planned_at LIMIT 100 FOR UPDATE SKIP LOCKED",days,days);
    each(list,i){
        J row=at(list,i);
        if(!beyond(offset,w_decode(row,"cdc_position")))continue;
        J jobs=rows(sql,"SELECT delivery_id,status,updated_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) AS expired "
            "FROM ixl_deliveries WHERE event_id=? FOR UPDATE",days,get(row,"event_id"));
        bool settled=true;
        each(jobs,j){
            J job=at(jobs,j);
            if(!B(job,"expired")||!apiIn(V(job,"status"),"accepted published abandoned")){settled=false;break;}
        }
        if(!settled)continue;
        each(jobs,j)remove_delivery(at(jobs,j));
        execute(sql,"DELETE FROM ixl_outbox WHERE event_id=?",get(row,"event_id"));
    }
}

void w_expire(void){
    J settings=w_settings(),days=get(settings,"replay_days");
    J dedup=integer(W_MAX(90,W_MAX(num(days),I(settings,"dedup_days"))));
    execute(sql,"DELETE FROM ixl_webhook_nonces WHERE expires_at<UTC_TIMESTAMP(6) LIMIT 500");
    execute(sql,"DELETE FROM ixl_ip_limits WHERE minute_id < UNIX_TIMESTAMP() DIV 60 - 1 LIMIT 5000");
    execute(sql,"DELETE FROM ixl_sessions WHERE expires_at<UTC_TIMESTAMP(6) LIMIT 500");
    execute(sql,"DELETE FROM ixl_audit WHERE created_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) LIMIT 500",get(settings,"audit_days"));
    if(!running()||!S(health(),"cdc","running"))return;
    begin(sql);
    captures(days);
    commit(sql);
    begin(sql);
    J jobs=rows(sql,"SELECT delivery_id FROM ixl_deliveries WHERE request_id IS NOT NULL AND status IN ('accepted','abandoned') "
        "AND updated_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) LIMIT 200 FOR UPDATE SKIP LOCKED",days);
    each(jobs,i)remove_delivery(at(jobs,i));
    commit(sql);
    execute(sql,"DELETE FROM ixl_export_items WHERE created_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) "
        "AND EXISTS (SELECT 1 FROM ixl_exports x WHERE x.batch_id=ixl_export_items.batch_id AND x.status='completed') "
        "AND NOT EXISTS (SELECT 1 FROM ixl_outbox o WHERE o.batch_id=ixl_export_items.batch_id) LIMIT 500",days);
    execute(sql,"DELETE FROM ixl_exports WHERE created_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) AND status='completed' "
        "AND NOT EXISTS (SELECT 1 FROM ixl_export_items i WHERE i.batch_id=ixl_exports.batch_id) "
        "AND NOT EXISTS (SELECT 1 FROM ixl_outbox o WHERE o.batch_id=ixl_exports.batch_id) LIMIT 500",dedup);
    execute(sql,"DELETE FROM ixl_inbox WHERE updated_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) "
        "AND status IN ('applied','conflict','rejected') "
        "AND NOT EXISTS (SELECT 1 FROM ixl_deliveries d WHERE d.request_id=ixl_inbox.request_id) "
        "AND NOT EXISTS (SELECT 1 FROM ixl_exports x WHERE x.request_id=ixl_inbox.request_id) LIMIT 500",dedup);
    execute(sql,"DELETE FROM ixl_causality WHERE applied_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) "
        "AND NOT EXISTS (SELECT 1 FROM ixl_outbox o WHERE o.scope_id=ixl_causality.scope_id AND o.root_event_id=ixl_causality.root_event_id) "
        "AND NOT EXISTS (SELECT 1 FROM ixl_inbox i WHERE i.request_id=ixl_causality.request_id) LIMIT 500",dedup);
}
