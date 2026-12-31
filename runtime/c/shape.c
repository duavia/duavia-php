#include "shape.h"
#include <ctype.h>

static const char *identifier(J name){
    require(apiString(name)&&strlen(str(name))==len(name)&&valid_name(str(name)),"invalid-name");
    return str(name);
}
J path_parts(J value){
    J parts=apiArray(value)?value:adm_split(str(value),".");
    require(len(parts)==2,"invalid-source");
    const char *table=identifier(at(parts,0)),*key=identifier(at(parts,1));
    require(apiArray(value)||eq(str(value),fmt("%s.%s",table,key)),"invalid-source");
    return parts;
}
J binding(J s,J f,const char *mode){
    J step=get(get(get(get(s,"def"),"execution"),"fields"),val(f,"key"));
    if(has(step,mode))return get(step,mode);
    if(eq(mode,"args"))return get(get(f,"calc"),"args");
    return get(f,eq(mode,"read")?"source":"target");
}
J reference(J s,J f){
    J path=path_parts(binding(s,f,"read")),links=get(s,"links"),match=NULL;
    each(links,i){
        J r=at(links,i);
        if(apiIs(r,"parent",str(at(path,0)))&&contains(get(r,"left"),str(at(path,1)))&&
            apiIs(r,"target",val(f,"mapping"))&&!yes(get(r,"owned"))){
            require(!match,"ambiguous-reference");
            match=r;
        }
    }
    require(match!=NULL,"ambiguous-reference");
    return match;
}
static J relation(J spec){
    const char *table=identifier(get(spec,"table"));
    require(strncasecmp(table,"ixl_",4)!=0,"reserved-table");
    J pairs=get(spec,"on"),left=arr(),right=arr();
    const char *parent=NULL;
    each(pairs,i){
        J pair=at(pairs,i);
        require(apiArray(pair)&&len(pair)==2,"invalid-join");
        J a=path_parts(at(pair,0)),b=path_parts(at(pair,1));
        if(!parent)parent=str(at(a,0));
        require(eq(parent,str(at(a,0)))&&eq(table,str(at(b,0)))&&!contains(left,str(at(a,1)))&&!contains(right,str(at(b,1))),"ambiguous-join");
        push(left,at(a,1));push(right,at(b,1));
    }
    require(parent!=NULL,"invalid-join");
    return O("parent",txt(parent),"table",txt(table),"left",left,"right",right,"target",get(spec,"object"),
        "optional",get(spec,"optional"),"owned",get(spec,"owned"));
}
static void relations(J s){
    J pending=arr(),links=get(s,"links"),specs=get(get(s,"def"),"relations"),tenants=get(s,"tenants");
    each(specs,i)push(pending,relation(at(specs,i)));
    while(len(pending)){
        size_t k=0;
        while(k<len(pending)&&!has(tenants,val(at(pending,k),"parent")))k++;
        require(k<len(pending),"cyclic-or-missing-relation");
        J r=at(pending,k);
        const char *table=val(r,"table"),*parent=val(r,"parent");
        require(!has(tenants,table),"ambiguous-join");
        J tenant=txt("");
        if(*val(s,"tenant")){
            J left=get(r,"left");
            size_t i=0;
            while(i<len(left)&&!eq(str(at(left,i)),val(tenants,parent)))i++;
            require(i<len(left),"missing-tenant");
            tenant=at(get(r,"right"),i);
        }
        put(tenants,table,tenant);
        push(links,r);push(get(s,"tables"),txt(table));
        json_object_array_del_idx(pending,k,1);
    }
}
J shape_of(J d){
    const char *key=identifier(get(d,"key")),*table=identifier(get(d,"root"));
    require(valid_key(key)&&strncasecmp(table,"ixl_",4)!=0,"object-key");
    J id=get(d,"identity"),keys=get(id,"localKey"),identity=arr(),used=obj();
    const char *tenant=val(get(id,"tenant"),"column");
    if(*tenant)identifier(get(get(id,"tenant"),"column"));
    each(keys,i){
        const char *name=identifier(at(keys,i));
        require(!has(used,name),"invalid-identity");put(used,name,boolean(true));
        if(!eq(name,tenant))push(identity,at(keys,i));
    }
    require(len(identity)>0,"invalid-identity");
    J map=fields(d),list=get(d,"fields");
    require(apiIs(get(map,"id"),"mapping",key),"public-identity");
    used=obj();
    each(list,i){
        char *name=copy(identifier(get(at(list,i),"key")));
        for(char *p=name;*p;p++)*p=(char)tolower((unsigned char)*p);
        require(!has(used,name),"duplicate-field");put(used,name,boolean(true));
    }
    J s=O("def",d,"key",txt(key),"root",txt(table),"tenant",txt(tenant),"tenants",O(table,txt(tenant)),
        "tables",A(txt(table)),"identity",identity,"links",arr(),"fields",list);
    relations(s);
    J expected=arr();
    for(int i=0;i<2;i++){
        J rule=apiOps(d,i?"delete":"update");
        expected=apiUnion(expected,apiUnion(get(rule,"expected"),get(rule,"expectedOnChange")));
    }
    each(expected,k)require(has(map,str(at(expected,k))),"unknown-precondition");
    put(s,"expected",adm_sorted(expected));
    return s;
}
const char *join_text(J items,const char *separator){
    size_t n=1;
    each(items,i)n+=strlen(str(at(items,i)))+strlen(separator);
    char *result=alloc(n),*p=result;
    each(items,i){
        if(i){memcpy(p,separator,strlen(separator));p+=strlen(separator);}
        const char *value=str(at(items,i));
        memcpy(p,value,strlen(value));p+=strlen(value);
    }
    return result;
}
