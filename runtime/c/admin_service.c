#include "admin.h"
#include "worker.h"

static J invite(const char *origin){
    J code=txt(token());
    save("enrollment",seal(json(O("token",code,"expires",integer(time(NULL)+900)))));
    return O("configured",boolean(true),"enrollment",code,"adminOrigin",txt(origin));
}

static J status_info(bool ready){
    J state=health();
    put(state,"configured",boolean(ready));
    if(!ready)return state;
    put(state,"database",get(config,"database"));
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        put(state,"mysql",boolean(false));
        put(state,"running",boolean(false));
        return state;
    }
    J queues=obj(),names=adm_split("inbox deliveries exports ddl_steps"," ");
    each(names,i){
        const char *name=str(at(names,i));
        put(queues,name,rows(sql,fmt("SELECT status,COUNT(*) AS total FROM ixl_%s GROUP BY status",name)));
    }
    put(state,"queues",queues);
    put(state,"position",rows(sql,"SELECT binlog_file,binlog_pos,blocked FROM ixl_cdc_offsets WHERE slot=1"));
    put(state,"mysql",boolean(true));
    handler=old;
    return state;
}

void adm_control(const char *action){
    if(!yes(get(health(),"exclusive")))fail(409,"not-exclusive");
    if(eq(action,"pause"))save("paused","1");
    else if(eq(action,"resume")){
        if(exists("reconcile")||eq(val(health(),"cdc"),"reconciliation_required"))fail(409,"reconciliation-required");
        if(exists("paused"))erase("paused");
    }else if(eq(action,"reconcile")){
        if(!exists("paused"))fail(409,"pause-required");
        worker_point(0);
        execute(sql,"UPDATE ixl_cdc_offsets SET blocked=FALSE WHERE slot=1");
        if(exists("reconcile"))erase("reconcile");
        update(O("cdc",txt("stopped")));
    }
    update(O("paused",boolean(exists("paused"))));
    wake_post(WAKE_OUTBOX|WAKE_DELIVERY|WAKE_SOURCE);
    publish("");
}

static J migrate(const char *action,J body,bool ready,J saved){
    J cfg=ready?config:adm_config(body),login=adm_login(ready?body:get(body,"install"));
    if(ready&&!yes(get(health(),"exclusive")))fail(409,"not-exclusive");
    DB *db=connect_db(cfg,login);
    J lock=txt(fmt("duavia.%s",val(cfg,"database")));
    if(!ready&&num(get(one(db,"SELECT GET_LOCK(?,0) AS acquired",lock),"acquired"))!=1)fail(409,"not-exclusive");
    J server=adm_mysql(db,cfg);
    bool legacy=mysql_legacy(db);
    DB *accounts[]={connect_db(cfg,get(cfg,"runtime")),connect_db(cfg,get(cfg,"dml")),legacy?NULL:connect_db(cfg,get(cfg,"cdc"))};
    adm_preflight(db,cfg,accounts[2],server);
    for(int i=0;i<(legacy?2:3);i++){
        J info=one(accounts[i],legacy?"SELECT VERSION() AS release_name,DATABASE() AS source_db":
            "SELECT @@server_uuid AS source_uuid,DATABASE() AS source_db");
        const char *check=legacy?"release_name":"source_uuid";
        require(eq(val(info,check),val(server,check))&&(i==2||eq(val(info,"source_db"),val(cfg,"database"))),"mysql-source");
    }
    J origin=O("database",get(cfg,"database"),"uuid",get(server,"source_uuid"));
    bool remove=eq(action,"uninstall");
    J steps=adm_inspect(db,origin,remove);
    if(remove){
        adm_control("pause");
        adm_execute(db,origin,steps,true);
        return O("status",txt("uninstalled"));
    }
    J plan=clone(origin),ddl=arr(),recovered=arr();
    put(plan,"mysqlVersion",get(cfg,"mysqlVersion"));
    put(plan,"legacyMysql",get(cfg,"legacyMysql"));
    each(steps,i){
        J step=at(steps,i);
        if(yes(get(step,"recovered")))push(recovered,get(step,"name"));
        else push(ddl,get(step,"statement"));
    }
    put(plan,"ddl",ddl);
    put(plan,"recovered",recovered);
    J source=get(cfg,"source"),metadata=NULL;
    if(source){
        w_bind_log(cfg);
        metadata=source_catalog(source,false);
        J names=arr(),tables=get(metadata,"tables");
        each(tables,i)push(names,get(at(tables,i),"name"));
        J info=O("driver",get(source,"driver"),"tables",names);
        if(*val(metadata,"ddl")){
            push(ddl,get(metadata,"ddl"));
            put(info,"ddl",get(metadata,"ddl"));
        }
        put(plan,"source",info);
    }
    if(eq(action,"doctor"))return O("server",server,"pending",integer(len(ddl)));
    if(eq(action,"plan")){
        save("install-preview",seal(json(O("input",body,"plan",plan,"expires",integer(time(NULL)+900)))));
        return plan;
    }
    if(!saved||!json_object_equal(get(saved,"input"),body)||!json_object_equal(get(saved,"plan"),plan))fail(409,"plan-changed");
    if(ready&&len(ddl)&&!exists("paused"))fail(409,"pause-required");
    erase("install-preview");
    adm_execute(db,origin,steps,false);
    if(source){
        if(*val(metadata,"ddl")){
            metadata=source_catalog(source,true);
            save("source-installed","1");
        }
        json_object_object_del(metadata,"ddl");
    }else metadata=catalog(db);
    execute(db,"INSERT INTO ixl_scopes(scope_id,scope_key) VALUES('default','default') ON DUPLICATE KEY UPDATE scope_key=scope_key");
    adm_access(accounts[0],accounts[1],source!=NULL);
    save("metadata",seal(json(metadata)));
    if(ready){
        configure(cfg);
        return O("configured",boolean(true));
    }
    save("admin.crt",val(body,"certificate"));
    save("admin.key",val(body,"privateKey"));
    if(*val(cfg,"mysqlCa"))save("mysql-ca.pem",val(cfg,"mysqlCa"));
    J result=invite(val(cfg,"adminOrigin"));
    one(db,"SELECT RELEASE_LOCK(?) AS released",lock);
    configure(cfg);
    erase("token");
    return result;
}

J setup(const char *command,const char *action,J body){
    bool ready=exists("config");
    J pending=exists("install-preview")?decode(unseal(load("install-preview"))):NULL;
    if(pending&&num(get(pending,"expires"))<=time(NULL)){
        erase("install-preview");
        pending=NULL;
    }
    if(eq(command,"install")){
        if(ready||!exists("token")||!adm_in(action,"doctor plan apply"))fail(404,"not-found");
    }else{
        if(eq(action,"status")||(eq(action,"doctor")&&(ready||!pending)))return status_info(ready);
        if(eq(action,"enrollment")){
            if(!ready||!yes(get(health(),"exclusive")))fail(409,"not-exclusive");
            begin(sql);
            one(sql,"SELECT scope_id FROM ixl_scopes WHERE scope_id='default' FOR UPDATE");
            J reply=one(sql,"SELECT admin_id FROM ixl_admins LIMIT 1 FOR UPDATE")?obj():invite(val(config,"adminOrigin"));
            commit(sql);
            return reply;
        }
        if(adm_in(action,"pause resume")){
            adm_control(action);
            return status_info(ready);
        }
        if(!adm_in(action,"doctor plan apply uninstall"))fail(404,"not-found");
        if(!ready){
            if(!pending||eq(action,"uninstall"))fail(409,"setup-required");
            body=get(pending,"input");
        }
    }
    return migrate(action,body,ready,pending);
}
