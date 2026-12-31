#include "catalog.h"
static J lookup(J items,const char *name){
    each(items,i)if(!strcasecmp(val(at(items,i),"name"),name))return at(items,i);
    return NULL;
}
static void sqlite_links(DB *db,J tables){
    each(tables,i){
        J t=at(tables,i),keys=rows(db,fmt("PRAGMA main.foreign_key_list(%s)",quote(db,val(t,"name"))));
        each(keys,k){
            J r=at(keys,k),target=lookup(tables,val(r,"table")),ref=get(r,"to");
            J source=lookup(get(t,"columns"),val(r,"from"));
            if(!source)continue;
            if(target){
                if(!ref)ref=at(get(named(get(target,"indexes"),"PRIMARY"),"columns"),num(get(r,"seq")));
                else ref=get(lookup(get(target,"columns"),str(ref)),"name");
            }
            add_foreign(t,txt(fmt("fk_%s",val(r,"id"))),get(source,"name"),target?get(target,"name"):get(r,"table"),
                ref,get(r,"on_update"),get(r,"on_delete"),target&&ref);
        }
    }
    J triggers=rows(db,"SELECT tbl_name,name,sql FROM main.sqlite_schema WHERE type='trigger' ORDER BY tbl_name,name");
    each(triggers,i){
        J r=at(triggers,i),t=lookup(tables,val(r,"tbl_name"));
        if(!t)continue;
        const char *timing="BEFORE";
        char *code=copy(val(r,"sql"));
        for(char *p=code;*p;p++)*p=(char)toupper((unsigned char)*p);
        for(char *p=code;*p;){
            if(strchr("\"'`[",*p)){
                char end=*p=='['?']':*p;
                p++;while(*p&&*p!=end)p++;
                if(*p)p++;
            }else if(!strncmp(p,"--",2))p+=strcspn(p,"\n");
            else if(!strncmp(p,"/*",2)&&strstr(p+2,"*/"))p=strstr(p+2,"*/")+2;
            else if(isalpha((unsigned char)*p)){
                size_t n=strspn(p,"ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789");
                const char *s=fmt("%.*s",(int)n,p);
                if(apiIn(s,"AFTER BEFORE"))timing=s;
                if(eq(s,"INSTEAD"))timing="INSTEAD OF";
                if(apiIn(s,"UPDATE INSERT DELETE")){add_trigger(t,get(r,"name"),txt(s),txt(timing));break;}
                p+=n;
            }else p++;
        }
    }
}
J sqlite_tables(DB *db){
    J data=rows(db,"SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"),tables=arr();
    each(data,i){
        const char *name=val(at(data,i),"name");
        if(!strncmp(name,"sqlite_",7))continue;
        J t=table_info(tables,name,"SQLite");
        if(!t)continue;
        J cols=rows(db,fmt("PRAGMA table_xinfo(%s)",quote(db,name))),pk=obj();
        each(cols,k){
            J col=at(cols,k);
            int n=(int)num(get(col,"pk"));
            if(n)put(pk,val(col,"pk"),get(col,"name"));
            source_column(t,O("name",get(col,"name"),"declaration",get(col,"type"),"nullable",boolean(!n&&!yes(get(col,"notnull"))),
                "defaultvalue",get(col,"dflt_value"),"generated",boolean(num(get(col,"hidden"))!=0),
                "autoincrement",boolean(n==1&&!strcasecmp(val(col,"type"),"integer"))));
        }
        for(size_t j=1;j<=len(pk);j++)add_index(t,txt("PRIMARY"),get(pk,fmt("%zu",j)),true,false);
        J indexes=rows(db,fmt("PRAGMA index_list(%s)",quote(db,name)));
        each(indexes,j){
            J idx=at(indexes,j);
            if(apiIs(idx,"origin","pk"))continue;
            J keys=rows(db,"SELECT name FROM pragma_index_info(?) ORDER BY seqno",get(idx,"name"));
            each(keys,k)add_index(t,get(idx,"name"),get(at(keys,k),"name"),yes(get(idx,"unique")),yes(get(idx,"partial")));
        }
    }
    sqlite_links(db,tables);
    return tables;
}
