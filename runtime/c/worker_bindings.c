#include "worker.h"

static const char *path_table(J path){
    if(apiArray(path))return str(at(path,0));
    const char *text=str(path),*dot=strchr(text,'.');
    require(dot&&dot>text,"invalid-source");
    return fmt("%.*s",(int)(dot-text),text);
}
static const char *path_col(J path){
    if(apiArray(path))return str(at(path,1));
    const char *dot=strchr(str(path),'.');
    require(dot&&dot[1],"invalid-source");
    return dot+1;
}

J w_identity(Mutation *m){
    J spec=get(m->def,"identity"),cols=get(spec,"localKey"),values=decode(m->local),keys=obj();
    const char *tenant=V(get(spec,"tenant"),"column");
    size_t index=0;
    each(cols,i){
        const char *name=str(at(cols,i));
        if(eq(name,tenant))put(keys,name,txt(m->scope));
        else if(!eq(m->op,"create")){
            J value=at(values,index++);
            require(value,"invalid-local-id");
            put(keys,name,value);
        }
    }
    require(index==len(values),"invalid-local-id");
    return keys;
}

static void links(Mutation *m,Bindings *b){
    const char *table=V(m->def,"root"),*tenant=V(get(get(m->def,"identity"),"tenant"),"column");
    put(b->changes,table,obj());
    put(b->tenants,table,txt(tenant));
    push(b->tables,txt(table));
    J relations=get(m->def,"relations");
    while(len(b->links)<len(relations)){
        size_t count=len(b->links);
        each(relations,i){
            J link=at(relations,i),pairs=get(link,"on");
            const char *child=V(link,"table"),*parent=path_table(at(at(pairs,0),0));
            if(has(b->links,child)||!has(b->tenants,parent))continue;
            J left=arr(),right=arr();
            const char *scope="";
            each(pairs,k){
                J pair=at(pairs,k);
                const char *a=path_col(at(pair,0)),*z=path_col(at(pair,1));
                push(left,txt(a));push(right,txt(z));
                if(eq(V(b->tenants,parent),a))scope=z;
            }
            require(!*tenant||*scope,"missing-tenant");
            put(b->tenants,child,txt(scope));
            put(b->links,child,O("parent",txt(parent),"object",get(link,"object"),"left",left,"right",right,"owned",get(link,"owned")));
            if(B(link,"owned")){
                push(b->tables,txt(child));
                put(b->changes,child,obj());
            }
        }
        require(count!=len(b->links),"cyclic-or-missing-relation");
    }
}

static void reference(Mutation *m,Bindings *b,J field,J path,J value){
    const char *table=path_table(path),*column=path_col(path),*chosen=NULL;
    J found=NULL;
    apiEachObject(b->links,key,link){
        if(!S(link,"parent",table)||!S(link,"object",V(field,"mapping"))||!contains(get(link,"left"),column))continue;
        require(!found&&!B(link,"owned"),"ambiguous-reference");
        found=link;chosen=key;
    }
    require(found&&get(b->changes,table),"reference-key");
    J left=get(found,"left"),right=get(found,"right"),values=decode(str(value)),keys=obj();
    size_t index=0;
    each(right,i){
        const char *name=str(at(right,i));
        if(eq(name,V(b->tenants,chosen))){put(keys,name,txt(m->scope));continue;}
        J item=value?at(values,index++):NULL;
        require(!value||item,"reference-key");
        put(keys,name,item);
        put(get(b->changes,table),str(at(left,i)),item);
    }
    require(index==len(values),"reference-key");
    if(value)require(w_exists(m->store,chosen,keys),"reference-not-found");
}

Bindings w_bindings(Mutation *m){
    Bindings b={obj(),obj(),arr(),obj(),obj(),NULL};
    links(m,&b);
    J model=apiFields(m->def),execution=get(get(m->def,"execution"),"fields");
    J identity=get(m->def,"identity"),cols=get(identity,"localKey");
    if(eq(m->op,"create")){
        each(cols,i)if(!eq(str(at(cols,i)),V(get(identity,"tenant"),"column"))){
            require(!b.generated,"create-key");
            b.generated=str(at(cols,i));
        }
        require(b.generated&&*b.generated,"create-key");
    }
    apiEachObject(m->data,key,value){
        J field=get(model,key);
        bool mapped=get(field,"mapping")!=NULL;
        J path=get(get(execution,key),mapped?"read":"write");
        if(!path)path=get(field,mapped?"source":"target");
        if(mapped){reference(m,&b,field,path,value);continue;}
        const char *table=path_table(path),*name=path_col(path);
        w_require(get(b.changes,table),403,"read-only");
        put(b.types,fmt("%s.%s",table,name),get(field,"type"));
        J wire=value;
        if(value&&S(field,"type","datetime")){
            char *dt=copy(str(value));
            require(strlen(dt)>=20,"datetime");
            dt[10]=' ';
            if(dt[strlen(dt)-1]=='Z')dt[strlen(dt)-1]=0;
            wire=txt(dt);
        }
        put(get(b.changes,table),name,wire);
    }
    return b;
}
