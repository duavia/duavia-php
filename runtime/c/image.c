#include "shape.h"
const char *column(Image *p,const char *table,const char *key){
    const char *alias=val(p->aliases,table);
    require(*alias!=0,"missing-table");
    const char *value=fmt("%s.%s",alias,quote(p->db,key));
    if(eq(table,p->changing)){
        if(!p->present)return "NULL";
        if(*p->match)return fmt("IF(%s,%s,NULL)",p->match,value);
    }
    return value;
}
static const char *path_sql(Image *p,J value){
    J pair=path_parts(value);
    return column(p,str(at(pair,0)),str(at(pair,1)));
}
J expressions(Image *p,J field){
    J s=p->shape;
    if(get(field,"mapping")){
        const char *table=val(s,"root");
        J keys=get(s,"identity"),result=arr();
        if(!apiIs(field,"key","id")){
            J r=reference(s,field);
            table=val(r,"table");keys=get(r,"right");
        }
        each(keys,i){
            const char *key=str(at(keys,i));
            if(!eq(key,val(get(s,"tenants"),table)))push(result,txt(column(p,table,key)));
        }
        require(len(result)>0,"invalid-reference");
        return result;
    }
    J calc=get(field,"calc");
    if(!calc)return A(txt(path_sql(p,binding(s,field,"read"))));
    J args=binding(s,field,"args"),terms=arr();
    const char *op=val(calc,"op");
    each(args,i){
        const char *term=path_sql(p,at(args,i));
        if(apiIn(val(calc,"nulls"),"empty zero"))term=fmt("COALESCE(%s,%s)",term,apiIs(calc,"nulls","empty")?"''":"0");
        push(terms,txt(term));
    }
    require(len(terms)>0,"invalid-args");
    const char *sign=eq(op,"add")?"+":eq(op,"subtract")?"-":eq(op,"multiply")?"*":NULL;
    if(eq(op,"concat")){
        const char *d=dialect(p->db);
        if(eq(d,"sqlserver"))sign="+";
        else if(apiIn(d,"postgresql sqlite oracle"))sign="||";
        else return A(txt(fmt("CONCAT(%s)",join_text(terms,","))));
    }
    require(sign!=NULL,"invalid-operation");
    return A(txt(fmt("(%s)",join_text(terms,sign))));
}
const char *cast_text(const char *s){return fmt("CAST(%s AS CHAR CHARACTER SET utf8mb4)",s);}
const char *local_id(J keys){
    J terms=arr();
    each(keys,i)push(terms,txt(cast_text(str(at(keys,i)))));
    return cast_text(fmt("JSON_ARRAY(%s)",join_text(terms,",")));
}
Image project(DB *db,J s,const char *changing,const char *alias,const char *prefix,bool present){
    const char *table=val(s,"root");
    Image p={.db=db,.shape=s,.changing=changing,.present=present,.joins="",.match="",
        .aliases=O(table,txt(eq(table,changing)?alias:"r"))};
    J links=get(s,"links");
    each(links,i){
        J r=at(links,i),on=arr(),left=get(r,"left"),right=get(r,"right");
        const char *name=val(r,"table");
        const char *a=eq(name,changing)?alias:fmt("%s%zu",prefix,i+1);
        put(p.aliases,name,txt(a));
        each(left,k)push(on,txt(fmt("%s=%s.%s",column(&p,val(r,"parent"),str(at(left,k))),a,quote(db,str(at(right,k))))));
        const char *test=join_text(on," AND ");
        if(eq(name,changing))p.match=present?fmt("(%s)",test):"FALSE";
        else p.joins=fmt("%s%s JOIN %s %s ON %s",p.joins,(yes(get(r,"optional"))||*changing)?" LEFT":"",quote(db,name),a,test);
    }
    if(!eq(dialect(db),"mysql")||eq(prefix,"t"))return p;
    p.scope=*val(s,"tenant")?cast_text(column(&p,table,val(s,"tenant"))):"_utf8mb4'default'";
    J keys=arr(),identity=get(s,"identity");
    each(identity,i)push(keys,txt(column(&p,table,str(at(identity,i)))));
    p.id=local_id(keys);
    return p;
}
