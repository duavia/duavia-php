#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "admin.h"
#include <ctype.h>

typedef struct {const char *name,*table,*scope,*order,*projection;} View;
static const View views[]={
    {"objects","ixl_objects", "", "updated_at", "object_key,label,status,(draft IS NOT NULL) AS changes,updated_at"},
    {"connections","ixl_connections", "scope_id", "connection_key",
        "connection_key,channel,status,connection_id,destination,callback,relay,topic_arn,queue_url,inbound_queue_url,sns_dlq,sqs_dlq"},
    {"credentials","ixl_credentials", "scope_id", "valid_from",
        "connection_id,kind,credential_id,status,valid_from,expires_at,revoked_at"},
    {"permissions","ixl_permissions", "scope_id", "object_key",
        "object_key,connection_id,direction,operation,fields,record_filter,masks"},
    {"identities","ixl_identity_map m JOIN ixl_connections c USING(scope_id,connection_id)", "m.scope_id", "object_key",
        "object_key,connection_key,external_id,CONVERT(local_key USING utf8mb4) AS identity_key,m.status AS status,connection_id,logical_identity"},
    {"inbox","ixl_inbox", "scope_id", "created_at",
        "created_at,object_key,operation,status,connection_id,correlation_id,request_id,external_id,attempt_no,updated_at,next_attempt_at,result"},
    {"outbox","ixl_outbox", "scope_id", "created_at",
        "created_at,object_key,operation,planned_at,COALESCE(origin_connection_id,destination_id) AS connection_id,correlation_id,event_id,root_event_id,batch_id,cdc_position"},
    {"deliveries","ixl_deliveries d LEFT JOIN ixl_outbox o ON d.scope_id=o.scope_id AND o.event_id=d.event_id LEFT JOIN ixl_inbox i ON d.scope_id=i.scope_id AND i.connection_id=d.destination_id AND i.request_id=d.request_id",
        "d.scope_id", "created_at", "d.created_at AS created_at,d.object_key AS object_key,d.status AS status,d.destination_id AS connection_id,d.attempt_no AS attempt_no,d.error_code AS error_code,d.next_attempt_at AS next_attempt_at,d.delivery_id AS delivery_id,d.event_id AS event_id,d.request_id AS request_id,COALESCE(o.correlation_id,i.correlation_id) AS correlation_id"},
    {"exports","ixl_exports", "scope_id", "created_at", "created_at,object_key,status,captured,batch_id,connection_id,request_id"},
    {"access","ixl_admins a JOIN ixl_admin_roles r ON r.admin_id=a.admin_id", "r.scope_id", "login",
        "login,role,status,created_at,invite_until,a.admin_id AS admin_id"},
    {"audit","ixl_audit", "scope_id", "created_at", "created_at,actor,operation,resource,result,correlation_id,audit_id,changes AS differences"},
    {"migrations","ixl_ddl_steps", "", "started_at", "started_at,object_key,object_name,status,error_code,plan_id,step_no,finished_at"},
    {"scopes","ixl_scopes", "", "scope_key", "scope_id,scope_key,tenant_id,status"},
};

static J column_names(const View *spec){
    J result=arr();
    const char *last=spec->projection;
    int depth=0;
    for(const char *p=last;;p++){
        if(*p=='(')depth++;
        if(*p==')')depth--;
        if(!depth&&(*p==' '||*p=='.'))last=p+1;
        if(!*p||(!depth&&*p==',')){
            push(result,txt(fmt("%.*s",(int)(p-last),last)));
            if(!*p)break;
            last=p+1;
        }
    }
    return result;
}

static J stamp(const char *value){
    struct tm date={0};
    char *tail=strptime(value,"%Y-%m-%dT%H:%M:%S",&date);
    require(tail!=NULL,"filters");
    int micro=0;
    if(*tail=='.'){
        tail++;
        int place=100000;
        while(isdigit((unsigned char)*tail)){
            micro+=(*tail++-'0')*place;
            place/=10;
        }
    }
    long offset=0;
    if(!eq(tail,"Z")){
        require(adm_match(tail,"[+-][0-9]{2}:[0-9]{2}"),"filters");
        offset=(atoi(tail+1)*3600+atoi(tail+4)*60)*(*tail=='-'?-1:1);
    }
    time_t ts=timegm(&date)-offset;
    char utc[32];
    require(gmtime_r(&ts,&date)&&strftime(utc,sizeof utc,"%Y-%m-%d %H:%M:%S",&date)>0,"filters");
    return txt(fmt("%s.%06d",utc,micro));
}

static void extend(J items,J scope,bool networks){
    if(!len(items))return;
    const char *key=networks?"connection_id":"admin_id",*params="";
    J args=arr(),groups=obj();
    if(networks)push(args,scope);
    each(items,i){
        J id=get(at(items,i),key);
        push(args,id);
        params=fmt("%s%s?",params,i?",":"");
        if(networks)put(groups,str(id),arr());
    }
    const char *statement=networks?
        fmt("SELECT connection_id,network FROM ixl_connection_networks WHERE scope_id=? AND connection_id IN (%s) ORDER BY connection_id,network",params):
        fmt("SELECT admin_id,COUNT(*) AS total FROM ixl_sessions WHERE admin_id IN (%s) AND expires_at>UTC_TIMESTAMP(6) GROUP BY admin_id",params);
    J data=query_args(sql,statement,args);
    each(data,i){
        J row=at(data,i);
        if(networks)push(get(groups,val(row,key)),get(row,"network"));
        else put(groups,val(row,key),get(row,"total"));
    }
    each(items,i){
        J found=get(groups,val(at(items,i),key));
        put(at(items,i),networks?"allowed_ips":"sessions",networks?found:integer(num(found)));
    }
}

J adm_list(J actor,J body){
    const char *view=adm_string(body,"view");
    const View *spec=NULL;
    for(size_t n=0;n<sizeof views/sizeof views[0];n++)if(eq(view,views[n].name))spec=&views[n];
    if(!spec)fail(404,"view");
    if(adm_in(view,"access scopes credentials"))adm_role(actor,"Admin",eq(view,"scopes"));
    J columns=column_names(spec),filters=get(body,"filters"),args=arr(),scope=get(actor,"scope");
    const char *order=adm_string(body,"sort");
    if(!*order)order=spec->order;
    int64_t page=num(get(body,"page"));
    require(contains(columns,order)&&page>=0&&page<=100000000,"invalid");
    J names=adm_keys(filters);
    each(names,i){
        J term=get(filters,str(at(names,i)));
        require(json_object_is_type(term,json_type_string)&&(!*str(term)||adm_id(term,256)),"filters");
    }
    bool flat=sql->version&&sql->version<40100;
    const char *q=fmt("%sSELECT %s FROM %s",flat?"":"SELECT * FROM (",spec->projection,spec->table);
    if(*spec->scope){q=fmt("%s WHERE %s=?",q,spec->scope);push(args,scope);}
    q=fmt("%s%s",q,flat?" HAVING 1=1":") AS v WHERE 1=1");
    if(*adm_string(filters,"channel")&&contains(columns,"connection_id")&&!contains(columns,"channel")){
        J matches=rows(sql,"SELECT connection_id FROM ixl_connections WHERE scope_id=? AND channel=?",scope,get(filters,"channel"));
        if(!len(matches))return O("columns",columns,"rows",arr(),"more",boolean(false));
        char *params=alloc(len(matches)*2+1);
        each(matches,i){
            params[2*i]='?';params[2*i+1]=i+1==len(matches)?0:',';
            push(args,get(at(matches,i),"connection_id"));
        }
        q=fmt("%s AND v.connection_id IN (%s)",q,params);
    }
    each(columns,i){
        const char *name=str(at(columns,i));
        if(*adm_string(filters,name)){q=fmt("%s AND v.%s=?",q,name);push(args,get(filters,name));}
    }
    if(contains(columns,"created_at")){
        if(*adm_string(filters,"from")){q=fmt("%s AND v.created_at>=?",q);push(args,stamp(val(filters,"from")));}
        if(*adm_string(filters,"to")){q=fmt("%s AND v.created_at<?",q);push(args,stamp(val(filters,"to")));}
    }
    q=fmt("%s ORDER BY v.%s%s",q,order,yes(get(body,"asc"))?"":" DESC");
    const char *skip="fields record_filter masks result cdc_position destination callback differences topic_arn queue_url inbound_queue_url sns_dlq sqs_dlq";
    each(columns,i){
        const char *name=str(at(columns,i));
        if(!eq(order,name)&&!adm_in(name,skip))q=fmt("%s,v.%s",q,name);
    }
    push(args,integer(page*30));
    if(flat)q=mysql_replace(q,"v.","");
    J data=query_args(sql,fmt("%s LIMIT 31 OFFSET ?",q),args);
    bool more=len(data)>30;
    if(more)json_object_array_del_idx(data,30,1);
    if(eq(view,"access")){
        J expanded=arr();
        each(columns,i){
            if(i==4)push(expanded,txt("sessions"));
            push(expanded,at(columns,i));
        }
        columns=expanded;
    }
    if(adm_in(view,"access connections"))extend(data,scope,eq(view,"connections"));
    return O("columns",columns,"rows",data,"more",boolean(more));
}
