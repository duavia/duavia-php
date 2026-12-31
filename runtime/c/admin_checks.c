#include "admin.h"

static char *role_part(char **cursor){
    char *start=*cursor,*out=start;
    require(*start=='\x60',"role-name");
    for(char *p=start+1;*p;p++){
        if(*p=='\x60'){
            if(p[1]!='\x60'){*out=0;*cursor=p+1;return start;}
            p++;
        }
        *out++=*p;
    }
    fail(422,"role-name");
}

static J active_roles(DB *db){
    if(db->version>=80019)return rows(db,"SELECT ROLE_NAME AS name,ROLE_HOST AS host FROM information_schema.ENABLED_ROLES");
    J roles=arr();
    char *text=copy(val(one(db,"SELECT CURRENT_ROLE() AS active_roles"),"active_roles"));
    if(eq(text,"NONE"))return roles;
    while(*text){
        char *user=role_part(&text);
        require(*text=='@',"role-name");
        text++;
        char *host=role_part(&text);
        push(roles,O("name",txt(user),"host",txt(host)));
        if(*text){
            require(*text==',',"role-name");
            text++;
            while(*text==' ')text++;
        }
    }
    return roles;
}

static J privileges(DB *db){
    if(mysql_legacy(db))return adm_old_privileges(db);
    char *user=copy(val(one(db,"SELECT CURRENT_USER() AS account"),"account"));
    char *host=strrchr(user,'@');
    require(host&&host>user,"invalid-credentials");
    *host++=0;
    J args=A(txt(fmt("'%s'@'%s'",user,host)));
    J roles=active_roles(db);
    const char *params="?";
    each(roles,i){
        J role=at(roles,i);
        push(args,txt(fmt("'%s'@'%s'",val(role,"name"),val(role,"host"))));
        params=fmt("%s,?",params);
    }
    const char *queries[]={
        "SELECT '*' AS tbl,PRIVILEGE_TYPE AS privilege_name FROM information_schema.USER_PRIVILEGES WHERE 1=1",
        "SELECT '*' AS tbl,PRIVILEGE_TYPE AS privilege_name FROM information_schema.SCHEMA_PRIVILEGES WHERE TABLE_SCHEMA=DATABASE()",
        "SELECT TABLE_NAME AS tbl,PRIVILEGE_TYPE AS privilege_name FROM information_schema.TABLE_PRIVILEGES WHERE TABLE_SCHEMA=DATABASE()"
    };
    J grants=obj();
    for(int q=0;q<3;q++){
        J data=query_args(db,fmt("%s AND GRANTEE IN (%s)",queries[q],params),args);
        each(data,i){
            J row=at(data,i);
            const char *key=val(row,"tbl");
            if(!has(grants,key))put(grants,key,obj());
            put(get(grants,key),val(row,"privilege_name"),boolean(true));
        }
    }
    return grants;
}

static void check(J rights,const char *tables,const char *privileges){
    J names=adm_split(tables," "),perms=adm_split(privileges,",");
    each(names,i)each(perms,j){
        const char *key=str(at(names,i)),*priv=str(at(perms,j));
        if(!has(get(rights,"*"),priv)&&!has(get(rights,key),priv)&&
            !has(get(rights,"*"),"ALL PRIVILEGES")&&!has(get(rights,key),"ALL PRIVILEGES"))
            fail(422,fmt("grant-%s-%s",key,priv));
    }
}

void adm_access(DB *runtime,DB *write,bool external){
    if(runtime->version<40102)return;
    J app=privileges(runtime),dmlRights=privileges(write);
    check(app,"ixl_scopes","SELECT");
    check(app,"ixl_connection_networks","SELECT,INSERT,DELETE");
    check(app,"ixl_outbox","SELECT,UPDATE");
    check(app,"ixl_initial_exports","SELECT,INSERT");
    check(app,"ixl_ip_limits ixl_rest_mappings ixl_connector_ids ixl_reconciliations ixl_reconciliation_rows ixl_source_cdc",
        "SELECT,INSERT,UPDATE,DELETE");
    check(app,"ixl_cdc_offsets ixl_inbox ixl_business_routes ixl_business_reviews","SELECT,INSERT,UPDATE");
    check(dmlRights,"ixl_business_routes","SELECT");
    check(dmlRights,"ixl_business_reviews ixl_identity_map","SELECT,INSERT");
    check(dmlRights,"ixl_inbox","SELECT,UPDATE");
    if(!mysql_legacy(write))check(dmlRights,"ixl_write_context","INSERT,DELETE");
    else{
        check(dmlRights,"ixl_identity_map","UPDATE");
        check(app,"ixl_identity_map","UPDATE");
        check(app,"ixl_causality","SELECT,INSERT,UPDATE");
    }
    check(dmlRights,"ixl_causality","SELECT,INSERT,UPDATE");
    check(dmlRights,"ixl_deliveries","INSERT");
    if(external){
        check(app,"ixl_source_rows","SELECT,INSERT,UPDATE,DELETE");
        check(dmlRights,"ixl_source_rows","SELECT,INSERT,UPDATE,DELETE");
        check(app,"ixl_outbox","INSERT");
        check(dmlRights,"ixl_outbox","INSERT");
    }
}

void adm_preflight(DB *db,J cfg,DB *cdc,J server){
    if(mysql_legacy(db)){
        if(db->version>=40102)check(privileges(db),"*","CREATE");
        return;
    }
    int64_t id=num(get(cfg,"serverId")),source=num(get(server,"source_id"));
    require(source>0&&source!=id,"replication-id");
    J installer=privileges(db);
    check(installer,"*","CREATE,CREATE VIEW,SHOW VIEW,TRIGGER,DROP");
    require(num(get(server,"trusted_triggers"))==1||has(get(installer,"*"),"SUPER"),"trigger-creation-disabled");
    check(privileges(cdc),"*","REPLICATION CLIENT,REPLICATION SLAVE");
    require(one(cdc,mysql_status(cfg))!=NULL,"binlog-disabled");
    J replicas=rows(cdc,db->version>=80022?"SHOW REPLICAS":"SHOW SLAVE HOSTS");
    each(replicas,i)require(num(get(at(replicas,i),"Server_id"))!=id,"replication-id");
}
