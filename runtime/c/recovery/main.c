#include "recovery.h"

const char *base,*pending;
bool docker;

bool same(const char *a,const char *b){
    return a&&b&&strlen(a)==strlen(b)&&CRYPTO_memcmp(a,b,strlen(a))==0;
}

const char *variable(const char *key){
    const char *value=getenv(key);
    require(value&&*value,"missing-configuration");
    return value;
}

unsigned int uid_for(const char *key){
    const char *text=variable(key);
    char *end=NULL;
    unsigned long id=strtoul(text,&end,10);
    require(!*end&&id>0&&id<UINT32_MAX,"service-owner");
    return (unsigned int)id;
}

bool present(const char *path){
    struct stat status;
    if(lstat(path,&status)==0)return true;
    require(errno==ENOENT,"file-stat");
    return false;
}

void exact_read(int fd,void *data,size_t n){
    char *p=data;
    while(n){
        ssize_t got=read(fd,p,n);
        if(got<0&&errno==EINTR)continue;
        require(got>0,"read");
        n-=(size_t)got;p+=got;
    }
}

void exact_write(int fd,const void *data,size_t n){
    const char *p=data;
    while(n){
        ssize_t sent=write(fd,p,n);
        if(sent<0&&errno==EINTR)continue;
        require(sent>0,"write");
        n-=(size_t)sent;p+=sent;
    }
}

void sync_folder(const char *path){
    int fd=open(path,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    require(fd>=0&&fsync(fd)==0&&close(fd)==0,"file-sync");
}

static void remove_temp(void *name){unlink(name);}

void store(const char *folder,const char *name,const void *data,size_t n,mode_t mode,bool service){
    char *temp=fmt("%s/.save-XXXXXX",folder);
    int fd=mkstemp(temp);
    require(fd>=0,"file-open");
    defer(remove_temp,temp);
    exact_write(fd,data,n);
    if(service&&geteuid()==0)require(fchown(fd,uid_for("DUAVIA_UID"),uid_for("DUAVIA_GID"))==0,"file-owner");
    require(fchmod(fd,mode)==0&&fsync(fd)==0&&close(fd)==0&&rename(temp,fmt("%s/%s",folder,name))==0,"file-write");
    sync_folder(folder);
}

void check_status(bool paused){
    char *text=alloc(1<<20);
    size_t n=fread(text,1,(1<<20)-1,stdin);
    require(n>0&&feof(stdin)&&!ferror(stdin),"status");
    J status=decode(text);
    require(yes(get(status,"configured"))&&yes(get(status,"exclusive"))&&yes(get(status,"mysql")),"not-ready");
    bool current=yes(get(status,"paused"));
    if(paused)require(current,"pause-required");
    else puts(current?"paused":"running");
}

static void command(int argc,char **argv){
    require(argc>=2,"action");
    const char *action=argv[1];
    if(eq(action,"switch")){
        home=variable("DUAVIA_HOME");master=variable("DUAVIA_MASTER");
        require(*home=='/'&&*master=='/',"path");
        rotate_database();
        return;
    }
    base=variable("DUAVIA_DIR");
    require(*base=='/'&&base[1],"base");
    home=fmt("%s/state",base);master=fmt("%s/master",base);
    pending=fmt("%s/rotation",base);
    docker=eq(variable("DUAVIA_DEPLOY"),"docker");
    if(eq(action,"status")){check_status(false);return;}
    if(eq(action,"prepare")||eq(action,"rotate")||eq(action,"finish"))rotate_host(action);
    else{
        require(argc==3&&!present(pending)&&(eq(action,"backup")||eq(action,"verify")||eq(action,"restore")),"action");
        archive_host(action,argv[2]);
    }
}

int main(int argc,char **argv){
    umask(0077);
    signal(SIGPIPE,SIG_IGN);
    jmp_buf h;
    handler=&h;
    if(setjmp(h)){
        handler=NULL;
        fprintf(stderr,"Duavia recovery: %s\n",error_code);
        release(NULL);
        return 1;
    }
    command(argc,argv);
    handler=NULL;
    release(NULL);
    return 0;
}
