#include "service.h"
#include <sys/stat.h>
#include <sys/un.h>

const char *mysql_socket_path(J cfg){
    if(!has(cfg,"mysqlSocket"))return NULL;
    J item=get(cfg,"mysqlSocket");
    const char *path=str(item);
    struct stat status;
    require(json_object_is_type(item,json_type_string)&&path[0]=='/'&&strlen(path)==len(item)&&
        len(item)<sizeof(((struct sockaddr_un *)0)->sun_path)&&!strpbrk(path,"\r\n;")&&
        !has(cfg,"host")&&!has(cfg,"port")&&!has(cfg,"mysqlCa")&&!has(cfg,"mysqlDsn")&&
        !stat(path,&status)&&S_ISSOCK(status.st_mode),"mysql-socket");
    return path;
}

const char *mysql_status(J cfg){
    int64_t version=num(get(cfg,"mysqlVersion"));
    return version&&version<80200?"SHOW MASTER STATUS":"SHOW BINARY LOG STATUS";
}

const char *mysql_identity(J cfg){
    const char *address=has(cfg,"mysqlSocket")?fmt("unix:%s/%s",val(cfg,"mysqlSocket"),val(cfg,"database")):
        fmt("%s:%s/%s",val(cfg,"host"),val(cfg,"port"),val(cfg,"database"));
    return md5hex(address,strlen(address));
}

bool mysql_legacy(DB *db){
    return db&&db->managed&&db->version>0&&db->version<80000;
}

char *mysql_schema(const char *data,int version){
    if(version<40100)return copy(mysql_replace(data,"ENGINE=InnoDB DEFAULT CHARSET=latin1","TYPE=InnoDB"));
    return copy(mysql_replace(data,"TEXT",version<50503?"TEXT CHARACTER SET utf8":"TEXT CHARACTER SET utf8mb4"));
}

void mysql_session(DB *db,int version){
    db->version=version;
    if(version>=40103)execute(db,"SET SESSION time_zone='+00:00'");
    if(db->managed)execute(db,"SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ");
    if(version>=40100)execute(db,version>=50503?"SET NAMES utf8mb4":"SET NAMES utf8");
}

const char *mysql_replace(const char *text,const char *old,const char *replacement){
    size_t before=strlen(old),after=strlen(replacement),n=0;
    for(const char *p=text;(p=strstr(p,old));p+=before)n++;
    if(!n)return text;
    char *result=alloc(strlen(text)-n*before+n*after+1),*w=result;
    const char *p;
    while((p=strstr(text,old))){
        memcpy(w,text,p-text);
        w+=p-text;
        memcpy(w,replacement,after);
        w+=after;
        text=p+before;
    }
    strcpy(w,text);
    return result;
}
