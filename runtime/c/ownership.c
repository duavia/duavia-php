#include "partner.h"
#include "catalog.h"
#include "shape.h"

static bool exact_index(J table,const char *column){
    J indexes=get(table,"indexes");
    each(indexes,i){
        J index=at(indexes,i),columns=get(index,"columns");
        if(yes(get(index,"unique"))&&!yes(get(index,"partial"))&&len(columns)==1&&eq(str(at(columns,0)),column))return true;
    }
    return false;
}

static const char *lookup(DB *db,J metadata,J def,J spec,const char *name){
    J source=path_parts(get(spec,"source")),target=path_parts(get(spec,"lookup")),properties=get(def,"fields");
    each(properties,i)require(!apiIs(at(properties,i),"source",val(spec,"lookup")),"partner-owner");
    const char *from=str(at(source,0)),*local=str(at(source,1)),*table=str(at(target,0)),*label=str(at(target,1));
    J tables=get(metadata,"tables"),links=get(named(tables,from),"foreignKeys");
    const char *ref=NULL;
    each(links,i){
        J fk=at(links,i),columns=get(fk,"columns"),references=get(fk,"references");
        if(yes(get(fk,"localSchema"))&&apiIs(fk,"target",table)&&len(columns)==1&&eq(str(at(columns,0)),local)&&len(references)==1){
            require(!ref&&valid_name(str(at(references,0))),"partner-owner");
            ref=str(at(references,0));
        }
    }
    J entry=named(tables,table);
    require(ref&&exact_index(entry,ref)&&named(get(entry,"columns"),label),"partner-owner");
    if(get(config,"source"))db=source_db(get(config,"source"));
    const char *driver=dialect(db),*prefix="",*suffix=" LIMIT 2";
    if(eq(driver,"sqlserver")){prefix="TOP (2) ";suffix="";}
    if(eq(driver,"oracle"))suffix=" FETCH FIRST 2 ROWS ONLY";
    const char *query=fmt("SELECT %s%s AS owner_key,%s AS owner_label FROM %s WHERE %s=?%s",
        prefix,quote(db,ref),quote(db,label),quote(db,table),quote(db,label),suffix);
    J found=rows(db,query,txt(name));
    require(len(found)==1,"partner-owner");
    J row=normalize_row(at(found,0));
    require(apiIs(row,"owner_label",name),"partner-owner");
    return val(row,"owner_key");
}

J partner_owner(DB *db,J metadata,J def,J spec,const char *name){
    J properties=get(def,"fields"),internal=NULL;
    each(properties,i){
        J field=at(properties,i);
        if(yes(get(field,"internal"))){
            require(!internal,"partner-owner");
            internal=field;
        }
    }
    require(apiMap(spec)&&len(spec)==3&&apiString(get(spec,"source"))&&apiString(get(spec,"lookup")),"partner-owner");
    if(apiIs(spec,"mode","all")){
        require(!internal&&!*val(spec,"source")&&!*val(spec,"lookup"),"partner-owner");
        return NULL;
    }
    require(apiIs(spec,"mode","own")&&internal&&apiIs(internal,"key","duaviaOwner")&&
        *val(spec,"source")&&apiIs(internal,"source",val(spec,"source")),"partner-owner");
    const char *value=*val(spec,"lookup")?lookup(db,metadata,def,spec,name):name;
    require(apiPattern("^\\S(?:.*\\S)?$",value),"partner-owner");
    J owner=txt(value);
    if(apiIs(internal,"type","integer")){
        require(apiPattern("^-?(?:0|[1-9][0-9]*)$",value),"partner-owner");
        owner=decode(value);
        require(apiInt(owner)&&eq(str(owner),value),"partner-owner");
    }
    apiValidate(internal,owner);
    return O("field",txt("duaviaOwner"),"op",txt("eq"),"value",owner);
}
