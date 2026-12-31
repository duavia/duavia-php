#include "admin.h"
#include <ctype.h>

J adm_observed(DB *db,const char *kind,const char *name){
    if(eq(kind,"TRIGGER"))return get(one(db,"SELECT ACTION_STATEMENT AS ddl FROM information_schema.TRIGGERS "
        "WHERE TRIGGER_SCHEMA=DATABASE() AND TRIGGER_NAME=?",txt(name)),"ddl");
    if(eq(kind,"VIEW"))return get(one(db,"SELECT VIEW_DEFINITION AS ddl FROM information_schema.VIEWS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=?",txt(name)),"ddl");
    require(eq(kind,"TABLE"),"invalid-kind");
    J table=one(db,fmt("SHOW CREATE TABLE %s",quote(db,name)));
    char *ddl=copy(val(table,"Create Table"));
    char *p=strstr(ddl," AUTO_INCREMENT=");
    if(p){
        char *tail=p+strlen(" AUTO_INCREMENT=");
        while(isdigit((unsigned char)*tail))tail++;
        memmove(p,tail,strlen(tail)+1);
    }
    return txt(ddl);
}

static J columns(const char *ddl){
    const char *start=strchr(ddl,'('),*end=strrchr(ddl,')');
    require(start&&end&&start<end,"migration-syntax");
    J result=arr();
    int depth=0;
    start++;
    for(const char *p=start;p<=end;p++){
        if(p==end||(*p==','&&!depth)){
            while(start<p&&isspace((unsigned char)*start))start++;
            const char *name=start;
            if(*name==96)name++;
            size_t n=strspn(name,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_");
            require(n>0&&n<=64,"migration-column");
            const char *key=fmt("%.*s",(int)n,name);
            if(!adm_in(key,"PRIMARY INDEX FOREIGN CHECK UNIQUE"))push(result,txt(key));
            start=p+1;
        }else if(*p=='(')depth++;
        else if(*p==')')depth--;
    }
    return result;
}

void adm_verify(DB *db,J step,J actual){
    const char *name=val(step,"name"),*kind=val(step,"kind"),*ddl=val(step,"ddl");
    if(!strncmp(ddl,"DROP ",5)){
        require(!actual,fmt("object-removal-%s",name));
    }else if(eq(kind,"VIEW")){
        require(actual!=NULL,fmt("view-definition-%s",name));
    }else if(eq(kind,"TRIGGER")){
        size_t n=strlen(ddl),m=strlen(str(actual));
        require(actual&&n>=m&&eq(ddl+n-m,str(actual)),fmt("trigger-definition-%s",name));
    }else{
        J found=rows(db,"SELECT COLUMN_NAME AS name FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=? ORDER BY ORDINAL_POSITION",txt(name));
        J names=arr();
        each(found,i)push(names,get(at(found,i),"name"));
        require(strstr(str(actual),"ENGINE=InnoDB")&&json_object_equal(columns(ddl),names),fmt("table-definition-%s",name));
    }
}

static void journal(DB *db,J step,const char *id,int seq){
    execute(db,"INSERT INTO ixl_ddl_steps(plan_id,step_no,object_key,object_name,previous_ddl,desired_ddl,status,started_at) "
        "VALUES(?,?,?,?,?,?,'running',UTC_TIMESTAMP(6))",txt(id),integer(seq),*val(step,"object")?get(step,"object"):NULL,
        get(step,"name"),get(step,"prior"),get(step,"ddl"));
}

void adm_apply_step(DB *db,J step,const char *id,int seq,bool remove){
    const char *name=val(step,"name"),*kind=val(step,"kind");
    bool bootstrap=eq(name,"ixl_ddl_steps");
    if(!bootstrap)journal(db,step,id,seq);
    if(!yes(get(step,"recovered")))exec_args(db,val(step,"statement"),arr());
    if(bootstrap)journal(db,step,id,seq);
    J actual=adm_observed(db,kind,name);
    adm_verify(db,step,actual);
    execute(db,"UPDATE ixl_ddl_steps SET status=?,installed_ddl=?,finished_at=UTC_TIMESTAMP(6) WHERE plan_id=? AND step_no=?",
        txt(remove?"removed":"applied"),actual,txt(id),integer(seq));
}

void adm_run_step(DB *db,J step,const char *id,int seq,bool remove){
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        execute(db,"UPDATE ixl_ddl_steps SET status='failed',finished_at=UTC_TIMESTAMP(6),error_code='ddl-failed' "
            "WHERE plan_id=? AND step_no=?",txt(id),integer(seq));
        fail(409,fmt("ddl-failed-%s",val(step,"name")));
    }
    adm_apply_step(db,step,id,seq,remove);
    handler=old;
}

void adm_execute(DB *db,J origin,J steps,bool remove){
    const char *id=uuid();
    save("install-source",seal(json(origin)));
    each(steps,i){
        J step=at(steps,i),pending=clone(origin);
        put(pending,"key",get(step,"name"));
        put(pending,"ddl",get(step,"ddl"));
        save("install-step",seal(json(pending)));
        if(eq(val(step,"name"),"ixl_ddl_steps"))adm_apply_step(db,step,id,(int)i+1,remove);
        else adm_run_step(db,step,id,(int)i+1,remove);
        erase("install-step");
    }
}
