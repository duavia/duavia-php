#include "admin.h"
#include <ctype.h>
#include <strings.h>

#define JOURNAL "ixl_ddl_steps"
#define ALTER_MASK "ALTER TABLE ixl_permissions ADD COLUMN masks JSON"

static J definitions(DB *db){
    J result=obj();
    const char *names[]={"schema","admin","cdc","business_logic","reconciliation","source_cdc"};
    put(result,JOURNAL,NULL);
    bool legacy=mysql_legacy(db);
    for(size_t n=0;n<(legacy?1:sizeof names/sizeof names[0]);n++){
        char *data=file_text(fmt("%s/sql/%s.sql",root,legacy?"legacy":names[n]));
        require(data&&*data,"migration-files");
        if(legacy)data=mysql_schema(data,db->version);
        else if(db->version<80017)data=copy(mysql_replace(data,"utf8mb4_0900_bin","utf8mb4_bin"));
        char *dst=data;
        for(char *src=data;*src;src++)if(*src!='\r')*dst++=*src;
        *dst=0;
        char *rest=NULL;
        for(char *ddl=strtok_r(data,";",&rest);ddl;ddl=strtok_r(NULL,";",&rest)){
            while(isspace((unsigned char)*ddl))ddl++;
            if(!*ddl)continue;
            size_t size=strlen(ddl);
            while(size&&isspace((unsigned char)ddl[size-1]))ddl[--size]=0;
            char kind[16],name[65];
            require(sscanf(ddl,"CREATE %15s %64s",kind,name)==2&&adm_in(kind,"TABLE TRIGGER")&&
                    adm_match(name,"ixl_[a-z0-9_]+"),"migration-syntax");
            put(result,name,O("name",txt(name),"kind",txt(kind),"ddl",txt(ddl),"statement",txt(ddl)));
        }
    }
    require(get(result,JOURNAL)!=NULL,"migration-journal");
    return result;
}

static J installed(DB *db,J allowed,J origin){
    J tables=rows(db,mysql_legacy(db)?"SHOW TABLE STATUS":"SELECT TABLE_NAME AS name FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE'");
    each(tables,i){
        const char *name=val(at(tables,i),mysql_legacy(db)?"Name":"name");
        if(strncasecmp(name,"ixl_",4))continue;
        if(!has(allowed,name))fail(409,fmt("unmanaged-table-%s",name));
        put(get(allowed,name),"present",boolean(true));
    }
    J journal=obj();
    if(yes(get(get(allowed,JOURNAL),"present"))){
        if(!exists("install-source")&&!exists("config"))fail(409,"unmanaged-journal");
        if(exists("install-source"))require(json_object_equal(decode(unseal(load("install-source"))),origin),"source-changed");
        J records=rows(db,"SELECT object_name,previous_ddl,desired_ddl,installed_ddl,status FROM ixl_ddl_steps "
            "WHERE object_key IS NULL ORDER BY started_at,step_no");
        each(records,i)put(journal,val(at(records,i),"object_name"),at(records,i));
    }
    return journal;
}

static bool compare(DB *db,J step,J state,J pending,bool remove){
    const char *kind=val(step,"kind"),*name=val(step,"name"),*ddl=val(step,"ddl");
    if(remove&&eq(kind,"TABLE"))return false;
    bool applied=eq(val(state,"status"),"applied");
    J prior=NULL;
    if(!eq(kind,"TABLE")||yes(get(step,"present")))prior=adm_observed(db,kind,name);
    put(step,"prior",prior);
    if(!prior){
        if(remove)return false;
        if(applied&&eq(kind,"TABLE"))fail(409,fmt("restore-required-%s",name));
    }else if(applied){
        if(!eq(val(state,"installed_ddl"),str(prior)))fail(409,fmt("definition-changed-%s",name));
        if(!eq(val(state,"desired_ddl"),ddl)){
            const char *field=strstr(ddl,",masks JSON,");
            if(!eq(name,"ixl_permissions")||remove||!field||
                !eq(val(state,"desired_ddl"),fmt("%.*s%s",(int)(field-ddl),ddl,field+strlen(",masks JSON"))))
                fail(409,fmt("definition-changed-%s",name));
            put(step,"statement",txt(ALTER_MASK));
        }else if(!remove)return false;
    }else if(eq(val(pending,"key"),name)&&eq(val(pending,"ddl"),ddl)){
        if(eq(name,"ixl_permissions")&&eq(val(state,"previous_ddl"),str(prior)))put(step,"statement",txt(ALTER_MASK));
        else{
            adm_verify(db,step,prior);
            put(step,"recovered",boolean(true));
        }
    }else fail(409,fmt("unmanaged-object-%s",name));
    if(remove){
        J drop=txt(fmt("DROP TRIGGER %s",quote(db,name)));
        put(step,"ddl",drop);
        put(step,"statement",drop);
        put(step,"recovered",boolean(false));
    }
    return true;
}

static void remove_objects(DB *db,J steps){
    J records=rows(db,"SELECT object_name,object_key,status,installed_ddl FROM ixl_ddl_steps "
        "WHERE object_key IS NOT NULL ORDER BY started_at,step_no");
    J latest=obj();
    each(records,i)put(latest,val(at(records,i),"object_name"),at(records,i));
    J names=adm_sorted(adm_keys(latest));
    each(names,i){
        const char *name=str(at(names,i));
        J row=get(latest,name);
        const char *key=val(row,"object_key"),*prefix=fmt("ixl_cap_%s_",key);
        require(adm_match(name,"ixl_[a-zA-Z0-9_]{1,60}"),"invalid-name");
        const char *kind="VIEW";
        if(!strncmp(name,prefix,strlen(prefix)))kind="TRIGGER";
        else if(!eq(name,fmt("ixl_evt_%s",key))&&!eq(name,fmt("ixl_src_%s",key)))fail(409,fmt("unmanaged-object-%s",name));
        J prior=adm_observed(db,kind,name);
        if(!prior)continue;
        if(!eq(val(row,"status"),"applied")||!eq(val(row,"installed_ddl"),str(prior)))fail(409,fmt("definition-changed-%s",name));
        J ddl=txt(fmt("DROP %s %s",kind,quote(db,name)));
        push(steps,O("name",txt(name),"kind",txt(kind),"object",txt(key),"prior",prior,"ddl",ddl,"statement",ddl));
    }
}

J adm_inspect(DB *db,J origin,bool remove){
    J objects=definitions(db),journal=installed(db,objects,origin),steps=arr();
    J pending=exists("install-step")?decode(unseal(load("install-step"))):NULL;
    if(pending&&!json_object_equal(adm_clean(pending,"database uuid"),origin))fail(409,"source-changed");
    if(remove)remove_objects(db,steps);
    json_object_object_foreach(objects,name,step){
        if(compare(db,step,get(journal,name),pending,remove))push(steps,step);
    }
    return steps;
}
