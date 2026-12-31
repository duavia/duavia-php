#include "worker.h"

J w_previous(DB *db,const char *key,const char *scope,const char *local){
    J row=one(db,"SELECT data FROM ixl_source_rows WHERE object_key=? AND scope_id=? AND local_key=? FOR UPDATE",
        txt(key),txt(scope),txt(local));
    if(!row)return NULL;
    J data=w_decode(row,"data");
    w_require(apiMap(data),409,"source-row");
    return data;
}

void w_change(DB *db,J def,const char *scope,J old,J next,J origin,J root_id,J correlation){
    if(json_object_equal(old,next))return;
    J record=next?next:old;
    const char *op=next?(old?"update":"create"):"delete";
    J key=get(def,"key"),local=get(record,"id"),data=txt(json(record)),expected=NULL;
    require(*str(key)&&*str(local),"source-key");
    if(old){
        J fields=obj(),ops=apiWords("update delete");
        each(ops,i){
            J rule=apiOps(def,str(at(ops,i)));
            J names=apiUnion(get(rule,"expected"),get(rule,"expectedOnChange"));
            each(names,k){
                const char *name=str(at(names,k));
                put(fields,name,get(old,name));
            }
        }
        if(len(fields))expected=txt(json(fields));
    }
    if(next){
        execute(db,"INSERT INTO ixl_source_rows(object_key,scope_id,local_key,data) VALUES(?,?,?,?) "
            "AS incoming ON DUPLICATE KEY UPDATE data=incoming.data",key,txt(scope),local,data);
    }else execute(db,"DELETE FROM ixl_source_rows WHERE object_key=? AND scope_id=? AND local_key=?",key,txt(scope),local);
    execute(db,"INSERT INTO ixl_outbox(event_id,root_event_id,correlation_id,origin_connection_id,"
        "object_key,scope_id,local_key,operation,data,expected) VALUES(?,?,?,?,?,?,?,?,?,?)",
        txt(uuid()),txt(str(root_id)),txt(str(correlation)),origin,key,txt(scope),local,txt(op),data,expected);
}

typedef struct{J model,seen,batch;bool changed;} Scan;

static void flush(Scan *scan){
    if(!len(scan->batch))return;
    w_require(running(),503,"paused");
    void *point=mark();
    J args=A(get(scan->model,"key")),stored=obj();
    char *pairs=alloc(6*len(scan->batch)+1),*p=pairs;
    each(scan->batch,i){
        J item=at(scan->batch,i);
        p+=sprintf(p,"%s(?,?)",i?",":"");
        push(args,get(item,"scope"));
        push(args,get(get(item,"row"),"id"));
    }
    J previous=query_args(sql,fmt("SELECT scope_id,local_key,data FROM ixl_source_rows WHERE object_key=? "
        "AND (scope_id,local_key) IN (%s) FOR UPDATE",pairs),args);
    each(previous,i){
        J item=at(previous,i);
        put(stored,json(A(get(item,"scope_id"),get(item,"local_key"))),w_decode(item,"data"));
    }
    each(scan->batch,i){
        J item=at(scan->batch,i),next=get(item,"row"),old=get(stored,V(item,"pair"));
        if(!json_object_equal(old,next)){
            w_change(sql,scan->model,V(item,"scope"),old,next,NULL,NULL,NULL);
            scan->changed=true;
        }
    }
    json_object_array_del_idx(scan->batch,0,len(scan->batch));
    release(point);
}

static void visit(const char *scope,J data,void *arg){
    Scan *scan=arg;
    const char *pair=json(A(txt(scope),get(data,"id")));
    w_require(!has(scan->seen,pair),409,"duplicate-source-key");
    put(scan->seen,pair,boolean(true));
    push(scan->batch,O("scope",txt(scope),"row",data,"pair",txt(pair)));
    if(len(scan->batch)>=250)flush(scan);
}

bool w_compare(DB *db,J model){
    Scan scan={model,obj(),arr(),false};
    source_records(db,model,visit,&scan);
    flush(&scan);
    J last=O("scope_id",txt(""),"local_key",txt(""));
    for(;;){
        w_require(running(),503,"paused");
        void *point=mark();
        J page=rows(sql,"SELECT scope_id,local_key FROM ixl_source_rows WHERE object_key=? "
            "AND (scope_id,local_key)>(?,?) ORDER BY scope_id,local_key LIMIT 500 FOR UPDATE",
            get(model,"key"),get(last,"scope_id"),get(last,"local_key"));
        each(page,i){
            J item=at(page,i);
            const char *scope=V(item,"scope_id"),*local=V(item,"local_key");
            put(last,"scope_id",get(item,"scope_id"));put(last,"local_key",get(item,"local_key"));
            if(has(scan.seen,json(A(txt(scope),txt(local)))))continue;
            J old=w_previous(sql,V(model,"key"),scope,local);
            w_change(sql,model,scope,old,NULL,NULL,NULL,NULL);
            scan.changed=true;
        }
        bool done=len(page)<500;
        release(point);
        if(done)break;
    }
    return scan.changed;
}
