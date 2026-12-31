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
        "LEFT JOIN ixl_deliveries d ON d.event_id=o.event_id AND (d.status NOT IN ('accepted','published','abandoned') "
        "OR d.updated_at>=DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY)) "
        "WHERE d.delivery_id IS NULL AND o.planned_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) "
        "ORDER BY o.planned_at LIMIT 100 FOR UPDATE SKIP LOCKED",days,days);
    each(list,i){
        J row=at(list,i);
        if(!mysql_legacy(sql)&&!beyond(offset,w_decode(row,"cdc_position")))continue;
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

static void expired_records(J replay,J dedup){
    const char *policies[][3]={
        {"i.batch_id,i.object_key,i.local_key FROM ixl_export_items i JOIN ixl_exports x ON x.batch_id=i.batch_id "
         "LEFT JOIN ixl_outbox o ON o.batch_id=i.batch_id WHERE x.status='completed' AND o.event_id IS NULL AND i.created_at",
         "ixl_export_items WHERE batch_id=? AND object_key=? AND local_key=?","batch_id object_key local_key"},
        {"x.batch_id FROM ixl_exports x LEFT JOIN ixl_export_items i ON i.batch_id=x.batch_id "
         "LEFT JOIN ixl_outbox o ON o.batch_id=x.batch_id WHERE i.batch_id IS NULL AND o.event_id IS NULL AND x.status='completed' AND x.created_at",
         "ixl_exports WHERE batch_id=?","batch_id"},
        {"i.request_id FROM ixl_inbox i LEFT JOIN ixl_deliveries d ON d.request_id=i.request_id LEFT JOIN ixl_exports x ON x.request_id=i.request_id "
         "WHERE d.delivery_id IS NULL AND x.batch_id IS NULL AND i.status IN ('applied','conflict','rejected') AND i.updated_at",
         "ixl_inbox WHERE request_id=?","request_id"},
        {"c.scope_id,c.root_event_id,c.object_key,c.logical_identity FROM ixl_causality c "
         "LEFT JOIN ixl_outbox o ON o.scope_id=c.scope_id AND o.root_event_id=c.root_event_id LEFT JOIN ixl_inbox i ON i.request_id=c.request_id "
         "WHERE o.event_id IS NULL AND i.request_id IS NULL AND c.applied_at",
         "ixl_causality WHERE scope_id=? AND root_event_id=? AND object_key=? AND logical_identity=?","scope_id root_event_id object_key logical_identity"}
    };
    for(size_t n=0;n<sizeof policies/sizeof *policies;n++){
        void *start=mark();
        const char **rule=policies[n];
        J fields=apiWords(rule[2]);
        begin(sql);
        J page=rows(sql,fmt("SELECT %s<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) LIMIT 500 FOR UPDATE",rule[0]),n?dedup:replay);
        each(page,i){
            J args=arr();
            each(fields,k)push(args,get(at(page,i),str(at(fields,k))));
            exec_args(sql,fmt("DELETE FROM %s",rule[1]),args);
        }
        commit(sql);
        release(start);
    }
}

void w_expire(void){
    J settings=w_settings(),days=get(settings,"replay_days");
    J dedup=integer(W_MAX(90,W_MAX(num(days),I(settings,"dedup_days"))));
    execute(sql,"DELETE FROM ixl_webhook_nonces WHERE expires_at<UTC_TIMESTAMP(6) LIMIT 500");
    execute(sql,"DELETE FROM ixl_ip_limits WHERE minute_id < FLOOR(UNIX_TIMESTAMP()/60) - 1 LIMIT 5000");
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
    expired_records(days,dedup);
}
