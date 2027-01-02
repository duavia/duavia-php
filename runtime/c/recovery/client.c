#include "recovery.h"
#include <sys/wait.h>

static const char *line(void){
    char *value=NULL;
    size_t n=0;
    ssize_t got=getline(&value,&n,stdin);
    require(got>0&&value[got-1]=='\n'&&!memchr(value,0,(size_t)got),"client-input");
    defer(free,value);
    value[got-1]=0;
    return value;
}

static bool valid(const char *text){
    const char *alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_";
    return *text&&strchr(alphabet,*text)&&strspn(text,fmt("%s.-",alphabet))==strlen(text);
}

J client_target(void){
    const char *host=line(),*database=line(),*raw=line();
    if(has(config,"mysqlSocket")){
        require(!*raw&&eq(host,mysql_socket_path(config)),"mysql-socket");
        require(valid(database)&&eq(database,val(config,"database")),"backup-target");
        return O("mysqlSocket",txt(host),"database",txt(database));
    }
    char *end=NULL;
    long port=strtol(raw,&end,10);
    require(valid(host)&&valid(database)&&!*end&&port>0&&port<=65535,"client-input");
    return O("host",txt(host),"database",txt(database),"port",integer(port));
}

static const char *quote_value(const char *value){
    char *text=alloc(2*strlen(value)+3),*p=text;
    *p++='"';
    for(;*value;value++){
        if(*value=='\\'||*value=='"')*p++='\\';
        if(*value=='\n'){*p++='\\';*p++='n';}
        else if(*value=='\r'){*p++='\\';*p++='r';}
        else if(*value=='\t'){*p++='\\';*p++='t';}
        else *p++=*value;
    }
    *p++='"';*p=0;
    return text;
}

static const char *network(void){
    const char *name=getenv("DUAVIA_NETWORK");
    const char *path=fmt("%s/.env",base);
    if(present(path)){
        char *state=NULL;
        for(char *p=strtok_r(file_text(path),"\n",&state);p;p=strtok_r(NULL,"\n",&state))
            if(!strncmp(p,"DUAVIA_NETWORK=",15))name=p+15;
    }
    return name&&*name?name:"duavia_private";
}

typedef struct{char *dir,*file,*ca;} Private;

static void cleanup(void *arg){
    Private *client=arg;
    unlink(client->file);unlink(client->ca);rmdir(client->dir);
}

static const char *docker_socket="/run/duavia-mysql.sock";

static const char *socket_mount(const char *path){
    char *escaped=alloc(strlen(path)*2+1),*p=escaped;
    for(;*path;path++){
        if(*path=='"')*p++='"';
        *p++=*path;
    }
    *p=0;
    return fmt("type=bind,\"source=%s\",target=%s,readonly",escaped,docker_socket);
}

static const char *options(J target,const char *dir){
    const char *user=line(),*password=line(),*ca=line();
    const char *mount=docker?"/run/client":dir,*config;
    require(*user,"client-input");
    if(has(target,"mysqlSocket")){
        require(!*ca,"mysql-socket");
        config=fmt("[client]\nprotocol=SOCKET\nsocket=%s\nuser=%s\npassword=%s\nssl-mode=DISABLED\n",
            quote_value(docker?docker_socket:val(target,"mysqlSocket")),quote_value(user),quote_value(password));
    }else{
        require(*ca,"client-input");
        if(!strncmp(ca,"~/",2))ca=fmt("%s/%s",variable("HOME"),ca+2);
        char *path=realpath(ca,NULL);
        require(path!=NULL,"client-ca");defer(free,path);
        size_t n=0;
        const char *pem=read_file(path,&n);
        require(n>0,"client-ca");
        store(dir,"ca.pem",pem,n,0600,false);
        config=fmt("[client]\nhost=%s\nport=%s\nuser=%s\npassword=%s\nprotocol=TCP\n"
            "ssl-mode=VERIFY_IDENTITY\nssl-ca=%s\n",quote_value(val(target,"host")),val(target,"port"),
            quote_value(user),quote_value(password),quote_value(fmt("%s/ca.pem",mount)));
    }
    store(dir,"client.cnf",config,strlen(config),0600,false);
    return fmt("--defaults-file=%s/client.cnf",mount);
}

void client_sql(J target,J tables,int fd,bool importing){
    if(yes(get(config,"legacyMysql"))){
        const char *user=line(),*password=line(),*ca=line();
        require(*user&&*password,"client-input");
        if(has(target,"mysqlSocket"))require(!*ca,"mysql-socket");
        if(*ca&&!*val(config,"mysqlDsn")){
            if(!strncmp(ca,"~/",2))ca=fmt("%s/%s",variable("HOME"),ca+2);
            char *path=realpath(ca,NULL);
            require(path!=NULL,"client-ca");defer(free,path);
            put(config,"mysqlCa",txt(file_text(path)));
        }
        legacy_archive(target,O("user",txt(user),"password",txt(password)),tables,fd,importing);
        return;
    }
    Private *client=alloc(sizeof(*client));
    client->dir=mkdtemp(fmt("%s/.mysql-XXXXXX",base));
    require(client->dir!=NULL,"client-dir");
    client->ca=fmt("%s/ca.pem",client->dir);
    client->file=fmt("%s/client.cnf",client->dir);
    defer(cleanup,client);
    const char *program=importing?"mysql":"mysqldump";
    const char **args=alloc((len(tables)+40)*sizeof(char *));
    size_t i=0;
    if(docker){
        args[i++]="docker";args[i++]="run";args[i++]="--rm";args[i++]="-i";
        args[i++]="--network";
        if(has(target,"mysqlSocket")){
            args[i++]="none";
            args[i++]="--mount";args[i++]=socket_mount(val(target,"mysqlSocket"));
        }else{
            args[i++]=network();
            args[i++]="--add-host";args[i++]="host.docker.internal:host-gateway";
        }
        args[i++]="-v";args[i++]=fmt("%s:/run/client:ro,Z",client->dir);
        args[i++]="--entrypoint";args[i++]=program;args[i++]="mysql:8.4";
    }else args[i++]=program;
    args[i++]=options(target,client->dir);
    if(importing)args[i++]="--binary-mode";
    else{
        args[i++]="--single-transaction";args[i++]="--quick";args[i++]="--hex-blob";
        args[i++]="--triggers";args[i++]="--no-tablespaces";args[i++]="--set-gtid-purged=OFF";
        args[i++]="--skip-lock-tables";args[i++]="--default-character-set=utf8mb4";
    }
    args[i++]=val(target,"database");
    if(!importing){each(tables,k)args[i++]=str(at(tables,k));}
    args[i]=NULL;
    pid_t pid=fork();
    if(pid==0){
        if(dup2(fd,importing?STDIN_FILENO:STDOUT_FILENO)<0)_exit(126);
        w_close_fds();
        execvp(args[0],(char *const *)args);
        _exit(127);
    }
    require(pid>0,"client-process");
    int status=0;
    pid_t result;
    do{result=waitpid(pid,&status,0);}while(result<0&&errno==EINTR);
    require(result==pid&&WIFEXITED(status)&&WEXITSTATUS(status)==0,"client-failed");
}
