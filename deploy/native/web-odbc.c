#define _POSIX_C_SOURCE 200809L
#include <sql.h>
#include <sqlext.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

static int nibble(char ch){
    if(ch>='0'&&ch<='9')return ch-'0';
    if(ch>='a'&&ch<='f')return ch-'a'+10;
    exit(2);
}

static char *decode(char *text){
    if(!text || strlen(text)%2)exit(2);
    size_t i=0;
    for(char *p=text;*p;p+=2){
        int c=nibble(p[0])*16+nibble(p[1]);
        if(!c)exit(2);
        text[i++]=(char)c;
    }
    text[i]=0;
    return text;
}

static char *field(char **line){
    char *start=*line;
    if(!start)exit(2);
    *line=strchr(start,'\t');
    if(*line)*(*line)++=0;
    return start;
}

static char *expand(char *line){
    size_t cap=strlen(line)*4+1;
    char *sql=decode(field(&line)),*query=malloc(cap);
    if(!query)exit(2);
    char *out=query;
    for(char *p=sql;*p;p++){
        if(*p!='?'){*out++=*p;continue;}
        char *value=field(&line);
        if(!strcmp(value,"N")){memcpy(out,"NULL",4);out+=4;continue;}
        if(*value=='D'){
            value++;
            size_t len=strlen(value);
            if(!len || strspn(value,"0123456789")!=len)exit(2);
            memcpy(out,value,len);
            out+=len;
            continue;
        }
        if(*value++!='X')exit(2);
        size_t length=strlen(value);
        if(length%2 || strspn(value,"0123456789abcdef")!=length)exit(2);
        *out++='X';
        *out++='\'';
        memcpy(out,value,length);
        out+=length;
        *out++='\'';
    }
    if(line)exit(2);
    *out=0;
    return query;
}

static void value(SQLHSTMT stmt,int column,SQLSMALLINT type){
    const char *digits="0123456789abcdef";
    unsigned char data[4096];
    int binary=type==SQL_BINARY || type==SQL_VARBINARY || type==SQL_LONGVARBINARY;
    size_t part=sizeof(data)-(binary?0:1);
    for(;;){
        SQLLEN size;
        SQLRETURN rc=SQLGetData(stmt,column,binary?SQL_C_BINARY:SQL_C_CHAR,data,sizeof(data),&size);
        if(rc==SQL_NO_DATA)break;
        if(!SQL_SUCCEEDED(rc))exit(2);
        if(size==SQL_NULL_DATA){putchar('-');break;}
        if(size<0 && (size!=SQL_NO_TOTAL || rc!=SQL_SUCCESS_WITH_INFO))exit(2);
        size_t n=size<0 || (size_t)size>part?part:(size_t)size;
        for(size_t i=0;i<n;++i){
            putchar(digits[data[i]>>4]);
            putchar(digits[data[i]&15]);
        }
        if(rc==SQL_SUCCESS)break;
    }
}

static void run(SQLHDBC db,char *line){
    SQLHSTMT stmt;
    if(!SQL_SUCCEEDED(SQLAllocHandle(SQL_HANDLE_STMT,db,&stmt)))exit(2);
    char *sql=expand(line);
    SQLRETURN rc=SQLExecDirect(stmt,(SQLCHAR *)sql,SQL_NTS);
    free(sql);
    if(rc!=SQL_NO_DATA && !SQL_SUCCEEDED(rc)){
        SQLCHAR state[6]={0},msg[32];
        SQLINTEGER code;
        SQLSMALLINT n;
        if(!SQL_SUCCEEDED(SQLGetDiagRec(SQL_HANDLE_STMT,stmt,1,state,&code,msg,sizeof(msg),&n)))exit(2);
        printf("!%s\n",state);
    }else{
        SQLSMALLINT count,types[128];
        if(!SQL_SUCCEEDED(SQLNumResultCols(stmt,&count)) || count<0 || count>128)exit(2);
        if(count){
            for(int i=1;i<=count;++i){
                SQLCHAR name[128];
                SQLSMALLINT len,scale,nullable;
                SQLULEN width;
                if(!SQL_SUCCEEDED(SQLDescribeCol(stmt,i,name,sizeof(name),&len,&types[i-1],&width,&scale,&nullable))
                    || len<=0 || len>=(SQLSMALLINT)sizeof(name))exit(2);
                printf("%c%s",i==1?'@':'\t',name);
            }
            putchar('\n');
            while(SQL_SUCCEEDED(rc=SQLFetch(stmt))){
                for(int i=1;i<=count;++i){
                    putchar(i==1?'+':'\t');
                    value(stmt,i,types[i-1]);
                }
                putchar('\n');
            }
            if(rc!=SQL_NO_DATA)exit(2);
            puts(".0");
        }else{
            SQLLEN n=0;
            if(rc!=SQL_NO_DATA && !SQL_SUCCEEDED(SQLRowCount(stmt,&n)))exit(2);
            printf(".%ld\n",(long)n);
        }
    }
    SQLFreeHandle(SQL_HANDLE_STMT,stmt);
    fflush(stdout);
}

int main(void){
    SQLHENV env;
    SQLHDBC db;
    if(!SQL_SUCCEEDED(SQLAllocHandle(SQL_HANDLE_ENV,SQL_NULL_HANDLE,&env))
        || !SQL_SUCCEEDED(SQLSetEnvAttr(env,SQL_ATTR_ODBC_VERSION,(void *)SQL_OV_ODBC3,0))
        || !SQL_SUCCEEDED(SQLAllocHandle(SQL_HANDLE_DBC,env,&db)))return 2;
    SQLSetConnectAttr(db,SQL_LOGIN_TIMEOUT,(SQLPOINTER)(intptr_t)6,0);
    char *line=NULL;
    size_t cap=0;
    ssize_t n=getline(&line,&cap,stdin);
    if(n<=0)return 2;
    line[n-1]=0;
    char *rest=line;
    SQLCHAR *dsn=(SQLCHAR *)decode(field(&rest));
    SQLCHAR *user=(SQLCHAR *)decode(field(&rest));
    SQLCHAR *password=(SQLCHAR *)decode(field(&rest));
    if(rest || !SQL_SUCCEEDED(SQLConnect(db,dsn,SQL_NTS,user,SQL_NTS,password,SQL_NTS)))return 2;
    while((n=getline(&line,&cap,stdin))>0){
        line[n-1]=0;
        run(db,line);
    }
    free(line);
    SQLDisconnect(db);
    SQLFreeHandle(SQL_HANDLE_DBC,db);
    SQLFreeHandle(SQL_HANDLE_ENV,env);
    return 0;
}
