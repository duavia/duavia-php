#include "service.h"
#include <mysql.h>
#include <stdarg.h>
#include <ctype.h>
#include <errno.h>

DB *sql,*dml;
J config;
static void disconnect(void *conn){mysql_close(conn);}
static void db_error(MYSQL *db,const char *reason){
    unsigned code=mysql_errno(db);
    if(code==1045)fail(422,eq(reason,"database-unavailable")?"invalid-credentials":"source-credentials");
    if(code==1062||code==1451||code==1452)fail(409,"constraint");
    if(code==1205||code==1213)fail(409,"conflict");
    fprintf(stderr,"Duavia mysql %u\n",code);
    fail(503,reason);
}
DB *connect_db(J cfg,J login){
    int version=(int)num(get(cfg,"mysqlVersion"));
    const char *socket_path=mysql_socket_path(cfg);
    if(*val(cfg,"mysqlDsn")){
        J input=O("dsn",get(cfg,"mysqlDsn"),
            "user",get(login,"user"),"password",get(login,"password"));
        DB *link=alloc(sizeof *link);
        *link=(DB){.driver="mysql-odbc",.managed=true};
        w_odbc_open(link,input);
        const char *name=val(cfg,"database");
        require(*name&&strlen(name)<=57&&strspn(name,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")==strlen(name),"mysql-host");
        if(login!=get(cfg,"cdc"))execute(link,fmt("USE `%s`",name));
        if(version)mysql_session(link,version);
        return link;
    }
    DB *db=alloc(sizeof *db);
    db->managed=!has(cfg,"driver")||yes(get(cfg,"internal"));
    const char *reason=db->managed?"database-unavailable":"source-connect";
    MYSQL *conn=mysql_init(NULL);
    if(!conn)fail(503,"mysql");
    defer(disconnect,conn);
    const char *ca=val(cfg,"mysqlCa");
    if(!*ca)ca=val(cfg,"ca");
    if(!socket_path&&*ca){
        char *name=fmt("ca-%s.pem",md5hex(ca,strlen(ca)));
        if(!exists(name))save(name,ca);
        if(mysql_options(conn,MYSQL_OPT_SSL_CA,fmt("%s/%s",home,name)))db_error(conn,reason);
    }
    unsigned timeout=8,wait=270,protocol=socket_path?MYSQL_PROTOCOL_SOCKET:MYSQL_PROTOCOL_TCP;
    my_bool enabled=!socket_path;
    if(mysql_options(conn,MYSQL_OPT_PROTOCOL,&protocol)||mysql_options(conn,MYSQL_OPT_CONNECT_TIMEOUT,&timeout)||
       mysql_options(conn,MYSQL_OPT_READ_TIMEOUT,&wait)||
       mysql_options(conn,MYSQL_OPT_SSL_ENFORCE,&enabled)||
       mysql_options(conn,MYSQL_OPT_SSL_VERIFY_SERVER_CERT,&enabled)||
       mysql_options(conn,MYSQL_SET_CHARSET_NAME,version>=50503?"utf8mb4":"utf8"))db_error(conn,reason);
    if(!mysql_real_connect(conn,socket_path?"localhost":val(cfg,"host"),val(login,"user"),val(login,"password"),
        login==get(cfg,"cdc")?NULL:val(cfg,"database"),socket_path?0:(unsigned)num(get(cfg,"port")),
        socket_path,socket_path?0:CLIENT_SSL))db_error(conn,socket_path&&mysql_errno(conn)==2002?"mysql-socket":reason);
    if(!socket_path&&!mysql_get_ssl_cipher(conn))fail(503,db->managed?"mysql-tls":"source-tls");
    db->driver=eq(val(cfg,"driver"),"mariadb")?"mariadb":"mysql";
    db->conn=conn;
    mysql_session(db,version?version:(int)mysql_get_server_version(conn));
    return db;
}
void reload_config(void){
    if(!exists("config"))return;
    config=decode(unseal(load("config")));
    if(!config)fail(503,"invalid-config");
    sql=connect_db(config,get(config,"runtime"));
    dml=connect_db(config,get(config,"dml"));
}
void configure(J cfg){
    sql=connect_db(cfg,get(cfg,"runtime"));
    dml=connect_db(cfg,get(cfg,"dml"));
    config=cfg;
    save("config",seal(json(cfg)));
}
const char *dialect(DB *db){return db->driver;}
bool valid_name(const char *s){
    if(!s||!isalpha((unsigned char)*s)||strlen(s)>64)return false;
    for(;*s;s++)if(!isalnum((unsigned char)*s)&&*s!='_')return false;
    return true;
}
bool valid_key(const char *s){
    if(!valid_name(s)||strlen(s)>38)return false;
    for(;*s;s++)if(isupper((unsigned char)*s))return false;
    return true;
}
const char *quote(DB *db,const char *name){
    require(valid_name(name),"invalid-name");
    const char *d=dialect(db);
    if(eq(d,"sqlserver"))return fmt("[%s]",name);
    return fmt(eq(d,"mariadb")||!strncmp(d,"mysql",5)?"`%s`":"\"%s\"",name);
}
static bool native(DB *db){return eq(db->driver,"mysql")||eq(db->driver,"mariadb");}
static void tx(DB *db,const char *verb){
    if(!native(db))external_transaction(db,verb);
    else if(mysql_query(db->conn,verb))db_error(db->conn,db->managed?"database-unavailable":"source-transaction");
    db->active=eq(verb,"BEGIN");
}
void begin(DB *db){if(db->active)fail(409,"active-transaction");tx(db,"BEGIN");}
void rollback(DB *db){
    if(!db)return;
    db->wakes=0;
    if(db->active)tx(db,"ROLLBACK");
}
void commit(DB *db){
    tx(db,"COMMIT");
    if(db->wakes)wake_post(db->wakes);
    db->wakes=0;
}
int64_t insert_id(DB *db){return db->last;}

static const char *placeholder(const char *s){
    int quote_char=0;
    for(;*s;s++){
        if(!quote_char&&*s=='?')return s;
        if(!quote_char&&strchr("\"'`",*s))quote_char=*s;
        else if(quote_char==*s)quote_char=0;
        else if(quote_char&&*s=='\\'&&s[1])s++;
    }
    return NULL;
}
static J args_list(const char *q,va_list args){
    J result=arr();
    while((q=placeholder(q))){push(result,va_arg(args,J));q++;}
    return result;
}
static char *bind_query(DB *db,const char *q,J args){
    size_t max=strlen(q)+1;
    each(args,i)max+=22+2*len(at(args,i))+strlen(str(at(args,i)));
    char *result=alloc(max),*w=result;
    each(args,i){
        const char *p=placeholder(q);
        require(p!=NULL,"parameter-count");
        memcpy(w,q,p-q);w+=p-q;q=p+1;
        J v=at(args,i);
        if(!v)w+=sprintf(w,"NULL");
        else if(json_object_is_type(v,json_type_string)){
            const char *s=str(v);
            const char *charset=db->version>=50503?"_utf8mb4 ":db->version>=40100?"_utf8 ":"";
            w+=sprintf(w,"%sX'",charset);
            for(size_t k=0;k<len(v);k++)w+=sprintf(w,"%02x",(unsigned char)s[k]);
            *w++='\'';
        }else{
            require(json_object_is_type(v,json_type_boolean)||json_object_is_type(v,json_type_int)||json_object_is_type(v,json_type_double),"parameter-type");
            w+=sprintf(w,"%s",json(v));
        }
    }
    require(!placeholder(q),"parameter-count");strcpy(w,q);
    return result;
}
static J row_value(MYSQL_FIELD *field,const char *s,size_t n){
    if(!s)return NULL;
    switch(field->type){
    case MYSQL_TYPE_TINY:case MYSQL_TYPE_SHORT:case MYSQL_TYPE_INT24:case MYSQL_TYPE_LONG:case MYSQL_TYPE_LONGLONG:
        if(field->flags&UNSIGNED_FLAG)return own(json_object_new_uint64(strtoull(s,NULL,10)));
        return integer(strtoll(s,NULL,10));
    case MYSQL_TYPE_DOUBLE:case MYSQL_TYPE_FLOAT:return own(json_object_new_double(strtod(s,NULL)));
    default:return bytes(s,n);
    }
}
static void drain(MYSQL *db,const char *reason){
    int status;
    while((status=mysql_next_result(db))==0){
        MYSQL_RES *res=mysql_store_result(db);
        if(res)mysql_free_result(res);
        else if(mysql_field_count(db))db_error(db,reason);
    }
    if(status>0)db_error(db,reason);
}
static J run(DB *db,const char *q,J args,int64_t *affected){
    if(!db)fail(503,"setup-required");
    if(db->managed&&db->version)q=mysql_statement(db,q,&args);
    if(db->managed&&eq(db->driver,"mysql-odbc"))return external_query(db,bind_query(db,q,args),NULL,affected);
    if(!native(db))return external_query(db,q,args,affected);
    MYSQL *conn=db->conn;
    const char *reason=db->managed?"database-unavailable":"source-query";
    if(mysql_query(conn,bind_query(db,q,args)))db_error(conn,reason);
    MYSQL_RES *res=mysql_store_result(conn);
    db->last=(int64_t)mysql_insert_id(conn);
    if(affected)*affected=(int64_t)mysql_affected_rows(conn);
    J out=arr();
    if(!res){if(mysql_field_count(conn))db_error(conn,reason);drain(conn,reason);return out;}
    MYSQL_ROW row;
    MYSQL_FIELD *cols=mysql_fetch_fields(res);
    while((row=mysql_fetch_row(res))){
        unsigned long *sizes=mysql_fetch_lengths(res);
        J item=obj();
        for(unsigned k=0;k<mysql_num_fields(res);k++)put(item,cols[k].name,row_value(&cols[k],row[k],sizes[k]));
        push(out,item);
    }
    mysql_free_result(res);
    drain(conn,reason);
    return out;
}
J query_args(DB *db,const char *q,J args){int64_t n;return run(db,q,args,&n);}
int64_t exec_args(DB *db,const char *q,J args){int64_t n=0;run(db,q,args,&n);return n;}
#define PARAMS va_list ap;va_start(ap,q);J args=args_list(q,ap);va_end(ap)
J rows(DB *db,const char *q,...){PARAMS;return query_args(db,q,args);}
J one(DB *db,const char *q,...){PARAMS;return at(query_args(db,q,args),0);}
int64_t execute(DB *db,const char *q,...){PARAMS;return exec_args(db,q,args);}
