#include "admin.h"
#include "api.h"

#define TYPES "tinyint smallint mediumint int bigint char varchar tinytext text mediumtext longtext decimal bit date datetime timestamp"

static J impact_options(J metadata){
    J tables=get(metadata,"tables"),result=arr();
    each(tables,i){
        J table=at(tables,i),columns=get(table,"columns"),items=arr();
        each(columns,j)push(items,adm_clean(at(columns,j),"name type sqlType nullable length precision scale fraction"));
        push(result,O("name",get(table,"name"),"columns",items));
    }
    return O("types",apiWords(TYPES),"tables",result);
}

static int64_t dimension(J column,J next,const char *name,int64_t low,int64_t high){
    J value=get(next,name);
    require(adm_num(value,low,high),"invalid-fields");
    put(column,name,value);
    return num(value);
}

static J candidate(J before,J body){
    if(!apiIs(body,"change","type"))return before;
    J next=get(body,"next"),out=clone(before);
    const char *kind=adm_string(next,"type"),*display=kind;
    require(adm_in(kind,TYPES),"invalid-fields");
    put(out,"type",txt(kind));
    if(adm_in(kind,"tinyint smallint mediumint int bigint")){
        if(apiBool(get(next,"unsigned"))&&yes(get(next,"unsigned")))display=fmt("%s unsigned",kind);
    }else if(eq(kind,"bit"))display="bit(1)";
    else if(adm_in(kind,"tinytext text mediumtext longtext")){
        J sizes=O("tinytext",integer(255),"text",integer(65535),"mediumtext",integer(16777215),"longtext",integer(UINT32_MAX));
        put(out,"length",get(sizes,kind));
    }else if(adm_in(kind,"char varchar")){
        int64_t length=dimension(out,next,"length",1,UINT32_MAX);
        display=fmt("%s(%lld)",kind,(long long)length);
    }else if(eq(kind,"decimal")){
        int precision=(int)dimension(out,next,"precision",1,1000);
        int scale=(int)dimension(out,next,"scale",0,precision);
        display=fmt("decimal(%d,%d)",precision,scale);
    }else if(adm_in(kind,"datetime timestamp")){
        display=fmt("%s(%d)",kind,(int)dimension(out,next,"fraction",0,6));
    }
    put(out,"sqlType",txt(display));
    return out;
}

J adm_impact(J actor,const char *action,J body){
    adm_role(actor,"Admin",true);
    J metadata=decode(unseal(load("metadata")));
    if(eq(action,"impactOptions"))return impact_options(metadata);
    const char *table=adm_string(body,"table"),*change=adm_string(body,"change"),*column="";
    require(valid_name(table)&&adm_in(change,"dropTable dropColumn renameTable renameColumn allowNull requireValue type"),"invalid-fields");
    J entry=named(get(metadata,"tables"),table),proposal=obj();
    require(entry!=NULL,"invalid-source");
    if(!adm_in(change,"dropTable renameTable")){
        column=adm_string(body,"column");
        J before=named(get(entry,"columns"),column);
        require(valid_name(column)&&before,"invalid-source");
        proposal=candidate(before,body);
    }
    J models=rows(sql,"SELECT definition,status FROM ixl_objects WHERE definition IS NOT NULL ORDER BY object_key");
    J objects=obj(),reports=arr();
    each(models,i){
        J row=at(models,i),def=adm_decoded(row,"definition");
        J item=adm_describe(def,table,column,change,proposal);
        if(!item)continue;
        put(item,"state",get(row,"status"));
        put(objects,val(def,"key"),O("report",item,"definition",def));
        push(reports,item);
    }
    if(len(objects))adm_routes(objects);
    return O("objects",reports,"proposed",get(proposal,"sqlType"));
}
