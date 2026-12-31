#include "shape.h"
const char *cast_text(const char *s);
const char *local_id(J keys);

static const char *expression(Image *p,J field,bool wire){
    if(apiIs(field,"key","id"))return p->id;
    J args=expressions(p,field);
    const char *value=str(at(args,0)),*type=val(field,"type");
    if(get(field,"mapping"))return fmt("IF(%s IS NULL,NULL,%s)",value,local_id(args));
    if(wire){
        if(eq(type,"decimal"))return cast_text(value);
        if(eq(type,"date"))return fmt("DATE_FORMAT(%s,'%%Y-%%m-%%d')",value);
        if(eq(type,"datetime")){
            if(yes(get(field,"instant")))value=fmt("CAST(%s AT TIME ZONE '+00:00' AS DATETIME(6))",value);
            return fmt("DATE_FORMAT(%s,'%%Y-%%m-%%dT%%H:%%i:%%s.%%fZ')",value);
        }
        if(eq(type,"boolean"))return fmt("CAST(IF(%s IS NULL,NULL,IF(%s=0,'false','true')) AS JSON)",value,value);
    }
    return value;
}
static const char *data(Image *p,J keys){
    J terms=arr(),list=get(p->shape,"fields");
    each(list,i){
        J field=at(list,i);
        const char *key=val(field,"key");
        if(!keys||contains(keys,key))push(terms,txt(fmt("'%s',%s",key,expression(p,field,true))));
    }
    return fmt("JSON_OBJECT(%s)",join_text(terms,","));
}
static const char *view(Image *p){
    J s=p->shape,list=get(s,"fields");
    const char *collation=p->db->version<80017?"utf8mb4_bin":"utf8mb4_0900_bin";
    J cols=A(txt(fmt("%s COLLATE %s AS _scope",p->scope,collation)),txt(fmt("CAST(%s AS BINARY) AS _key",p->id)),
        txt(fmt("%s AS _data",data(p,NULL))));
    each(list,i){
        J f=at(list,i);
        push(cols,txt(fmt("%s AS %s",expression(p,f,false),quote(p->db,val(f,"key")))));
    }
    return fmt("CREATE OR REPLACE SQL SECURITY INVOKER VIEW %s AS SELECT %s FROM %s r%s",
        quote(p->db,fmt("ixl_src_%s",val(s,"key"))),join_text(cols,","),quote(p->db,val(s,"root")),p->joins);
}
static const char *capture(DB *db,J s,const char *table,const char *event){
    bool direct=apiIs(s,"root",table);
    Image old=project(db,s,table,"OLD","a",!eq(event,"INSERT"));
    Image now=project(db,s,table,"NEW","b",!eq(event,"DELETE"));
    const char *op=direct&&eq(event,"DELETE")?"delete":direct&&eq(event,"INSERT")?"create":"update";
    Image *result=eq(op,"delete")?&old:&now;
    const char *joins=result->joins,*anchor="(SELECT 1 AS anchor) AS r";
    J where=arr();
    if(!direct){
        anchor=fmt("%s r",quote(db,val(s,"root")));
        push(where,txt(fmt("(%s OR %s)",old.match,now.match)));
    }
    if(eq(op,"update")){
        joins=fmt("%s%s",old.joins,now.joins);
        push(where,txt(fmt("NOT (CAST(%s AS BINARY) <=> CAST(%s AS BINARY))",data(&old,NULL),data(&now,NULL))));
    }
    J keys=get(s,"expected");
    const char *expected=!eq(op,"create")&&len(keys)?data(&old,keys):"NULL";
    const char *stmt=fmt("INSERT INTO ixl_outbox(event_id,root_event_id,correlation_id,scope_id,object_key,origin_connection_id,local_key,operation,data,expected) "
        "SELECT UUID(),COALESCE(ctx.root_event_id,''),COALESCE(ctx.correlation_id,''),%s,'%s',ctx.origin_connection_id,%s,'%s',%s,%s FROM %s "
        "LEFT JOIN ixl_write_context ctx ON ctx.connection_id=CONNECTION_ID() AND ctx.scope_id=%s%s%s%s FOR SHARE",
        result->scope,val(s,"key"),result->id,op,data(result,NULL),expected,anchor,result->scope,joins,len(where)?" WHERE ":"",join_text(where," AND "));
    if(direct&&eq(event,"UPDATE")){
        J immutable=clone(get(s,"identity")),conditions=arr();
        if(*val(s,"tenant"))push(immutable,get(s,"tenant"));
        each(immutable,k){
            const char *name=quote(db,str(at(immutable,k)));
            push(conditions,txt(fmt("NOT (CAST(OLD.%s AS BINARY) <=> CAST(NEW.%s AS BINARY))",name,name)));
        }
        stmt=fmt("BEGIN IF %s THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='immutable-object-key'; END IF; %s; END",join_text(conditions," OR "),stmt);
    }
    return stmt;
}
J statements(DB *db,J s,bool external){
    if(mysql_legacy(db))return obj();
    const char *key=val(s,"key"),*evt=fmt("ixl_evt_%s",key);
    J result=O(evt,txt(fmt("CREATE OR REPLACE SQL SECURITY INVOKER VIEW %s AS SELECT * FROM ixl_outbox WHERE object_key='%s'",quote(db,evt),key)));
    if(external)return result;
    Image p=project(db,s,"","","v",true);
    put(result,fmt("ixl_src_%s",key),txt(view(&p)));
    J tables=get(s,"tables");
    const char *events[]={"INSERT","UPDATE","DELETE"};
    each(tables,i){
        const char *table=str(at(tables,i));
        for(int j=0;j<3;j++){
            void *m=mark();
            const char *event=events[j],*name=fmt("ixl_cap_%s_%zu_%c",key,i,*event);
            put(result,name,txt(fmt("CREATE TRIGGER %s AFTER %s ON %s FOR EACH ROW %s",quote(db,name),event,quote(db,table),capture(db,s,table,event))));
            release(m);
        }
    }
    return result;
}
