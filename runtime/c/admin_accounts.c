#include "admin.h"

static J invite_user(J id){
    const char *code=token();
    adm_affected(execute(sql,"UPDATE ixl_admins SET invite=UNHEX(?),invite_until=UTC_TIMESTAMP(6)+INTERVAL 15 MINUTE "
        "WHERE admin_id=? AND status='pending'",txt(md5hex(code,strlen(code))),id));
    return O("secret",txt(code));
}

static void other_admin(J scope,J id){
    if(!one(sql,"SELECT a.admin_id FROM ixl_admin_roles r JOIN ixl_admins a USING(admin_id) WHERE "
            "r.scope_id=? AND r.role='Admin' AND a.status='active' AND a.credential_id IS NOT NULL "
            "AND a.admin_id<>? LIMIT 1 FOR UPDATE",scope,id))fail(409,"lastAdmin");
}

static J grant_user(J scope,J user,J login,J role){
    J id=get(user,"admin_id");
    if(!user){
        id=txt(token());
        execute(sql,"INSERT INTO ixl_admins(admin_id,login,status) VALUES(?,?,'pending')",id,login);
    }else if(eq(val(user,"status"),"pending")){
        if(one(sql,"SELECT role FROM ixl_admin_roles WHERE admin_id=? LIMIT 1 FOR UPDATE",id))fail(409,"account");
    }else if(!eq(val(user,"status"),"active"))fail(409,"account");
    J result=eq(val(user,"status"),"active")?obj():invite_user(id);
    execute(sql,"INSERT INTO ixl_admin_roles(scope_id,admin_id,role) VALUES(?,?,?)",scope,id,role);
    return result;
}

J adm_accounts(J actor,const char *action,J body){
    if(eq(action,"scope")){
        J tenant=get(body,"tenant_id"),key=get(body,"scope_key");
        require(!eq(str(tenant),"default")&&adm_match(adm_string(body,"tenant_id"),"[a-zA-Z0-9._:-]{1,96}")&&
            adm_id(key,96)&&strspn(str(key)," ")<strlen(str(key)),"scope");
        execute(sql,"INSERT INTO ixl_scopes(scope_id,scope_key,tenant_id) VALUES(?,?,?)",tenant,key,tenant);
        execute(sql,"INSERT INTO ixl_admin_roles(scope_id,admin_id,role) VALUES(?,?,'Admin')",tenant,get(actor,"admin"));
        return obj();
    }
    J scope=get(actor,"scope"),login=get(body,"login"),role=get(body,"role");
    require(adm_match(adm_string(body,"login"),"[a-zA-Z0-9._@+-]{1,128}"),"login");
    if(adm_in(action,"grant ungrant"))require(adm_in(adm_string(body,"role"),"Admin Designer Operator Auditor"),"role");
    if(!one(sql,"SELECT scope_id FROM ixl_scopes WHERE scope_id=? FOR UPDATE",scope))fail(404,"scope");
    J user=one(sql,"SELECT admin_id,status FROM ixl_admins WHERE login=? FOR UPDATE",login);
    if(eq(action,"grant"))return grant_user(scope,user,login,role);
    J id=get(user,"admin_id");
    if(!one(sql,"SELECT role FROM ixl_admin_roles WHERE scope_id=? AND admin_id=? LIMIT 1 FOR UPDATE",scope,id))fail(404,"account");
    if(eq(action,"invite"))return invite_user(id);
    if(adm_in(action,"enable disable")){
        bool disable=eq(action,"disable");
        if(disable){
            J scopes=rows(sql,"SELECT scope_id FROM ixl_admin_roles WHERE admin_id=? AND role='Admin' ORDER BY scope_id FOR UPDATE",id);
            each(scopes,i){
                J active=get(at(scopes,i),"scope_id");
                one(sql,"SELECT scope_id FROM ixl_scopes WHERE scope_id=? FOR UPDATE",active);
                other_admin(active,id);
            }
        }
        adm_affected(execute(sql,"UPDATE ixl_admins SET status=? WHERE admin_id=? AND credential_id IS NOT NULL",
            txt(disable?"disabled":"active"),id));
    }else if(eq(action,"ungrant")){
        adm_affected(execute(sql,"DELETE FROM ixl_admin_roles WHERE scope_id=? AND admin_id=? AND role=?",scope,id,role));
        if(eq(str(role),"Admin")&&eq(val(user,"status"),"active"))other_admin(scope,id);
    }
    execute(sql,"DELETE FROM ixl_sessions WHERE admin_id=?",id);
    return obj();
}
