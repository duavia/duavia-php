#include "worker.h"

static bool affected(DB *db,J model,J keys){
    bool changed=false;
    apiEachObject(keys,id,pair){
        (void)id;
        w_require(running(),503,"paused");
        void *point=mark();
        const char *scope=str(at(pair,0)),*local=str(at(pair,1));
        J next=source_record(db,model,scope,local);
        w_require(!next||S(next,"id",local),409,"source-identity");
        J old=w_previous(sql,V(model,"key"),scope,local);
        if(!json_object_equal(old,next)){
            w_change(sql,model,scope,old,next,NULL,NULL,NULL);
            changed=true;
        }
        release(point);
    }
    return changed;
}

static bool synchronize(J cfg,J state,bool *deferred){
    J items=rows(sql,"SELECT definition FROM ixl_objects WHERE status='active' ORDER BY object_key");
    J models=arr();
    each(items,i){
        J model=w_decode(at(items,i),"definition");
        require(apiMap(model)&&valid_key(V(model,"key")),"source-definition");
        push(models,model);
    }
    if(!len(models)&&!state)return false;
    DB *db=source_db(cfg);
    Changes changes={obj(),obj(),obj(),obj()};
    J tracked=w_decode(state,"tracked"),ready=arr();
    const char *position=state?w_consume_cdc(db,models,state,&changes):"";
    bool changed=false;
    each(models,i){
        w_require(running(),503,"paused");
        J model=at(models,i);
        const char *key=V(model,"key");
        bool full=has(changes.refresh,key)||!contains(tracked,key);
        if(full||has(changes.keys,key)){
            J current=one(sql,"SELECT definition FROM ixl_objects WHERE object_key=? AND status='active' "
                "FOR UPDATE SKIP LOCKED",txt(key));
            if(!current||!json_object_equal(w_decode(current,"definition"),model)){*deferred=true;continue;}
            J pending=one(sql,"SELECT request_id FROM ixl_inbox WHERE object_key=? AND "
                "(status='processing' OR (status='pending' AND attempt_no>0)) LIMIT 1",txt(key));
            if(pending){*deferred=true;continue;}
            void *point=mark();
            if(full?w_compare(db,model):affected(db,model,get(changes.keys,key)))changed=true;
            release(point);
        }
        push(ready,txt(key));
    }
    if(state){
        if(!json_object_equal(ready,tracked)||get(state,"problem"))changed=true;
        execute(sql,"UPDATE ixl_source_cdc SET position_token=?,tracked=?,problem=NULL WHERE slot=1",txt(position),txt(json(ready)));
    }
    return changed;
}

bool w_sync_once(J cfg){
    begin(sql);
    J state=apiIn(V(cfg,"driver"),"sqlserver oracle postgresql")?
        one(sql,"SELECT * FROM ixl_source_cdc WHERE slot=1 FOR UPDATE"):NULL;
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        rollback(sql);
        if(state&&!eq(error_code,"paused")&&!S(state,"problem",error_code)){
            execute(sql,"UPDATE ixl_source_cdc SET problem=? WHERE slot=1 AND configuration_id=?",
                txt(fmt("%.96s",error_code)),get(state,"configuration_id"));
            publish("");
        }
        if(!state)fail(error_status,error_code);
        return false;
    }
    if(state)require(S(state,"driver",V(cfg,"driver")),"cdc-source");
    bool deferred=false,changed=synchronize(cfg,state,&deferred);
    commit(sql);
    handler=old;
    if(changed)publish("");
    return !deferred;
}

void w_sync(void){
    J cfg=get(config,"source");
    if(!cfg)return;
    if(w_watches_log(cfg))w_follow_log(cfg);
    else w_sync_once(cfg);
}
