#include "worker.h"

J w_high(DB *db){
    bool oracle=eq(dialect(db),"oracle");
    J row=one(db,oracle?"SELECT DBMS_FLASHBACK.GET_SYSTEM_CHANGE_NUMBER AS scn FROM dual":
        "SELECT CONVERT(varchar(20),sys.fn_cdc_get_max_lsn(),2) AS pos");
    if(oracle){require(num(get(row,"scn"))>0,"cdc-capture");return get(row,"scn");}
    require(apiPattern("^[0-9A-F]{20}$",V(row,"pos"))&&!S(row,"pos","00000000000000000000"),"cdc-capture");
    return get(row,"pos");
}

J cdc_prepare(J cfg,J body,J tables){
    DB *db=source_db(cfg);
    J settings=obj(),position=NULL;
    if(S(cfg,"driver","postgresql")){
        const char *pattern="^[a-z_][a-z0-9_]{0,62}$";
        require(apiPattern(pattern,V(body,"slot"))&&apiPattern(pattern,V(body,"publication")),"cdc-name");
        J row=one(db,"SELECT confirmed_flush_lsn::text AS pos,current_schema() AS ns FROM pg_replication_slots "
            "WHERE slot_name=? AND plugin='pgoutput' AND database=current_database() AND NOT active AND NOT temporary",get(body,"slot"));
        require(*V(row,"pos"),"cdc-slot");
        J publication=rows(db,"SELECT t.tablename AS tbl,to_jsonb(t)->>'rowfilter' AS rule FROM pg_publication_tables t "
            "JOIN pg_publication p ON p.pubname=t.pubname WHERE p.pubname=? AND t.schemaname=current_schema() "
            "AND p.pubinsert AND p.pubupdate AND p.pubdelete AND p.pubtruncate ORDER BY t.tablename",get(body,"publication"));
        J covered=arr();
        each(publication,i)if(!*V(at(publication,i),"rule"))push(covered,get(at(publication,i),"tbl"));
        require(len(covered)&&apiSubset(tables,covered),"cdc-coverage");
        settings=O("slot",get(body,"slot"),"publication",get(body,"publication"),"schema",get(row,"ns"),"tables",covered);
        position=get(row,"pos");
    }else if(S(cfg,"driver","sqlserver")){
        J list=rows(db,"SELECT OBJECT_NAME(source_object_id) AS tbl,capture_instance AS instance "
            "FROM cdc.change_tables WHERE OBJECT_SCHEMA_NAME(source_object_id)=SCHEMA_NAME() "
            "AND start_lsn IS NOT NULL AND (has_drop_pending=0 OR has_drop_pending IS NULL) ORDER BY start_lsn,capture_instance");
        J instances=obj();
        each(list,i)put(instances,V(at(list,i),"tbl"),get(at(list,i),"instance"));
        require(len(instances)&&apiSubset(tables,apiKeys(instances)),"cdc-coverage");
        put(settings,"instances",instances);
        position=w_high(db);
    }else if(S(cfg,"driver","oracle")){
        position=w_high(db);
        each(tables,i)one(db,fmt("SELECT VERSIONS_STARTSCN FROM %s VERSIONS BETWEEN SCN ? AND ? WHERE ROWNUM=1",
            quote(db,str(at(tables,i)))),position,position);
    }else fail(422,"cdc-source");
    return O("settings",settings,"position",txt(str(position)));
}

static void target(Changes *c,const char *table,J model){
    if(!get(c->targets,table))put(c->targets,table,arr());
    push(get(c->targets,table),model);
}

static const char *local_key(J model,J row){
    J spec=get(model,"identity"),names=get(spec,"localKey");
    const char *tenant=V(get(spec,"tenant"),"column"),*text="";
    each(names,i){
        const char *name=str(at(names,i));
        J value=get(row,name);
        if(!value)return NULL;
        if(!eq(name,tenant))text=fmt("%s%s%s",text,*text?", ":"",json(txt(str(value))));
    }
    return fmt("[%s]",text);
}

void w_record(Changes *c,const char *table,J data){
    J models=get(c->targets,table);
    each(models,i){
        J model=at(models,i);
        const char *key=V(model,"key");
        if(has(c->refresh,key))continue;
        const char *tenant=V(get(get(model,"identity"),"tenant"),"column");
        const char *scope=*tenant?V(data,tenant):"default",*local=local_key(model,data);
        if(!S(model,"root",table)||!*scope||!local||len(get(c->keys,key))>=5000){
            put(c->refresh,key,boolean(true));
            json_object_object_del(c->keys,key);
            continue;
        }
        if(!get(c->keys,key))put(c->keys,key,obj());
        J pair=A(txt(scope),txt(local));
        put(get(c->keys,key),json(pair),pair);
    }
}

const char *w_consume_cdc(DB *db,J models,J state,Changes *c){
    each(models,i){
        J def=at(models,i);
        const char *table=V(def,"root");
        target(c,table,def);
        J keys=get(get(def,"identity"),"localKey");
        put(c->columns,table,apiUnion(get(c->columns,table),keys));
        J relations=get(def,"relations");
        each(relations,k)target(c,V(at(relations,k),"table"),def);
    }
    J settings=w_decode(state,"settings");
    const char *position=V(state,"position_token");
    if(S(state,"driver","postgresql")){
        require(apiSubset(apiKeys(c->targets),get(settings,"tables")),"cdc-coverage");
        return w_pg_changes(db,settings,position,c);
    }
    return w_versions(db,settings,position,c);
}
