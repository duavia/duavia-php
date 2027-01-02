#include "catalog.h"

static char *lowercase(const char *s){
    char *result=copy(s);
    for(char *p=result;*p;p++)*p=(char)tolower((unsigned char)*p);
    return result;
}
J normalize_row(J row){
    J result=obj();
    apiEachObject(row,k,v){put(result,lowercase(k),v);}
    return result;
}
void source_column(J table,J r){
    char *raw=lowercase(val(r,"declaration"));
    char *base=copy(raw);
    base[strcspn(base,"( \t")]=0;
    const char *kind=*base?base:"text";
    const char *aliases[][2]={{"int2","smallint"},{"int4","int"},{"int8","bigint"},{"integer","bigint"},
        {"number","decimal"},{"numeric","decimal"},{"varchar2","varchar"},{"nvarchar2","varchar"},{"nvarchar","varchar"},
        {"character","varchar"},{"clob","text"},{"datetime2","datetime"},{"datetimeoffset","timestamp"},
        {"timestamptz","timestamp"},{"nchar","char"},{"bool","bit"},{"boolean","bit"},{NULL,NULL}};
    for(int i=0;aliases[i][0];i++)if(eq(kind,aliases[i][0])){kind=aliases[i][1];break;}
    char *open=strchr(raw,'(');
    int size=0,scale=0;
    if(open)sscanf(open+1,"%d,%d",&size,&scale);
    if((apiIn(kind,"varchar char")||strstr(kind,"text"))&&num(get(r,"length"))<1){
        int64_t n=size>0?size:eq(kind,"tinytext")?255:eq(kind,"text")?65535:
            eq(kind,"mediumtext")?16777215:eq(kind,"longtext")?4294967295LL:2147483647;
        put(r,"length",integer(n));
    }
    if(eq(kind,"decimal")&&!get(r,"prec")&&open){put(r,"prec",integer(size));put(r,"scale",integer(scale));}
    if(apiIn(kind,"datetime timestamp")&&!get(r,"fraction"))put(r,"fraction",integer(size));
    if(eq(kind,"bit")&&!open)raw="bit(1)";
    put(r,"type",txt(kind));put(r,"sqlType",txt(raw));
    put(r,"defaultValue",get(r,"defaultvalue"));
    put(r,"autoIncrement",boolean(yes(get(r,"autoincrement"))));
    json_object_object_del(r,"declaration");json_object_object_del(r,"defaultvalue");json_object_object_del(r,"autoincrement");
    const char *numbers[]={"length","prec","scale","fraction",NULL};
    for(int i=0;numbers[i];i++)if(get(r,numbers[i]))put(r,numbers[i],integer(num(get(r,numbers[i]))));
    add_column(table,r);
}
static J relational(DB *db,const char *d){
    J records=rows(db,qColumns(d)),result=arr(),lookup=obj();
    each(records,i){
        J r=normalize_row(at(records,i));
        const char *name=val(r,"tbl");
        J t=get(lookup,name);
        if(!t){
            t=table_info(result,name,d);
            if(!t)continue;
            put(lookup,name,t);
        }
        if(eq(d,"oracle")){
            put(r,"nullable",boolean(apiIs(r,"nullable","Y")));put(r,"fraction",get(r,"scale"));
        }
        if(eq(d,"postgresql")&&apiIs(r,"declaration","timestamp"))put(r,"declaration",txt("datetime"));
        if(eq(d,"sqlserver")&&!strcasecmp(val(r,"declaration"),"timestamp"))put(r,"declaration",txt("rowversion"));
        source_column(t,r);
    }
    J indexes=rows(db,qIndexes(d));
    each(indexes,i){
        J r=normalize_row(at(indexes,i)),t=get(lookup,val(r,"tbl"));
        if(t)add_index(t,get(r,"name"),get(r,"col"),yes(get(r,"is_unique"))||apiIs(r,"is_unique","UNIQUE"),yes(get(r,"partial")));
    }
    source_links(db,d,lookup,true,true);
    return result;
}
static void create_receipts(DB *db,const char *ddl){
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        if(apiIn(error_code,"source-query source-statement"))fail(error_status,"source-receipt");
        fail(error_status,error_code);
    }
    execute(db,ddl);
    handler=old;
}
J source_catalog(J cfg,bool install){
    DB *db=source_db(cfg);
    const char *d=val(cfg,"driver"),*kind="TEXT",*suffix="";
    J tables;
    if(apiIn(d,"mysql mysql-odbc mariadb")){
        tables=mysql_tables(db);kind="LONGTEXT";suffix=" ENGINE=InnoDB";
        if(eq(d,"mysql-odbc")){
            d="mysql";
            if(!strncmp(val(normalize_row(one(db,"SELECT VERSION() AS v")),"v"),"4.0.",4))suffix=" TYPE=InnoDB";
        }
    }else if(eq(d,"sqlite"))tables=sqlite_tables(db);
    else{
        tables=relational(db,d);
        if(eq(d,"oracle"))kind="CLOB";
        if(eq(d,"sqlserver"))kind="varchar(max)";
    }
    J result=O("tables",tables,"dialect",txt(d),"repeatableRead",boolean(true));
    if(yes(get(cfg,"writes"))&&!yes(get(cfg,"internal"))&&!exists("source-installed")&&!exists("config")){
        char *ddl=fmt("CREATE TABLE ixl_receipts (request_id VARCHAR(96) PRIMARY KEY, payload %s NOT NULL)%s",kind,suffix);
        if(install)create_receipts(db,ddl);else put(result,"ddl",txt(ddl));
    }
    return result;
}
