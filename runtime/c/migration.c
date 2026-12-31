#include "partner.h"
#include "shape.h"
static J costs(DB *db,J links){
    J result=arr();
    each(links,i){
        J link=at(links,i),left=get(link,"left"),names=arr(),conditions=arr();
        each(left,k){
            const char *name=quote(db,str(at(left,k)));
            push(names,txt(name));push(conditions,txt(fmt("%s IS NOT NULL",name)));
        }
        J info=one(db,fmt("SELECT COUNT(*) AS fanout FROM %s WHERE %s GROUP BY %s ORDER BY fanout DESC LIMIT 1",
            quote(db,val(link,"parent")),join_text(conditions," AND "),join_text(names,",")));
        push(result,O("source",get(link,"table"),"fanout",integer(num(get(info,"fanout")))));
    }
    return result;
}
static J steps_for(DB *db,J key,J desired){
    J prior=rows(db,"SELECT object_name,desired_ddl,installed_ddl,status FROM ixl_ddl_steps WHERE object_key=? ORDER BY started_at,step_no",key);
    J journal=obj(),steps=arr();
    each(prior,i)put(journal,val(at(prior,i),"object_name"),at(prior,i));
    J names=adm_sorted(apiUnion(apiKeys(desired),apiKeys(journal)));
    const char *prefix=fmt("ixl_cap_%s_",str(key));
    each(names,i){
        const char *name=str(at(names,i)),*ddl=val(desired,name);
        bool trigger=!strncmp(name,prefix,strlen(prefix));
        if(!trigger&&!eq(name,fmt("ixl_src_%s",str(key)))&&!eq(name,fmt("ixl_evt_%s",str(key))))fail(409,"unmanaged-object");
        const char *kind=trigger?"TRIGGER":"VIEW";
        J step=O("name",txt(name),"kind",txt(kind),"object",key,"ddl",txt(ddl),"statement",txt(ddl));
        J actual=adm_observed(db,kind,name);
        if(actual){
            J state=get(journal,name);
            if(!state||!apiIs(state,"installed_ddl",str(actual)))fail(409,fmt("definition-changed-%s",name));
            if(apiIs(state,"status","applied")&&apiIs(state,"desired_ddl",ddl))continue;
            put(step,"prior",get(state,"desired_ddl"));
            if(trigger||!*ddl){
                J drop=clone(step),statement=txt(fmt("DROP %s %s",kind,quote(db,name)));
                put(drop,"ddl",statement);put(drop,"statement",statement);
                push(steps,drop);
            }
        }
        if(*ddl)push(steps,step);
    }
    return steps;
}
J plan_object(DB *db,J metadata,J def){
    J s=shape_of(def),key=get(s,"key"),source=get(config,"source");
    J prior=one(db,"SELECT definition FROM ixl_objects WHERE object_key=?",key);
    J schema=validate_shape(s,metadata,adm_decoded(prior,"definition"),source);
    J desired=statements(db,s,source!=NULL),steps=steps_for(db,key,desired),ddl=arr();
    each(steps,i)push(ddl,get(at(steps,i),"statement"));
    J cost=source?arr():costs(db,get(s,"links"));
    put(s,"preview",O("ddl",ddl,"cost",cost,"contract",def,"dependencies",get(s,"tables")));
    put(s,"schema",schema);put(s,"steps",steps);put(s,"desired",desired);
    return s;
}
void prepare_object(DB *db,J plan,bool partner){
    J key=get(plan,"key"),steps=get(plan,"steps");
    if(partner)execute(db,"INSERT INTO ixl_objects(object_key,status) VALUES(?,'paused') ON DUPLICATE KEY UPDATE object_key=object_key",key);
    else execute(db,"UPDATE ixl_objects SET status='paused' WHERE object_key=?",key);
    const char *id=uuid();
    each(steps,i)adm_run_step(db,at(steps,i),id,(int)i+1,false);
}
typedef struct {DB *db;J key;} Snapshot;
static void capture_row(const char *scope,J row,void *arg){
    Snapshot *ctx=arg;
    execute(ctx->db,"INSERT INTO ixl_source_rows(object_key,scope_id,local_key,data) VALUES(?,?,?,?)",ctx->key,txt(scope),get(row,"id"),txt(json(row)));
}
void activate_object(DB *db,J plan,bool partner){
    J key=get(plan,"key"),def=get(plan,"def"),source=get(config,"source"),tables=get(plan,"tables");
    if(source){
        DB *store=source_db(source);
        execute(db,"DELETE FROM ixl_source_rows WHERE object_key=?",key);
        Snapshot ctx={db,key};
        source_records(store,def,capture_row,&ctx);
    }
    execute(db,"DELETE FROM ixl_dependencies WHERE object_key=?",key);
    each(tables,i)execute(db,"INSERT INTO ixl_dependencies(object_key,path_key,source_table) VALUES(?,?,?)",key,at(tables,i),at(tables,i));
    const char *guard=partner?" AND draft IS NULL AND definition IS NULL AND status='paused'":"";
    adm_affected(execute(db,fmt("UPDATE ixl_objects SET label=?,definition=?,plan=?,draft=NULL,status='active' WHERE object_key=?%s",guard),
        get(def,"label"),txt(json(def)),txt(json(get(plan,"desired"))),key));
}
