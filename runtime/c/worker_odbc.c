#include "worker.h"
#include <sql.h>
#include <sqlext.h>
#include <ctype.h>

typedef struct{SQLHENV env;SQLHDBC handle;} SourceODBC;

static char *escaped(const char *v){
    char *a=alloc(2*strlen(v)+3),*p=a;
    *p++='{';
    for(;*v;v++){*p++=*v;if(*v=='}')*p++='}';}
    *p++='}';*p=0;
    return a;
}

void w_odbc_close(DB *db){
    SourceODBC *odbc=db->conn;
    if(odbc->handle){
        if(db->active)SQLEndTran(SQL_HANDLE_DBC,odbc->handle,SQL_ROLLBACK);
        SQLDisconnect(odbc->handle);
        SQLFreeHandle(SQL_HANDLE_DBC,odbc->handle);
    }
    if(odbc->env)SQLFreeHandle(SQL_HANDLE_ENV,odbc->env);
}

static SQLINTEGER diagnostic(DB *db,SQLSMALLINT type,SQLHANDLE handle,SQLCHAR state[6]){
    SQLCHAR note[256];
    SQLINTEGER native=0;
    SQLGetDiagRec(type,handle,1,state,&native,note,sizeof note,NULL);
    if(type==SQL_HANDLE_STMT)SQLFreeHandle(type,handle);
    if(native==1045||!strncmp((char *)state,"28",2))
        fail(422,db->managed?"invalid-credentials":"source-credentials");
    return native;
}

void w_odbc_open(DB *db,J cfg){
    SourceODBC *c=alloc(sizeof(*c));
    *c=(SourceODBC){0};
    db->conn=c;
    defer(external_close,db);
    w_require(SQL_SUCCEEDED(SQLAllocHandle(SQL_HANDLE_ENV,SQL_NULL_HANDLE,&c->env))&&
        SQL_SUCCEEDED(SQLSetEnvAttr(c->env,SQL_ATTR_ODBC_VERSION,(SQLPOINTER)SQL_OV_ODBC3,0))&&
        SQL_SUCCEEDED(SQLAllocHandle(SQL_HANDLE_DBC,c->env,&c->handle)),503,"source-odbc");
    SQLSetConnectAttr(c->handle,SQL_LOGIN_TIMEOUT,(SQLPOINTER)8,0);
    SQLRETURN rc;
    if(eq(db->driver,"oracle")){
        const char *host=V(cfg,"host"),*name=V(cfg,"database");
        require(!strpbrk(host,"()=;{}")&&!strpbrk(name,"()=;{}")&&I(cfg,"port")>0,"source-address");
        const char *connect=fmt("DRIVER={Oracle};DBQ=(DESCRIPTION=(ADDRESS=(PROTOCOL=TCPS)(HOST=%s)(PORT=%d))"
            "(CONNECT_DATA=(SERVICE_NAME=%s))(SECURITY=(SSL_SERVER_DN_MATCH=YES)));UID=%s;PWD=%s;",
            host,I(cfg,"port"),name,escaped(V(cfg,"user")),escaped(V(cfg,"password")));
        rc=SQLDriverConnect(c->handle,NULL,(SQLCHAR *)connect,SQL_NTS,NULL,0,NULL,SQL_DRIVER_NOPROMPT);
    }else if(*V(cfg,"user")){
        rc=SQLConnect(c->handle,(SQLCHAR *)V(cfg,"dsn"),SQL_NTS,(SQLCHAR *)V(cfg,"user"),SQL_NTS,
            (SQLCHAR *)V(cfg,"password"),SQL_NTS);
    }else{
        rc=SQLConnect(c->handle,(SQLCHAR *)V(cfg,"dsn"),SQL_NTS,NULL,0,NULL,0);
    }
    if(!SQL_SUCCEEDED(rc)){
        SQLCHAR state[6]={0};
        diagnostic(db,SQL_HANDLE_DBC,c->handle,state);
        if(eq((char *)state,"IM002")||eq((char *)state,"IM003"))
            fail(503,db->managed?"mysql-dsn":"source-odbc");
        fail(503,db->managed?"database-unavailable":"source-connect");
    }
}

void w_odbc_transaction(DB *db,const char *verb){
    SourceODBC *c=db->conn;
    if(!eq(verb,"BEGIN")){
        SQLRETURN rc=SQLEndTran(SQL_HANDLE_DBC,c->handle,eq(verb,"COMMIT")?SQL_COMMIT:SQL_ROLLBACK);
        w_require(SQL_SUCCEEDED(rc),503,db->managed?"database-unavailable":"source-commit");
    }
    SQLPOINTER mode=eq(verb,"BEGIN")?(SQLPOINTER)SQL_AUTOCOMMIT_OFF:(SQLPOINTER)SQL_AUTOCOMMIT_ON;
    w_require(SQL_SUCCEEDED(SQLSetConnectAttr(c->handle,SQL_ATTR_AUTOCOMMIT,mode,0)),503,
        db->managed?"database-unavailable":"source-transaction");
}

static void check_stmt(DB *db,SQLHSTMT stmt,SQLRETURN rc){
    if(SQL_SUCCEEDED(rc))return;
    SQLCHAR state[6]={0};
    SQLINTEGER native=diagnostic(db,SQL_HANDLE_STMT,stmt,state);
    if(native==1062||native==1451||native==1452)fail(409,"constraint");
    if(native==1205||native==1213)fail(409,"conflict");
    if(native==1466||native==1555||native==8180||native==8181)fail(409,"cdc-retention");
    fail(!strncmp((char *)state,"23",2)?409:503,db->managed?"database-unavailable":"source-query");
}

static J data_value(DB *db,SQLHSTMT stmt,int column,bool binary){
    char buf[8192];
    SQLLEN size;
    struct printbuf *p=printbuf_new();
    require(p!=NULL,"source-memory");
    for(;;){
        SQLRETURN rc=SQLGetData(stmt,column,binary?SQL_C_BINARY:SQL_C_CHAR,buf,sizeof buf,&size);
        if(rc==SQL_NO_DATA)break;
        if(!SQL_SUCCEEDED(rc)){printbuf_free(p);check_stmt(db,stmt,rc);}
        if(size==SQL_NULL_DATA){printbuf_free(p);return NULL;}
        size_t used=binary?(size==SQL_NO_TOTAL||size>(SQLLEN)sizeof buf?sizeof buf:(size_t)size):strnlen(buf,sizeof buf);
        if(printbuf_memappend(p,buf,(int)used)<0||p->bpos>64*1024*1024){
            printbuf_free(p);SQLFreeHandle(SQL_HANDLE_STMT,stmt);fail(413,"source-size");
        }
        if(rc!=SQL_SUCCESS_WITH_INFO)break;
    }
    J value=bytes(p->buf,p->bpos);
    printbuf_free(p);
    return value;
}

J w_odbc_query(DB *db,const char *q,J args,int64_t *affected){
    SQLHSTMT stmt=NULL;
    SourceODBC *conn=db->conn;
    w_require(SQL_SUCCEEDED(SQLAllocHandle(SQL_HANDLE_STMT,conn->handle,&stmt)),503,db->managed?"mysql-dsn":"source-statement");
    SQLSetStmtAttr(stmt,SQL_ATTR_QUERY_TIMEOUT,(SQLPOINTER)60,0);
    if(len(args))check_stmt(db,stmt,SQLPrepare(stmt,(SQLCHAR *)q,SQL_NTS));
    SQLLEN *sizes=alloc((len(args)+1)*sizeof(*sizes));
    each(args,i){
        J v=at(args,i);
        const char *value=json_object_is_type(v,json_type_boolean)?(yes(v)?"1":"0"):str(v);
        size_t n=strlen(value);
        sizes[i]=v?(SQLLEN)n:SQL_NULL_DATA;
        check_stmt(db,stmt,SQLBindParameter(stmt,i+1,SQL_PARAM_INPUT,SQL_C_CHAR,n>4000?SQL_LONGVARCHAR:SQL_VARCHAR,
            n?n:1,0,(SQLPOINTER)value,n+1,sizes+i));
    }
    SQLRETURN rc=len(args)?SQLExecute(stmt):SQLExecDirect(stmt,(SQLCHAR *)q,SQL_NTS);
    J out=arr();
    if(affected)*affected=0;
    while(rc!=SQL_NO_DATA){
        check_stmt(db,stmt,rc);
        SQLSMALLINT count=0;
        check_stmt(db,stmt,SQLNumResultCols(stmt,&count));
        if(count>0){
            J fields=arr(),numbers=arr(),binaries=arr();
            for(SQLSMALLINT i=1;i<=count;i++){
                SQLCHAR name[512];
                SQLSMALLINT type=0;
                check_stmt(db,stmt,SQLDescribeCol(stmt,i,name,sizeof name,NULL,&type,NULL,NULL,NULL));
                push(numbers,boolean(db->managed&&(type==SQL_INTEGER||type==SQL_BIGINT||type==SQL_TINYINT||type==SQL_SMALLINT)));
                push(binaries,boolean(eq(db->driver,"mysql-odbc")&&(type==SQL_BINARY||type==SQL_VARBINARY||type==SQL_LONGVARBINARY)));
                if(eq(db->driver,"oracle"))for(SQLCHAR *p=name;*p;p++)*p=(SQLCHAR)tolower(*p);
                push(fields,txt((char *)name));
            }
            while((rc=SQLFetch(stmt))!=SQL_NO_DATA){
                check_stmt(db,stmt,rc);
                J row=obj();
                each(fields,i){
                    J value=data_value(db,stmt,(int)i+1,yes(at(binaries,i)));
                    if(value&&yes(at(numbers,i)))value=integer(num(value));
                    put(row,str(at(fields,i)),value);
                }
                push(out,row);
            }
        }else if(affected){
            SQLLEN n=0;
            check_stmt(db,stmt,SQLRowCount(stmt,&n));
            if(n>=0)*affected=n;
        }
        rc=SQLMoreResults(stmt);
    }
    SQLFreeHandle(SQL_HANDLE_STMT,stmt);
    return out;
}

const char *w_ooutput(DB *db,const char *q,J args){
    SQLHSTMT stmt=NULL;
    SourceODBC *conn=db->conn;
    w_require(SQL_SUCCEEDED(SQLAllocHandle(SQL_HANDLE_STMT,conn->handle,&stmt)),503,"source-statement");
    check_stmt(db,stmt,SQLPrepare(stmt,(SQLCHAR *)q,SQL_NTS));
    SQLLEN *sizes=alloc((len(args)+1)*sizeof(*sizes));
    each(args,i){
        J v=at(args,i);
        const char *value=str(v);
        size_t n=strlen(value);
        sizes[i]=v?(SQLLEN)n:SQL_NULL_DATA;
        check_stmt(db,stmt,SQLBindParameter(stmt,i+1,SQL_PARAM_INPUT,SQL_C_CHAR,n>4000?SQL_LONGVARCHAR:SQL_VARCHAR,
            n?n:1,0,(SQLPOINTER)value,n+1,sizes+i));
    }
    char *value=alloc(1025);
    SQLLEN n=0;
    check_stmt(db,stmt,SQLBindParameter(stmt,len(args)+1,SQL_PARAM_OUTPUT,SQL_C_CHAR,SQL_VARCHAR,1024,0,value,1025,&n));
    check_stmt(db,stmt,SQLExecute(stmt));
    SQLFreeHandle(SQL_HANDLE_STMT,stmt);
    require(n<=1024,"business-local-id");
    return n==SQL_NULL_DATA?"":value;
}
