#include "admin.h"
#include <ctype.h>
#include <sys/stat.h>
#include <openssl/pem.h>
#include <openssl/x509v3.h>

static void check_ca(const char *ca,const char *code){
    if(!*ca)return;
    BIO *bio=BIO_new_mem_buf(ca,-1);
    X509 *cert=bio?PEM_read_bio_X509(bio,NULL,NULL,NULL):NULL;
    BIO_free(bio);
    require(cert!=NULL,code);
    X509_free(cert);
}

static int no_password(char *buf,int size,int rwflag,void *arg){
    (void)buf;(void)size;(void)rwflag;(void)arg;
    return 0;
}

static void check_certificate(J body,const char *host){
    BIO *bio=BIO_new_mem_buf(adm_string(body,"certificate"),-1);
    X509 *cert=bio?PEM_read_bio_X509(bio,NULL,NULL,NULL):NULL;
    BIO_free(bio);
    bio=BIO_new_mem_buf(adm_string(body,"privateKey"),-1);
    EVP_PKEY *key=bio?PEM_read_bio_PrivateKey(bio,NULL,no_password,NULL):NULL;
    BIO_free(bio);
    bool valid=key&&cert&&X509_check_private_key(cert,key)==1;
    bool matched=valid&&X509_check_host(cert,host,0,X509_CHECK_FLAG_NO_PARTIAL_WILDCARDS,NULL)==1;
    bool current=matched&&X509_cmp_current_time(X509_get0_notBefore(cert))<0&&X509_cmp_current_time(X509_get0_notAfter(cert))>0;
    EVP_PKEY_free(key);
    X509_free(cert);
    require(valid,"invalid-certificate");
    require(matched,"certificate-host");
    require(current,"certificate-expired");
}

static const char *origin(J cfg,const char *key){
    const char *url=adm_string(cfg,key);
    require(adm_match(url,"https://[a-zA-Z0-9.-]+(:[0-9]{1,5})?"),"invalid-origin");
    char *host=copy(url+8),*port=strchr(host,':');
    int n=443;
    if(port){*port++=0;n=atoi(port);}
    require(n>0&&n<=65535&&strlen(host)<=253&&*host&&host[0]!='.'&&host[strlen(host)-1]!='.'&&
            strchr(host,'.')&&!strstr(host,".."),"invalid-origin");
    for(char *p=host;*p;p++)*p=(char)tolower((unsigned char)*p);
    J parts=adm_split(host,".");
    each(parts,i)require(adm_match(str(at(parts,i)),"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"),"invalid-origin");
    put(cfg,key,txt(n==443?fmt("https://%s",host):fmt("https://%s:%d",host,n)));
    return host;
}

static J credentials(J login,const char *error){
    require(*adm_string(login,"user")&&*adm_string(login,"password"),error);
    return adm_clean(login,"user password");
}

J adm_login(J login){return credentials(login,"invalid-credentials");}

static J source_config(J source){
    const char *driver=adm_string(source,"driver");
    J out=O("driver",txt(driver),"writes",boolean(yes(get(source,"writes"))));
    if(eq(driver,"sqlite")){
        struct stat sb;
        const char *path=adm_string(source,"database");
        require(path[0]=='/'&&!stat(path,&sb)&&S_ISREG(sb.st_mode),"source-file");
        put(out,"database",txt(path));
    }else if(adm_in(driver,"sqlserver mysql-odbc")){
        require(adm_match(adm_string(source,"dsn"),"[A-Za-z0-9._-]{1,64}"),"source-dsn");
        put(out,"dsn",get(source,"dsn"));
        if(eq(driver,"sqlserver")&&(*val(source,"user")||*val(source,"password"))){
            J login=credentials(source,"source-credentials");
            put(out,"user",get(login,"user"));put(out,"password",get(login,"password"));
        }
    }else{
        require(adm_in(driver,"mysql mariadb postgresql oracle"),"source-driver");
        require(adm_match(adm_string(source,"host"),"[A-Za-z0-9._:-]{1,253}")&&
                adm_match(adm_string(source,"database"),"[A-Za-z0-9._-]{1,64}"),"source-host");
        require(adm_num(get(source,"port"),1,65535),"source-port");
        credentials(source,"source-credentials");
        check_ca(adm_string(source,"ca"),"source-ca");
        J names=adm_split("host database user password port ca"," ");
        each(names,i)put(out,str(at(names,i)),get(source,str(at(names,i))));
    }
    return out;
}

J adm_config(J body){
    const char *socket_path=mysql_socket_path(body);
    J cfg=adm_clean(body,socket_path?"language database mysqlSocket serverId adminOrigin apiOrigin":
        "language database port host serverId mysqlCa adminOrigin apiOrigin");
    require(adm_in(adm_string(cfg,"language"),"en ro de fr it es"),"language");
    const char *adminHost=origin(cfg,"adminOrigin"),*apiHost=origin(cfg,"apiOrigin");
    require(!eq(adminHost,apiHost),"separate-origins");
    check_certificate(body,adminHost);
    require((socket_path||adm_num(get(body,"port"),1,65535))&&adm_num(get(body,"serverId"),1,UINT32_MAX),"invalid-port-or-id");
    require((socket_path||adm_match(adm_string(body,"host"),"[A-Za-z0-9._:-]{1,253}"))&&
            adm_match(adm_string(body,"database"),"[A-Za-z0-9._-]{1,57}"),"mysql-host");
    if(!socket_path)check_ca(adm_string(cfg,"mysqlCa"),"mysql-ca");
    if(*val(body,"mysqlDsn")){
        require(adm_match(adm_string(body,"mysqlDsn"),"[A-Za-z0-9._-]{1,64}"),"mysql-dsn");
        put(cfg,"mysqlDsn",get(body,"mysqlDsn"));
    }
    J roles=adm_split("install runtime dml cdc"," "),users=arr();
    each(roles,i){
        const char *name=str(at(roles,i));
        J login=adm_login(get(body,name));
        require(!contains(users,val(login,"user")),"distinct-logins");
        push(users,get(login,"user"));
        if(i)put(cfg,name,login);
    }
    if(get(body,"source"))put(cfg,"source",source_config(get(body,"source")));
    return cfg;
}
