#include "worker.h"

static const char *predicate(DB *db,J keys,J args){
    require(len(keys)>0,"missing-key");
    const char *where="";
    apiEachObject(keys,key,value){
        require(value!=NULL,"missing-key");
        where=fmt("%s%s%s=?",where,*where?" AND ":" WHERE ",quote(db,key));
        push(args,value);
    }
    return where;
}

bool w_exists(DB *db,const char *table,J keys){
    J args=arr();
    const char *where=predicate(db,keys,args),*d=dialect(db);
    const char *lock=apiIn(d,"sqlite sqlserver")?"":" FOR UPDATE";
    J found=query_args(db,fmt("SELECT 1 FROM %s%s%s",quote(db,table),where,lock),args);
    w_require(len(found)<=1,409,"ambiguous-key");
    return len(found)==1;
}

static const char *placeholder(const char *driver,const char *kind){
    if(eq(driver,"oracle")){
        if(eq(kind,"date"))return "TO_DATE(?,'YYYY-MM-DD')";
        if(eq(kind,"datetime"))return "TO_TIMESTAMP(?,'YYYY-MM-DD HH24:MI:SS.FF')";
    }
    return "?";
}

static const char *insert(Mutation *m,Bindings *b,const char *table,J keys,const char *generated){
    DB *db=m->store;
    const char *driver=dialect(db),*cols="",*values="";
    J input=apiMerge(get(b->changes,table),keys),args=arr();
    apiEachObject(input,key,value){
        cols=fmt("%s%s%s",cols,*cols?",":"",quote(db,key));
        const char *kind=V(b->types,fmt("%s.%s",table,key));
        values=fmt("%s%s%s",values,*values?",":"",placeholder(driver,kind));
        push(args,value);
    }
    const char *query=fmt("INSERT INTO %s",quote(db,table));
    const char *id=generated?quote(db,generated):"";
    if(*cols||apiIn(driver,"mysql mysql-odbc mariadb"))query=fmt("%s (%s)",query,cols);
    if(eq(driver,"sqlserver")&&generated)query=fmt("%s OUTPUT INSERTED.%s AS generated_id",query,id);
    if(!*values&&eq(driver,"oracle")&&generated)query=fmt("%s (%s) VALUES(DEFAULT)",query,id);
    else if(!*values&&!apiIn(driver,"mysql mysql-odbc mariadb"))query=fmt("%s DEFAULT VALUES",query);
    else query=fmt("%s VALUES (%s)",query,values);
    if(!generated){exec_args(db,query,args);return NULL;}
    if(eq(driver,"postgresql"))query=fmt("%s RETURNING %s AS generated_id",query,id);
    if(apiIn(driver,"postgresql sqlserver")){
        J row=at(query_args(db,query,args),0);
        return V(row,"generated_id");
    }
    if(eq(driver,"oracle"))return w_ooutput(db,fmt("%s RETURNING %s INTO ?",query,id),args);
    exec_args(db,query,args);
    if(eq(driver,"mysql-odbc"))return V(one(db,"SELECT LAST_INSERT_ID() AS generated_id"),"generated_id");
    return fmt("%lld",(long long)insert_id(db));
}

static const char *assignment(DB *db,const char *col,const char *kind,J value){
    const char *c=quote(db,col),*d=dialect(db);
    if(!value||!eq(kind,"date"))return fmt("%s=%s",c,placeholder(d,kind));
    if(eq(d,"postgresql"))return fmt("%s=CAST(? AS date)+COALESCE(CAST(CAST(%s AS timestamp) AS time),TIME '00:00:00')",c,c);
    if(eq(d,"sqlite"))return fmt("%s=? || COALESCE(SUBSTR(%s,11),'')",c,c);
    if(eq(d,"sqlserver"))return fmt("%s=DATEADD(day,DATEDIFF(day,CAST(ISNULL(%s,'19000101') AS date),CAST(? AS date)),ISNULL(%s,'19000101'))",c,c,c);
    if(eq(d,"oracle"))return fmt("%s=TO_TIMESTAMP(?,'YYYY-MM-DD')+COALESCE(CAST(%s AS TIMESTAMP(9))-"
        "CAST(TRUNC(%s) AS TIMESTAMP(9)),INTERVAL '0' SECOND)",c,c,c);
    return fmt("%s=CONCAT(?,COALESCE(SUBSTR(%s,11),''))",c,c);
}

static void change(Mutation *m,Bindings *b,const char *table,J keys){
    DB *db=m->store;
    const char *query=fmt("DELETE FROM %s",quote(db,table));
    J values=get(b->changes,table),args=arr();
    bool modifying=eq(m->op,"update");
    if(modifying){
        if(!len(values))return;
        const char *set="";
        apiEachObject(values,key,value){
            const char *type=V(b->types,fmt("%s.%s",table,key));
            set=fmt("%s%s%s",set,*set?",":"",assignment(db,key,type,value));
            push(args,value);
        }
        query=fmt("UPDATE %s SET %s",quote(db,table),set);
    }else require(eq(m->op,"delete"),"operation-denied");
    const char *where=predicate(db,keys,args);
    int64_t affected=exec_args(db,fmt("%s%s",query,where),args);
    if(affected>1||(!modifying&&S(m->def,"root",table)&&affected!=1))fail(409,"record-missing");
    if(!affected&&modifying&&!w_exists(db,table,keys))fail(409,"missing-owned-row");
}

void w_dml(Mutation *m){
    Bindings b=w_bindings(m);
    const char *table=V(m->def,"root");
    J key=w_identity(m),all=O(table,key);
    if(eq(m->op,"create")){
        const char *id=insert(m,&b,table,key,b.generated);
        w_require(id&&*id,409,"missing-key");
        put(key,b.generated,txt(id));
        m->local=copy(json(A(txt(id))));
    }
    for(size_t i=1;i<len(b.tables);i++){
        const char *child=str(at(b.tables,i));
        J link=get(b.links,child),owner=get(all,V(link,"parent")),values=obj();
        J left=get(link,"left"),right=get(link,"right");
        each(left,k){
            J value=get(owner,str(at(left,k)));
            require(value,"missing-key");
            put(values,str(at(right,k)),value);
        }
        put(all,child,values);
    }
    each(b.tables,i){
        size_t index=eq(m->op,"delete")?len(b.tables)-i-1:i;
        const char *name=str(at(b.tables,index));
        if(eq(m->op,"create")){
            if(index)insert(m,&b,name,get(all,name),NULL);
        }else change(m,&b,name,get(all,name));
    }
}
