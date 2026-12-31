#include "admin.h"
#include "worker.h"
#include <curl/curl.h>
#include <strings.h>

static void add_count(J run,const char *name,int64_t delta){
    put(run,name,integer(num(get(run,name))+delta));
}

static void stage_row(J run,J visible,J row){
    require(apiMap(row)&&apiID(get(row,"id"),160),"invalid-id");
    J projected=obj();
    each(visible,i){
        const char *name=str(at(visible,i));
        if(!has(row,name))continue;
        J value=get(row,name);
        require(!apiArray(value)&&!apiMap(value),"partner-response");
        put(projected,name,value);
    }
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        if(eq(error_code,"constraint"))fail(422,"partner-duplicate");
        fail(error_status,error_code);
    }
    execute(sql,"INSERT INTO ixl_reconciliation_rows(run_id,external_id,payload,reason) VALUES(?,?,?,'localMissing')",
        get(run,"run_id"),get(row,"id"),txt(seal(json(projected))));
    handler=old;
}

J adm_partner_page(J run,J access,J cursor){
    J cfg=adm_settings(),auth=worker_secret(run,"outbound");
    if(!auth)fail(403,"outbound-credential");
    const char *url=fmt("%s%s?limit=100",val(access,"base"),val(run,"path"));
    if(cursor){
        char *encoded=curl_easy_escape(NULL,str(cursor),0);
        require(encoded!=NULL,"partner-cursor");
        defer(curl_free,encoded);
        url=fmt("%s&cursor=%s",url,encoded);
    }
    J headers=O("Accept",txt("application/json"),"Accept-Encoding",txt("identity"),
        "Authorization",txt(fmt("Bearer %s",val(auth,"value"))),"IXL-Correlation-Id",get(run,"run_id"));
    J reply=w_fetch(NULL,"GET",url,headers,NULL,0,4*1024*1024,I(cfg,"connect_seconds"),I(cfg,"timeout_seconds"),0);
    if(I(reply,"status")!=200)fail(502,fmt("http-%d",I(reply,"status")));
    const char *media=val(get(reply,"headers"),"content-type");
    media+=strspn(media," \t");
    require(!strncasecmp(media,"application/json",16)&&adm_match(media+16,"[ \t]*(;.*)?"),"partner-response");
    J raw=get(reply,"body"),data=apiJSON(str(raw),len(raw)),items=get(data,"items"),next=get(data,"next_cursor");
    require(apiArray(items)&&len(items)<=100&&has(data,"next_cursor"),"partner-response");
    if(next)require(len(items)&&apiID(next,8192)&&!eq(str(next),str(cursor)),"partner-cursor");
    each(items,i){
        void *point=mark();
        stage_row(run,get(access,"fields"),at(items,i));
        release(point);
    }
    add_count(run,"partner_count",(int64_t)len(items));
    return next;
}

static void compare_record(J run,J visible,J row){
    J id=get(run,"run_id"),alias=get(row,"id");
    require(apiID(alias,160),"invalid-id");
    J found=one(sql,"SELECT payload FROM ixl_reconciliation_rows WHERE run_id=? AND external_id=?",id,alias);
    if(!found){
        execute(sql,"INSERT INTO ixl_reconciliation_rows(run_id,external_id,reason) VALUES(?,?,'partnerMissing')",id,alias);
        return;
    }
    J remote=decode(unseal(val(found,"payload"))),changes=arr();
    each(visible,i){
        const char *name=str(at(visible,i));
        if(!has(row,name)||!has(remote,name)||!json_object_equal(get(row,name),get(remote,name)))push(changes,at(visible,i));
    }
    if(len(changes)){
        add_count(run,"changed_count",1);
        execute(sql,"UPDATE ixl_reconciliation_rows SET payload=NULL,reason='different',changed_fields=? "
            "WHERE run_id=? AND external_id=?",adm_serialized(changes),id,alias);
    }else{
        add_count(run,"equal_count",1);
        execute(sql,"DELETE FROM ixl_reconciliation_rows WHERE run_id=? AND external_id=?",id,alias);
    }
}

void adm_compare_step(J run){
    J id=get(run,"run_id"),scope=get(run,"scope_id"),conn=get(run,"connection_id"),key=get(run,"object_key");
    J access=adm_contract(scope,conn,key);
    require(eq(val(run,"contract"),val(access,"contract")),"reconciliation-changed");
    J cursor=NULL,next=NULL;
    if(get(run,"cursor_data")){
        cursor=decode(unseal(val(run,"cursor_data")));
        require(cursor!=NULL,"partner-cursor");
    }
    if(apiIs(run,"status","partner")){
        next=adm_partner_page(run,access,cursor);
        if(!next)put(run,"status",txt("local"));
    }else{
        J batch=apiScan(sql,str(scope),str(conn),str(key),get(access,"definition"),get(access,"fields"),NULL,NULL,cursor,100);
        J items=get(batch,"items");
        each(items,i){
            void *point=mark();
            compare_record(run,get(access,"fields"),at(items,i));
            release(point);
        }
        add_count(run,"local_count",(int64_t)len(items));
        next=get(batch,"next");
        if(!next){
            put(run,"status",txt("completed"));
            execute(sql,"UPDATE ixl_reconciliation_rows SET payload=NULL WHERE run_id=? AND payload IS NOT NULL",id);
        }
    }
    adm_affected(execute(sql,"UPDATE ixl_reconciliations SET status=?,cursor_data=?,revision=revision+1,"
        "partner_count=?,local_count=?,equal_count=?,changed_count=? WHERE run_id=? AND revision=?",
        get(run,"status"),next?txt(seal(json(next))):NULL,get(run,"partner_count"),get(run,"local_count"),
        get(run,"equal_count"),get(run,"changed_count"),id,get(run,"revision")));
}

void reconciliation(void){
    if(apiIs(health(),"disk","critical"))return;
    J task=one(sql,"SELECT run_id FROM ixl_reconciliations WHERE status IN ('partner','local') ORDER BY updated_at,run_id LIMIT 1");
    if(!task)return;
    begin(sql);
    J run=one(sql,"SELECT * FROM ixl_reconciliations WHERE run_id=? AND status IN ('partner','local') "
        "FOR UPDATE SKIP LOCKED",get(task,"run_id"));
    if(!run){commit(sql);return;}
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        J issue=txt(fmt("%.96s",error_code));
        rollback(sql);
        begin(sql);
        if(execute(sql,"UPDATE ixl_reconciliations SET status='failed',issue=?,cursor_data=NULL WHERE run_id=? AND revision=?",
            issue,get(run,"run_id"),get(run,"revision")))
            execute(sql,"DELETE FROM ixl_reconciliation_rows WHERE run_id=?",get(run,"run_id"));
    }else adm_compare_step(run);
    commit(sql);
    handler=old;
    publish(val(run,"scope_id"));
}
