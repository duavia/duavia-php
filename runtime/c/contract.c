#include "shape.h"
static J preserve(J f,J before,const char *key,J value){
    if(!get(f,key))put(f,key,get(before,key)?get(before,key):value);
    return get(f,key);
}
static bool bounded(J f,J c,J before,const char *key,int minimum){
    J result=preserve(f,before,key,get(c,key));
    return result&&num(result)>=minimum&&num(result)<=num(get(c,key));
}
bool type_compatible(J f,J c,J before){
    const char *type=val(f,"type"),*kind=val(c,"type"),*raw=val(c,"sqlType");
    if(!apiIs(before,"type",type)||!apiIs(before,"source",val(f,"source"))||get(before,"mapping"))before=NULL;
    if(eq(type,"string"))return apiIn(kind,"varchar char tinytext text mediumtext longtext")&&bounded(f,c,before,"length",1);
    if(eq(type,"integer")){
        bool positive=strstr(raw,"unsigned")!=NULL;
        int storage=eq(kind,"tinyint")?8:eq(kind,"smallint")?16:eq(kind,"mediumint")?24:eq(kind,"int")?32:eq(kind,"bigint")?64:0;
        J bits=preserve(f,before,"bits",integer(storage));
        bool nonnegative=yes(preserve(f,before,"unsigned",boolean(positive)));
        return apiIn(str(bits),"8 16 24 32 64")&&((positive==nonnegative&&storage>=num(bits))||(nonnegative&&num(bits)<storage));
    }
    if(eq(type,"decimal"))return eq(kind,"decimal")&&eq(str(preserve(f,before,"scale",get(c,"scale"))),val(c,"scale"))&&
        ((!get(c,"precision")&&!get(f,"precision"))||bounded(f,c,before,"precision",1));
    if(eq(type,"boolean"))return eq(raw,"bit(1)")||!strncmp(raw,"tinyint(1)",10);
    if(eq(type,"date"))return apiIn(kind,"date datetime");
    if(eq(type,"datetime")){
        bool instant=eq(kind,"timestamp");
        return (instant||eq(kind,"datetime"))&&yes(preserve(f,before,"instant",boolean(instant)))==instant&&bounded(f,c,before,"fraction",0);
    }
    return false;
}
static bool unique(J t,J cols){
    J indexes=get(t,"indexes");
    each(indexes,i){
        J idx=at(indexes,i);
        if(yes(get(idx,"unique"))&&!yes(get(idx,"partial"))&&json_object_equal(get(idx,"columns"),cols))return true;
    }
    return false;
}
static J lookup_column(J tables,const char *table,const char *name){
    J c=named(get(get(tables,table),"columns"),name);
    if(!c)fail(422,fmt("missing-column-%s",name));
    return c;
}
static J path_column(J tables,J raw){
    J parts=path_parts(raw);
    return lookup_column(tables,str(at(parts,0)),str(at(parts,1)));
}
static void validate_field(J s,J f,J tables,J previous){
    const char *key=val(f,"key");
    if(eq(key,"id"))return;
    if(apiMap(get(f,"calc"))){
        J args=binding(s,f,"args");
        require(len(args)>0&&apiIn(val(get(f,"calc"),"op"),"add subtract multiply concat"),"invalid-operation");
        each(args,i)path_column(tables,at(args,i));
        return;
    }
    J c=path_column(tables,binding(s,f,"read"));
    if(get(f,"mapping"))reference(s,f);
    else if(!type_compatible(f,c,get(previous,key)))fail(422,fmt("incompatible-type-%s",key));
    if(*val(f,"target")){
        J target=path_column(tables,binding(s,f,"write"));
        require(!yes(get(target,"generated"))&&!yes(get(f,"readOnly"))&&!yes(get(f,"internal")),"read-only");
    }
}
J validate_shape(J s,J metadata,J previous,J source){
    J selected=arr(),tables=obj(),names=get(s,"tables"),d=get(s,"def");
    each(names,i){
        const char *name=str(at(names,i));
        J t=named(get(metadata,"tables"),name);
        if(!t||((!source||yes(get(source,"internal")))&&strcasecmp(val(t,"engine"),"InnoDB")))
            fail(422,fmt("missing-table-%s",name));
        push(selected,t);put(tables,name,t);
    }
    J keys=get(get(d,"identity"),"localKey"),links=get(s,"links");
    const char *table=val(s,"root");
    require(unique(get(tables,table),keys),"invalid-identity");
    each(keys,i)require(!yes(get(lookup_column(tables,table,str(at(keys,i))),"nullable")),"nullable-identity");
    if(*val(s,"tenant"))require(!yes(get(lookup_column(tables,table,val(s,"tenant")),"nullable")),"tenant");
    each(links,i){
        J r=at(links,i),left=get(r,"left"),right=get(r,"right");
        require(unique(get(tables,val(r,"table")),right),"ambiguous-join");
        each(left,k){
            lookup_column(tables,val(r,"parent"),str(at(left,k)));
            lookup_column(tables,val(r,"table"),str(at(right,k)));
        }
    }
    J before=fields(previous),map=fields(d),items=get(d,"fields");
    each(items,i)validate_field(s,at(items,i),tables,before);
    apiEachObject(get(d,"operations"),op,rule){
        bool write=apiIn(op,"create update delete");
        require(write||apiIn(op,"read export"),"invalid-operation");
        if(write){
            require(yes(get(d,"writesConfirmed")),"writes-confirmation");
            if(source)require(yes(get(source,"writes"))&&!yes(get(get(tables,table),"readOnly")),"source-read-only");
        }
        J allowed=get(rule,"fields");
        each(allowed,k){
            J f=get(map,str(at(allowed,k)));
            require(f&&!yes(get(f,"internal")),"invalid-fields");
            if(write)require(!yes(get(f,"readOnly"))&&*val(f,"target"),"read-only");
        }
    }
    return selected;
}
