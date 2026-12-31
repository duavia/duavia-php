#include "catalog.h"

J named(J items,const char *name){return adm_lookup(items,"name",name);}
J fields(J def){
    J result=obj(),items=get(def,"fields");
    each(items,i)put(result,val(at(items,i),"key"),at(items,i));
    return result;
}
J table_info(J result,const char *name,const char *engine){
    if(!valid_name(name)||!strncasecmp(name,"ixl_",4))return NULL;
    J table=O("name",txt(name),"engine",txt(engine),"columns",arr(),"indexes",arr(),"foreignKeys",arr(),"triggers",arr());
    push(result,table);
    return table;
}
void add_column(J table,J col){
    if(!valid_name(val(col,"name")))return;
    const char *extra=val(col,"extra");
    put(col,"generated",boolean(strstr(extra," GENERATED")||yes(get(col,"generated"))||apiIs(col,"generated","YES")));
    put(col,"autoIncrement",boolean(strstr(extra,"auto_increment")||yes(get(col,"autoIncrement"))));
    put(col,"nullable",boolean(yes(get(col,"nullable"))));
    if(has(col,"prec"))put(col,"precision",get(col,"prec"));
    json_object_object_del(col,"tbl");json_object_object_del(col,"extra");json_object_object_del(col,"prec");
    push(get(table,"columns"),col);
}
void add_index(J table,J name,J col,bool unique,bool partial){
    J indexes=get(table,"indexes"),idx=named(indexes,str(name));
    if(!idx){idx=O("columns",arr(),"name",name,"unique",boolean(unique));push(indexes,idx);}
    if(col)push(get(idx,"columns"),col);
    if(!col||partial)put(idx,"partial",boolean(true));
}
void add_foreign(J table,J name,J col,J target,J ref,J change,J remove,bool local){
    J keys=get(table,"foreignKeys"),item=named(keys,str(name));
    if(!item){
        item=O("name",name,"target",target,"local",boolean(local),"localSchema",boolean(local),
            "onUpdate",change,"onDelete",remove,"columns",arr(),"references",arr());
        push(keys,item);
    }
    push(get(item,"columns"),col);push(get(item,"references"),ref);
}
void add_trigger(J table,J name,J event,J timing){
    J triggers=get(table,"triggers");
    int n=1;
    each(triggers,i)if(apiIs(at(triggers,i),"event",str(event))&&apiIs(at(triggers,i),"timing",str(timing)))n++;
    push(triggers,O("name",name,"event",event,"timing",timing,"position",integer(n)));
}
J catalog(DB *db){
    J records=rows(db,"SELECT TABLE_NAME AS name,ENGINE AS engine FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE' ORDER BY TABLE_NAME");
    J tables=arr(),lookup=obj();
    each(records,i){
        J r=at(records,i),table=table_info(tables,val(r,"name"),val(r,"engine"));
        if(table)put(lookup,val(r,"name"),table);
    }
    const char *queries[]={
        "SELECT TABLE_NAME AS tbl,COLUMN_NAME AS name,DATA_TYPE AS type,COLUMN_TYPE AS sqlType,IS_NULLABLE AS nullable, CHARACTER_MAXIMUM_LENGTH AS length,NUMERIC_PRECISION AS prec,NUMERIC_SCALE AS scale,COLUMN_DEFAULT AS defaultValue, EXTRA AS extra,COLLATION_NAME AS collationName,DATETIME_PRECISION AS fraction FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME,ORDINAL_POSITION",
        "SELECT TABLE_NAME AS tbl,INDEX_NAME AS name,NON_UNIQUE AS nonunique,COLUMN_NAME AS col,SUB_PART AS prefixLength,IS_VISIBLE AS visibility FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME,INDEX_NAME,SEQ_IN_INDEX",
        "SELECT k.TABLE_NAME AS tbl,k.CONSTRAINT_NAME AS name,k.COLUMN_NAME AS col,k.REFERENCED_TABLE_NAME AS target, k.REFERENCED_COLUMN_NAME AS ref,r.UPDATE_RULE AS onUpdate,r.DELETE_RULE AS onDelete,k.REFERENCED_TABLE_SCHEMA=DATABASE() AS localSchema FROM information_schema.KEY_COLUMN_USAGE k JOIN information_schema.REFERENTIAL_CONSTRAINTS r ON r.CONSTRAINT_SCHEMA=k.CONSTRAINT_SCHEMA AND r.CONSTRAINT_NAME=k.CONSTRAINT_NAME AND r.TABLE_NAME=k.TABLE_NAME WHERE k.TABLE_SCHEMA=DATABASE() ORDER BY k.TABLE_NAME,k.CONSTRAINT_NAME,k.ORDINAL_POSITION",
        "SELECT EVENT_OBJECT_TABLE AS tbl,TRIGGER_NAME AS name,EVENT_MANIPULATION AS eventName,ACTION_TIMING AS timing,ACTION_ORDER AS sequenceNo FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE() ORDER BY EVENT_OBJECT_TABLE,ACTION_TIMING,EVENT_MANIPULATION,ACTION_ORDER"
    };
    for(int i=0;i<4;i++){
        J data=rows(db,queries[i]);
        each(data,k){
            J r=at(data,k),t=get(lookup,val(r,"tbl"));
            if(!t)continue;
            J name=get(r,"name"),col=get(r,"col");
            switch(i){
            case 0:add_column(t,r);break;
            case 1:add_index(t,name,col,!yes(get(r,"nonunique")),get(r,"prefixLength")||!apiIs(r,"visibility","YES"));break;
            case 2:add_foreign(t,name,col,get(r,"target"),get(r,"ref"),get(r,"onUpdate"),get(r,"onDelete"),yes(get(r,"localSchema")));break;
            case 3:add_trigger(t,name,get(r,"eventName"),get(r,"timing"));break;
            }
        }
    }
    return O("tables",tables,"dialect",txt("mysql"),"repeatableRead",boolean(true));
}
