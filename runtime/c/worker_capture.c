#include "worker.h"
#include <poll.h>

J worker_point(int init){
    J point=one(sql,"SELECT * FROM ixl_cdc_offsets WHERE slot=1");
    if(mysql_legacy(sql)){
        const char *id=mysql_identity(config);
        if(!point){
            w_require(init,409,"reconciliation-required");
            execute(sql,"INSERT INTO ixl_cdc_offsets(slot,source_uuid,binlog_file,binlog_pos) VALUES(1,?,'outbox',4)",txt(id));
            point=one(sql,"SELECT * FROM ixl_cdc_offsets WHERE slot=1");
        }
        w_require(S(point,"source_uuid",id)&&S(point,"binlog_file","outbox"),409,"source-changed");
        return point;
    }
    DB *reader=connect_db(config,get(config,"cdc"));
    J source=one(reader,"SELECT @@server_uuid AS uuid");
    if(!point){
        w_require(init,409,"reconciliation-required");
        J cursor=one(reader,mysql_status(config));
        w_require(cursor,409,"binlog-disabled");
        w_require(!one(sql,"SELECT event_id FROM ixl_outbox LIMIT 1"),409,"unreconciled-outbox");
        execute(sql,"INSERT INTO ixl_cdc_offsets(slot,source_uuid,binlog_file,binlog_pos) VALUES(1,?,?,?)",
                get(source,"uuid"),get(cursor,"File"),get(cursor,"Position"));
        return one(sql,"SELECT * FROM ixl_cdc_offsets WHERE slot=1");
    }
    w_require(S(point,"source_uuid",V(source,"uuid")),409,"source-changed");
    J logs=rows(reader,"SHOW BINARY LOGS");
    each(logs,i){
        J entry=at(logs,i);
        if(S(entry,"Log_name",V(point,"binlog_file"))&&num(get(entry,"File_size"))>=num(get(point,"binlog_pos")))return point;
    }
    fail(409,"binlog-missing");
}

void w_checkpoint(Channel *channel,J message){
    J file=get(message,"file"),pos=get(message,"pos");
    require(*str(file)&&num(pos)>=4,"invalid-position");
    begin(sql);
    if(*V(message,"ddl"))execute(sql,"INSERT INTO ixl_cdc_history(binlog_file,binlog_pos,ddl) VALUES(?,?,?)",
        file,pos,get(message,"ddl"));
    execute(sql,"UPDATE ixl_cdc_offsets SET binlog_file=?,binlog_pos=? WHERE slot=1 AND blocked=FALSE",file,pos);
    commit(sql);
    int64_t lag=(time(NULL)-num(get(message,"timestamp")))*1000;
    update(O("cdc",txt("running"),"cdc_lag_ms",integer(W_MAX(0,lag))));
    w_send(channel,O("ok",boolean(true)));
}

static void capture_outbox(void){
    update(O("cdc",txt("running"),"cdc_lag_ms",integer(0)));
    while(!stopping&&running()){
        void *start=mark();
        J events=rows(sql,"SELECT event_id,outbox_order FROM ixl_outbox WHERE planned_at IS NULL ORDER BY outbox_order LIMIT 100");
        each(events,i){
            if(stopping||!running())break;
            void *item=mark();
            J event=at(events,i);
            w_plan(NULL,O("id",get(event,"event_id"),"file",txt("outbox"),"pos",integer(4),"row",get(event,"outbox_order")));
            release(item);
        }
        if(!len(events))wake_wait(WAKE_OUTBOX,30000,-1);
        release(start);
    }
    update(O("cdc",txt("stopped")));
}

void w_capture(void){
    J point=worker_point(1);
    w_require(!B(point,"blocked"),409,"reconciliation-required");
    if(mysql_legacy(sql)){capture_outbox();return;}
    J cfg=apiSelect(config,"host port mysqlSocket database serverId");
    put(cfg,"mode",txt("capture"));
    put(cfg,"user",get(get(config,"cdc"),"user"));
    put(cfg,"password",get(get(config,"cdc"),"password"));
    if(!has(cfg,"mysqlSocket"))put(cfg,"ca",txt(V(config,"mysqlCa")));
    put(cfg,"file",get(point,"binlog_file"));
    put(cfg,"pos",integer(num(get(point,"binlog_pos"))));
    Channel *pipe=w_open(cfg);
    update(O("cdc",txt("running"),"cdc_lag_ms",integer(0)));
    struct pollfd fd={.fd=fileno(pipe->output),.events=POLLIN};
    void *point_marker=mark();
    while(!stopping&&running()){
        int ready=poll(&fd,1,1000);
        if(ready<0&&stopping)break;
        w_require(ready>=0,503,"capture-interrupted");
        if(ready){
            J cmd=w_read(pipe,NULL);
            if(S(cmd,"type","event"))w_plan(pipe,cmd);
            else if(S(cmd,"type","checkpoint"))w_checkpoint(pipe,cmd);
            else fail(503,"connector-protocol");
        }
        release(point_marker);
    }
    update(O("cdc",txt("stopped")));
}
