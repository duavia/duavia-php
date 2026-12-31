#include "service.h"
#include <stddef.h>

static const char *clock_value(DB *db){
    if(db->version>=40101)return "UTC_TIMESTAMP()";
    time_t now=time(NULL);
    char *value=alloc(24);
    struct tm utc;
    if(!gmtime_r(&now,&utc)||!strftime(value,24,"'%Y-%m-%d %H:%M:%S'",&utc))fail(503,"clock");
    return value;
}

static const char *timestamps(const char *q){
    const char *rule[][2]={
        {"ixl_credentials","valid_from"},{"ixl_objects","updated_at"},{"ixl_outbox","created_at"},
        {"ixl_initial_exports","created_at"},{"ixl_exports","created_at"},{"ixl_export_items","created_at"},
        {"ixl_inbox","created_at,updated_at,next_attempt_at"},{"ixl_deliveries","created_at,updated_at,next_attempt_at"},
        {"ixl_causality","applied_at"},{"ixl_admins","created_at"},{"ixl_audit","created_at"},
        {"ixl_cdc_offsets","updated_at"},{"ixl_cdc_history","created_at"},{"ixl_business_reviews","created_at"},
        {"ixl_reconciliations","created_at,updated_at"},{"ixl_source_cdc","updated_at"},{NULL,NULL}
    };
    bool insert=!strncmp(q,"INSERT INTO ",12);
    if(!insert&&strncmp(q,"UPDATE ",7))return q;
    const char *table=q+(insert?12:7);
    for(size_t i=0;rule[i][0];i++){
        const char *names=rule[i][1];
        size_t size=strlen(rule[i][0]);
        if(strncmp(table,rule[i][0],size)||!strchr("( ",table[size]))continue;
        if(!insert){
            if(!strstr(names,"updated_at")||strstr(q,"updated_at="))return q;
            return mysql_replace(q," SET "," SET updated_at=UTC_TIMESTAMP(6),");
        }
        const char *fields=strchr(table,'(');
        const char *values=fields?strstr(fields,"VALUES("):NULL;
        if(!values)return q;
        fields++;values+=7;
        const char *times="UTC_TIMESTAMP(6)";
        for(const char *p=names;*p;p++)if(*p==',')times=fmt("%s,UTC_TIMESTAMP(6)",times);
        q=fmt("%.*s%s,%.*s%s,%s",(int)(fields-q),q,names,(int)(values-fields),fields,times,values);
        if(eq(rule[i][0],"ixl_source_cdc"))q=mysql_replace(q,"KEY UPDATE ","KEY UPDATE updated_at=UTC_TIMESTAMP(6),");
        return q;
    }
    return q;
}

static const char *upsert(DB *db,const char *q,J *args){
    const char *tail=strstr(q," ON DUPLICATE KEY UPDATE ");
    if(!tail||strncmp(q,"INSERT INTO ",12))return q;
    const char *aliases[]={"incoming","fresh","next_config",NULL},*alias=NULL;
    for(int i=0;aliases[i];i++){
        const char *prefix=fmt(" AS %s",aliases[i]);
        if(tail-q>(ptrdiff_t)strlen(prefix)&&!strncmp(tail-strlen(prefix),prefix,strlen(prefix))){
            tail-=strlen(prefix);alias=aliases[i];break;
        }
    }
    if(db->version<40100){
        bool causality=!strncmp(q+12,"ixl_causality(",14);
        if(causality&&len(*args)==10){
            J first=arr();
            for(size_t i=0;i<7;i++)push(first,at(*args,i));
            *args=first;
        }
        const char *verb=alias?"REPLACE INTO ":causality?"INSERT INTO ":"INSERT IGNORE INTO ";
        return fmt("%s%.*s",verb,(int)(tail-q-12),q+12);
    }
    if(!alias)return q;
    const char *fixed=fmt("%.*s%s",(int)(tail-q),q,tail+4+strlen(alias));
    const char *prefix=fmt("%s.",alias),*part;
    while((part=strstr(fixed,prefix))){
        const char *field=part+strlen(prefix);
        int size=(int)strspn(field,"abcdefghijklmnopqrstuvwxyz_");
        fixed=fmt("%.*sVALUES(%.*s)%s",(int)(part-fixed),fixed,size,field,field+size);
    }
    return fixed;
}

static const char *binary_args(const char *q,J *args){
    const char *p;
    while((p=strstr(q,"UNHEX(?)"))){
        size_t index=0;
        for(const char *x=q;x<p;x++)if(*x=='?')index++;
        const char *hex=str(at(*args,index));
        size_t size=strlen(hex);
        require(size<=32&&!(size%2)&&strspn(hex,"0123456789abcdefABCDEF")==size,"invalid-hex");
        q=fmt("%.*sX'%s'%s",(int)(p-q),q,hex,p+8);
        J rest=arr();
        each(*args,i)if(i!=index)push(rest,at(*args,i));
        *args=rest;
    }
    return q;
}

const char *mysql_statement(DB *db,const char *q,J *args){
    if(db->version>=80019)return q;
    if(!strncmp(q,"CREATE ",7)||!strncmp(q,"SHOW ",5)||!strncmp(q,"SET ",4))return q;
    if(mysql_legacy(db))q=timestamps(q);
    q=upsert(db,q,args);
    if(!mysql_legacy(db))return q;
    q=mysql_replace(q," FOR UPDATE OF d SKIP LOCKED"," FOR UPDATE");
    q=mysql_replace(q," SKIP LOCKED","");
    q=mysql_replace(q," FOR SHARE"," LOCK IN SHARE MODE");
    q=mysql_replace(q,"TIMESTAMPADD(SECOND,?,UTC_TIMESTAMP(6))","DATE_ADD(UTC_TIMESTAMP(6),INTERVAL ? SECOND)");
    q=mysql_replace(q,"TIMESTAMPADD(DAY,?,UTC_TIMESTAMP(6))","DATE_ADD(UTC_TIMESTAMP(6),INTERVAL ? DAY)");
    if(strstr(q,"UTC_TIMESTAMP(6)"))q=mysql_replace(q,"UTC_TIMESTAMP(6)",clock_value(db));
    if(db->version<50503)q=mysql_replace(q,"CONVERT(local_key USING utf8mb4)","local_key");
    if(db->version<40100){
        q=mysql_replace(q," LIMIT 25 OFFSET ?"," LIMIT ?,25");
        q=mysql_replace(q," LIMIT 31 OFFSET ?"," LIMIT ?,31");
        q=mysql_replace(q,"=TRUE","=1");
        q=mysql_replace(q,"=FALSE","=0");
    }
    if(db->version<40102)q=binary_args(q,args);
    return q;
}
