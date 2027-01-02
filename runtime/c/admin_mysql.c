#include "admin.h"
#include <strings.h>

static void internal_source(J cfg,int version){
    if(get(cfg,"source")&&!yes(get(get(cfg,"source"),"internal")))return;
    bool dsn=*val(cfg,"mysqlDsn")!=0;
    J login=get(cfg,"runtime");
    J source=adm_clean(cfg,has(cfg,"mysqlSocket")?"mysqlSocket database":"host port database mysqlCa mysqlDsn");
    put(source,"driver",txt(dsn?"mysql-odbc":"mysql"));
    put(source,"user",get(login,"user"));
    put(source,"password",get(login,"password"));
    put(source,"writes",boolean(true));
    put(source,"internal",boolean(true));
    put(source,"mysqlVersion",integer(version));
    if(dsn)put(source,"dsn",get(cfg,"mysqlDsn"));
    put(cfg,"source",source);
}

J adm_mysql(DB *db,J cfg){
    J server=one(db,"SELECT VERSION() AS release_name,DATABASE() AS source_db");
    const char *release=val(server,"release_name");
    int major=0,minor=0,patch=0;
    require(sscanf(release,"%d.%d.%d",&major,&minor,&patch)==3&&(major==4||major==5||major==8||major==9)&&
        minor>=0&&minor<100&&patch>=0&&patch<100&&!strcasestr(release,"MariaDB"),"mysql-version");
    int version=major*10000+minor*100+patch;
    bool legacy=version<80000;
    require(!*val(cfg,"mysqlDsn")||legacy,"mysql-dsn");
    require(eq(val(cfg,"database"),val(server,"source_db")),"mysql-source");
    if(db->version!=version)mysql_session(db,version);
    put(cfg,"mysqlVersion",integer(version));
    put(cfg,"legacyMysql",boolean(legacy));
    put(server,"legacyMysql",boolean(legacy));
    put(server,"mysqlVersion",integer(version));
    if(legacy){
        internal_source(cfg,version);
        put(server,"source_uuid",txt(mysql_identity(cfg)));
        return server;
    }
    J names=rows(db,"SHOW GLOBAL VARIABLES WHERE Variable_name IN ('binlog_format','binlog_row_image',"
        "'log_bin_trust_function_creators','log_bin','server_uuid','server_id','transaction_isolation')");
    J settings=obj();
    each(names,i)put(settings,val(at(names,i),"Variable_name"),get(at(names,i),"Value"));
    put(server,"source_uuid",get(settings,"server_uuid"));
    put(server,"source_id",integer(num(get(settings,"server_id"))));
    put(server,"binary_log",boolean(eq(val(settings,"log_bin"),"ON")));
    put(server,"bin_format",get(settings,"binlog_format"));
    put(server,"row_image",get(settings,"binlog_row_image"));
    put(server,"isolation_level",get(settings,"transaction_isolation"));
    put(server,"trusted_triggers",boolean(!has(settings,"log_bin_trust_function_creators")||
        eq(val(settings,"log_bin_trust_function_creators"),"ON")));
    require(*val(server,"source_uuid")&&yes(get(server,"binary_log"))&&
        (!has(settings,"binlog_format")||eq(val(server,"bin_format"),"ROW"))&&
        (!has(settings,"binlog_row_image")||eq(val(server,"row_image"),"FULL")),"binlog-settings");
    return server;
}

static char *identifier(char *token){
    if(*token=='\x60'){
        token++;
        char *end=strrchr(token,'\x60');
        if(end)*end=0;
    }
    char *next=token;
    for(char *p=token;*p;p++){
        if(*p=='\\'&&p[1])p++;
        *next++=*p;
    }
    *next=0;
    return token;
}

J adm_old_privileges(DB *db){
    J grants=obj(),records=rows(db,"SHOW GRANTS");
    const char *database=val(one(db,"SELECT DATABASE() AS db_name"),"db_name");
    each(records,i){
        J raw=at(records,i);
        const char *statement=val(raw,str(at(adm_keys(raw),0)));
        if(strncmp(statement,"GRANT ",6))continue;
        char *rights=copy(statement+6),*on=strstr(rights," ON ");
        if(!on)continue;
        *on=0;
        char *name=on+4,*end=strstr(name," TO ");
        if(!end)continue;
        *end=0;
        char *sep=strrchr(name,'.');
        if(!sep)continue;
        *sep=0;
        char *schema=identifier(name),*table=identifier(sep+1);
        if(!eq(schema,"*")&&!eq(schema,database))continue;
        if(!has(grants,table))put(grants,table,obj());
        char *rest=NULL;
        for(char *role=strtok_r(rights,",",&rest);role;role=strtok_r(NULL,",",&rest)){
            while(*role==' ')role++;
            put(get(grants,table),role,boolean(true));
        }
    }
    return grants;
}
