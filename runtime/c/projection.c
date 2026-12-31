#include "shape.h"
#include <ctype.h>

static J instant(const char *raw){
    size_t n=strlen(raw);
    if(n==10)raw=fmt("%sT00:00:00Z",raw);
    require(strlen(raw)>=19&&strlen(raw)<48,"invalid-datetime");
    char *value=copy(raw);
    if(value[10]==' ')value[10]='T';
    char *tail=value+19;
    if(*tail=='.'){
        size_t digits=strspn(tail+1,"0123456789");
        if(digits>6)memmove(tail+7,tail+digits+1,strlen(tail+digits+1)+1);
        tail+=1+(digits>6?6:digits);
    }
    const char *input=value;
    if(!*tail)input=fmt("%sZ",value);
    else if((*tail=='+'||*tail=='-')&&strlen(tail)==3)input=fmt("%s:00",value);
    char out[32];
    require(apiMoment(input,6,out),"invalid-datetime");
    return txt(out);
}
static J decimal_value(J f,const char *s){
    require(apiPattern("^-?[0-9]+(?:[.][0-9]+)?$",s),"invalid-decimal");
    const char *point=strchr(s,'.'),*digits=point?point+1:"";
    size_t n=strlen(digits);
    int64_t scale=get(f,"scale")?num(get(f,"scale")):(int64_t)n;
    require(scale>=0&&scale<=1024,"invalid-decimal");
    if(!get(f,"scale"))while(scale>0&&digits[scale-1]=='0')scale--;
    if(n>(size_t)scale)require(strspn(digits+scale,"0")==n-scale,"invalid-decimal");
    const char *whole=point?fmt("%.*s",(int)(point-s),s):s;
    if(!scale)return txt(whole);
    char *tail=alloc(scale+1);
    memset(tail,'0',scale);
    memcpy(tail,digits,n<(size_t)scale?n:(size_t)scale);
    return txt(fmt("%s.%s",whole,tail));
}
static J normalize(J f,J value){
    if(!value)return NULL;
    const char *raw=str(value),*type=val(f,"type");
    if(eq(type,"integer")){
        J v=apiInt(value)?value:decode(raw);
        require(apiInt(v)&&eq(str(v),raw),"invalid-number");
        return v;
    }
    if(eq(type,"decimal"))return decimal_value(f,raw);
    if(eq(type,"boolean"))return boolean(yes(value)||eq(raw,"\x01"));
    if(eq(type,"date")){require(strlen(raw)>=10,"invalid-date");return bytes(raw,10);}
    if(eq(type,"datetime"))return instant(raw);
    return txt(raw);
}
static J identity(J values){
    J terms=arr();
    each(values,i){
        if(!at(values,i))return NULL;
        push(terms,txt(json(txt(str(at(values,i))))));
    }
    return txt(fmt("[%s]",join_text(terms,", ")));
}
static J selected(Image *p,J field,J cols){
    J names=arr(),terms=expressions(p,field);
    each(terms,k){
        const char *name=fmt("v%zu",len(cols));
        push(names,txt(name));
        push(cols,txt(fmt("%s AS %s",str(at(terms,k)),name)));
    }
    return names;
}
static J project_rows(DB *db,J def,const char *scope,const char *local,void (*visit)(const char *,J,void *),void *arg){
    J s=shape_of(def),items=get(s,"fields"),keys=get(s,"identity");
    Image p=project(db,s,"","","t",true);
    const char *table=val(s,"root"),*tenant=val(s,"tenant");
    J names=arr(),cols=arr(),args=arr(),terms=arr();
    if(*tenant)push(cols,txt(fmt("%s AS tenant_id",column(&p,table,tenant))));
    each(items,i)push(names,selected(&p,at(items,i),cols));
    if(local){
        J ids=decode(local);
        require(apiArray(ids)&&len(ids)==len(keys),"source-key");
        each(keys,k){
            push(terms,txt(fmt("%s=?",column(&p,table,str(at(keys,k))))));
            push(args,at(ids,k));
        }
        if(*tenant){push(terms,txt(fmt("%s=?",column(&p,table,tenant))));push(args,txt(scope));}
        else if(!eq(scope,"default"))return NULL;
    }
    char *query=fmt("SELECT %s FROM %s r%s%s%s",join_text(cols,","),quote(db,table),p.joins,
        len(terms)?" WHERE ":"",join_text(terms," AND "));
    if(local&&db==dml&&mysql_legacy(db))query=fmt("%s FOR UPDATE",query);
    if(!local&&get(get(config,"source"),"binlogFile"))query=fmt("%s LOCK IN SHARE MODE",query);
    J result=query_args(db,query,args);
    if(local&&len(result)>1)fail(409,"duplicate-source-key");
    each(result,i){
        void *m=mark();
        J row=at(result,i),record=obj(),data=obj();
        apiEachObject(row,key,value){
            char *name=copy(key);
            for(char *q=name;*q;q++)*q=(char)tolower((unsigned char)*q);
            put(data,name,value);
        }
        const char *owner=*tenant?val(data,"tenant_id"):"default";
        each(items,k){
            J f=at(items,k),aliases=at(names,k),values=arr();
            each(aliases,j)push(values,get(data,str(at(aliases,j))));
            put(record,val(f,"key"),get(f,"mapping")?identity(values):normalize(f,at(values,0)));
        }
        require(get(record,"id")&&len(get(record,"id"))<=1024&&*owner&&strlen(owner)<=96,"source-key");
        if(!visit)return record;
        visit(owner,record,arg);
        release(m);
    }
    return NULL;
}
J source_record(DB *db,J def,const char *scope,const char *local){
    require(scope&&*scope&&local&&*local,"source-key");
    return project_rows(db,def,scope,local,NULL,NULL);
}
void source_records(DB *db,J def,void (*visit)(const char *,J,void *),void *arg){
    project_rows(db,def,NULL,NULL,visit,arg);
}
