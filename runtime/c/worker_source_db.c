#include "worker.h"
#include <libpq-fe.h>
#include <sqlite3.h>
#include <sys/stat.h>

J w_odbc_query(DB *,const char *,J,int64_t *);
void w_odbc_transaction(DB *,const char *);
void w_odbc_open(DB *,J);
void w_odbc_close(DB *);

static void pg_open(DB *db,J cfg){
    const char *names[]={"host","port","dbname","user","password","sslmode","connect_timeout","options","sslrootcert",NULL};
    const char *ca=V(cfg,"ca"),*path=NULL;
    if(*ca){
        const char *file=fmt("pg-%s.pem",md5hex(ca,strlen(ca)));
        if(!exists(file))save(file,ca);
        path=fmt("%s/%s",home,file);
    }
    const char *values[]={V(cfg,"host"),V(cfg,"port"),V(cfg,"database"),V(cfg,"user"),V(cfg,"password"),
        "verify-full","8","-c timezone=UTC -c statement_timeout=60000",path,NULL};
    db->conn=PQconnectdbParams(names,values,0);
    w_require(db->conn&&PQstatus(db->conn)==CONNECTION_OK,503,"source-connect");
}

static J pg_query(DB *db,const char *q,J args,int64_t *affected){
    size_t n=len(args),i=0;
    char *query=alloc(strlen(q)+n*16+1),*p=query;
    const char **values=alloc((n+1)*sizeof(*values));
    for(;*q;q++){
        if(*q!='?'){*p++=*q;continue;}
        require(i<n,"source-bind");
        values[i]=at(args,i)?str(at(args,i)):NULL;
        p+=sprintf(p,"$%zu",++i);
    }
    *p=0;
    require(i==n,"source-bind");
    PGresult *res=PQexecParams(db->conn,query,(int)n,NULL,values,NULL,NULL,0);
    w_require(res!=NULL,503,"source-query");
    ExecStatusType state=PQresultStatus(res);
    if(state!=PGRES_TUPLES_OK&&state!=PGRES_COMMAND_OK){
        const char *code=PQresultErrorField(res,PG_DIAG_SQLSTATE);
        int status=code&&strncmp(code,"23",2)==0?409:503;
        PQclear(res);
        fail(status,"source-query");
    }
    J result=arr();
    for(int r=0;r<PQntuples(res);r++){
        J row=obj();
        for(int j=0;j<PQnfields(res);j++){
            J value=NULL;
            if(!PQgetisnull(res,r,j)){
                const char *raw=PQgetvalue(res,r,j);
                if(PQftype(res,j)==17){
                    size_t size=0;
                    unsigned char *buf=PQunescapeBytea((const unsigned char *)raw,&size);
                    if(!buf){PQclear(res);fail(503,"source-bytes");}
                    value=bytes(buf,size);
                    PQfreemem(buf);
                }else if(PQftype(res,j)==16)value=boolean(eq(raw,"t"));
                else value=txt(raw);
            }
            put(row,PQfname(res,j),value);
        }
        push(result,row);
    }
    if(affected)*affected=strtoll(PQcmdTuples(res),NULL,10);
    PQclear(res);
    return result;
}

static J sqlite_query(DB *db,const char *q,J args,int64_t *affected){
    sqlite3_stmt *stmt=NULL;
    w_require(sqlite3_prepare_v2(db->conn,q,-1,&stmt,NULL)==SQLITE_OK,503,"source-query");
    if((size_t)sqlite3_bind_parameter_count(stmt)!=len(args)){
        sqlite3_finalize(stmt); fail(422,"source-bind");
    }
    each(args,i){
        J v=at(args,i);
        int code=!v?sqlite3_bind_null(stmt,i+1):
            json_object_is_type(v,json_type_boolean)?sqlite3_bind_int(stmt,i+1,yes(v)):
            sqlite3_bind_text(stmt,i+1,str(v),-1,SQLITE_TRANSIENT);
        if(code!=SQLITE_OK){sqlite3_finalize(stmt);fail(422,"source-bind");}
    }
    J result=arr();
    int rc;
    while((rc=sqlite3_step(stmt))==SQLITE_ROW){
        J row=obj();
        for(int i=0;i<sqlite3_column_count(stmt);i++){
            const void *value=sqlite3_column_text(stmt,i);
            put(row,sqlite3_column_name(stmt,i),value?bytes(value,sqlite3_column_bytes(stmt,i)):NULL);
        }
        push(result,row);
    }
    sqlite3_finalize(stmt);
    w_require(rc==SQLITE_DONE,rc==SQLITE_CONSTRAINT?409:503,"source-query");
    if(affected)*affected=sqlite3_changes(db->conn);
    db->last=sqlite3_last_insert_rowid(db->conn);
    return result;
}

void external_close(void *ptr){
    DB *db=ptr;
    if(!db->conn)return;
    if(eq(db->driver,"postgresql"))PQfinish(db->conn);
    else if(eq(db->driver,"sqlite"))sqlite3_close(db->conn);
    else w_odbc_close(db);
    db->conn=NULL;
}

DB *source_db(J cfg){
    if(B(cfg,"internal"))return connect_db(cfg,cfg);
    if(S(cfg,"driver","mysql")||S(cfg,"driver","mariadb"))return connect_db(cfg,cfg);
    DB *db=alloc(sizeof(*db));
    *db=(DB){.driver=copy(V(cfg,"driver"))};
    if(eq(db->driver,"postgresql")||eq(db->driver,"sqlite"))defer(external_close,db);
    if(eq(db->driver,"postgresql"))pg_open(db,cfg);
    else if(eq(db->driver,"sqlite")){
        sqlite3 *conn=NULL;
        int code=sqlite3_open_v2(V(cfg,"database"),&conn,SQLITE_OPEN_READWRITE,NULL);
        db->conn=conn;
        w_require(code==SQLITE_OK,503,"source-connect");
        sqlite3_busy_timeout(conn,8000);
        sqlite_query(db,"PRAGMA trusted_schema=OFF",NULL,NULL);
        sqlite_query(db,"PRAGMA foreign_keys=ON",NULL,NULL);
    }else{
        require(eq(db->driver,"sqlserver")||eq(db->driver,"mysql-odbc")||eq(db->driver,"oracle"),"source-driver");
        w_odbc_open(db,cfg);
    }
    return db;
}

J external_query(DB *db,const char *query,J args,int64_t *affected){
    if(eq(db->driver,"postgresql"))return pg_query(db,query,args,affected);
    if(eq(db->driver,"sqlite"))return sqlite_query(db,query,args,affected);
    return w_odbc_query(db,query,args,affected);
}

void external_transaction(DB *db,const char *verb){
    if(eq(db->driver,"postgresql")||eq(db->driver,"sqlite")){
        if(eq(db->driver,"sqlite")&&eq(verb,"BEGIN"))verb="BEGIN IMMEDIATE";
        external_query(db,verb,NULL,NULL);
    }else w_odbc_transaction(db,verb);
}
