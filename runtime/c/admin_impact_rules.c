#include "shape.h"

const char *adm_severity(const char *left,const char *right){
    if(eq(left,"affected")||eq(right,"affected"))return "affected";
    return eq(left,"review")||eq(right,"review")?"review":"compatible";
}

static const char *classify(J field,const char *dependency,const char *change,J column){
    if(adm_in(change,"dropTable dropColumn renameTable renameColumn"))return "affected";
    if(eq(dependency,"identity"))return eq(change,"allowNull")?"affected":"review";
    if(eq(dependency,"relations"))return "review";
    if(eq(change,"allowNull"))return yes(get(field,"nullable"))?"compatible":"affected";
    if(eq(change,"requireValue"))return yes(get(field,"nullable"))&&*val(field,"target")?"affected":"compatible";
    if(eq(dependency,"calculation")){
        const char *kind=val(column,"type");
        bool text=apiIs(get(field,"calc"),"op","concat");
        return adm_in(kind,text?"char varchar tinytext text mediumtext longtext":"tinyint smallint mediumint int bigint decimal")?"review":"affected";
    }
    if(get(field,"mapping"))return "review";
    return type_compatible(clone(field),column,field)?"compatible":"affected";
}

static const char *path_name(J value){
    return apiArray(value)?fmt("%s.%s",str(at(value,0)),str(at(value,1))):str(value);
}

static const char *structure(J shape,const char *table,const char *column,bool *writes){
    if(!contains(get(shape,"tables"),table))return NULL;
    if(!*column)return "table";
    J links=get(shape,"links");
    *writes=apiIs(shape,"root",table);
    if((*writes&&contains(get(shape,"identity"),column))||apiIs(get(shape,"tenants"),table,column))return "identity";
    each(links,i){
        J link=at(links,i);
        if(apiIs(link,"table",table)){
            *writes=yes(get(link,"owned"));
            if(contains(get(link,"right"),column))return "relations";
        }
        if(apiIs(link,"parent",table)&&contains(get(link,"left"),column))return "relations";
    }
    return "";
}

static J operations(J def,J ratings,bool structural,bool mandatory){
    J ops=get(def,"operations"),names=apiWords("fields required filters sort expected expectedOnChange");
    J result=arr(),affected=apiKeys(ratings);
    apiEachObject(ops,key,rule){
        bool match=structural||(mandatory&&eq(key,"create"));
        each(names,i){
            if(len(apiIntersection(affected,get(rule,str(at(names,i)))))){match=true;break;}
        }
        if(match)push(result,txt(key));
    }
    return adm_sorted(result);
}

J adm_describe(J def,const char *table,const char *column,const char *change,J candidate){
    bool writes=false;
    J shape=shape_of(def);
    const char *dependency=structure(shape,table,column,&writes);
    if(!dependency)return NULL;
    bool structural=*dependency!=0;
    J create=apiOps(def,"create"),properties=get(def,"fields"),ratings=obj();
    bool mandatory=eq(change,"requireValue")&&create&&writes&&!get(candidate,"defaultValue")&&
        !yes(get(candidate,"generated"))&&!yes(get(candidate,"autoIncrement"))&&!structural;
    const char *level="compatible",*path=fmt("%s.%s",table,column);
    if(structural)level=classify(NULL,dependency,change,candidate);
    else{
        dependency="fields";
        each(properties,i){
            J field=at(properties,i);
            const char *name=val(field,"key"),*kind="fields";
            bool target=eq(path_name(binding(shape,field,"write")),path);
            if(target&&contains(get(create,"required"),name))mandatory=false;
            if(get(field,"calc")){
                J args=binding(shape,field,"args");
                bool match=false;
                each(args,j)if(eq(path_name(at(args,j)),path))match=true;
                if(!match)continue;
                dependency=kind="calculation";
            }else if(!target&&!eq(path_name(binding(shape,field,"read")),path))continue;
            const char *rating=classify(field,kind,change,candidate);
            put(ratings,name,txt(rating));
            level=adm_severity(level,rating);
        }
    }
    if(!structural&&!mandatory&&!len(ratings))return NULL;
    return O("object_key",get(def,"key"),"dependency",txt(dependency),"fields",ratings,
        "required",boolean(mandatory),"status",txt(mandatory?"affected":level),"connections",arr(),
        "operations",operations(def,ratings,structural,mandatory));
}
