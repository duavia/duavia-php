#include "worker.h"
#include "catalog.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/inotify.h>
#include <sys/stat.h>

static const char *log_dir(void){
    const char *dir=getenv("DUAVIA_MYSQL_BINLOG_DIR");
    require(dir&&dir[0]=='/',"mysql-binlog-dir");
    return dir;
}

bool w_watches_log(J cfg){
    if(!cfg)return false;
    const char *dir=getenv("DUAVIA_MYSQL_BINLOG_DIR");
    int version=I(cfg,"mysqlVersion");
    return B(cfg,"internal")||S(cfg,"driver","mysql-odbc")||
        (S(cfg,"driver","mysql")&&((version>0&&version<80000)||*V(cfg,"binlogFile")||(dir&&*dir)));
}

static bool sequence(const char *text){
    size_t n=strlen(text);
    return n&&n<=18&&strspn(text,"0123456789")==n;
}

static const char *log_prefix(const char *name){
    const char *dot=strrchr(name,'.');
    require(dot&&dot>name&&name[0]!='.'&&strlen(name)<=255&&!strstr(name,"..")&&sequence(dot+1)&&
        strspn(name,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")==strlen(name),"mysql-binlog-file");
    return fmt("%.*s",(int)(dot-name+1),name);
}

static bool matches(const char *prefix,const char *name){
    size_t n=strlen(prefix);
    return !strncmp(name,prefix,n)&&sequence(name+n);
}

typedef struct {char name[256];dev_t device;ino_t inode;off_t size;} Log;

static int check_file(int dir,const char *name,Log *log){
    unsigned char header[4];
    int fd=openat(dir,name,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
    require(fd>=0,"mysql-binlog-file");
    struct stat status;
    bool ok=!fstat(fd,&status)&&S_ISREG(status.st_mode)&&read(fd,header,sizeof header)==4&&
        !memcmp(header,"\xfe" "bin",4);
    if(!ok||!log)close(fd);
    require(ok,"mysql-binlog-file");
    if(log){
        log->device=status.st_dev;log->inode=status.st_ino;log->size=status.st_size;
        snprintf(log->name,sizeof log->name,"%s",name);
    }
    return fd;
}

static void close_file(void *item){close(*(int *)item);}

static int monitor(void){
    const char *path=log_dir();
    int *fd=alloc(sizeof *fd);
    *fd=inotify_init1(IN_NONBLOCK|IN_CLOEXEC);
    require(*fd>=0,"mysql-binlog-dir");
    defer(close_file,fd);
    uint32_t mask=IN_MODIFY|IN_CREATE|IN_MOVED_TO|IN_MOVED_FROM|IN_DELETE|IN_CLOSE_WRITE|
        IN_DELETE_SELF|IN_MOVE_SELF|IN_ONLYDIR|IN_DONT_FOLLOW;
    require(inotify_add_watch(*fd,path,mask)>=0,"mysql-binlog-dir");
    return *fd;
}

void w_bind_log(J cfg){
    J source=get(cfg,"source");
    if(!w_watches_log(source)&&!S(source,"driver","mysql"))return;
    void *start=mark();
    bool local=B(source,"internal");
    DB *reader=local?connect_db(cfg,get(cfg,"cdc")):source_db(source);
    if(!local&&S(source,"driver","mysql")){
        put(source,"mysqlVersion",integer(reader->version));
        if(!w_watches_log(source)){release(start);return;}
    }
    monitor();
    const char *query="SHOW MASTER STATUS";
    if(!local){
        J info=normalize_row(one(reader,"SELECT VERSION() AS release_name"));
        int major=0,minor=0;
        require(sscanf(V(info,"release_name"),"%d.%d",&major,&minor)==2,"source-version");
        if(major==9||(major==8&&minor>=2))query="SHOW BINARY LOG STATUS";
    }
    J cursor=normalize_row(one(reader,query));
    require(*V(cursor,"file"),"binlog-disabled");
    const char *name=V(cursor,"file");
    log_prefix(name);
    int *dir=alloc(sizeof *dir);
    *dir=open(log_dir(),O_DIRECTORY|O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
    require(*dir>=0,"mysql-binlog-dir");
    defer(close_file,dir);
    check_file(*dir,name,NULL);
    put(source,"binlogFile",txt(name));
    release(start);
}

static void close_dir(void *ptr){closedir(ptr);}

static void current_log(const char *prefix,Log *log){
    void *start=mark();
    DIR *dir=opendir(log_dir());
    require(dir!=NULL,"mysql-binlog-dir");
    defer(close_dir,dir);
    char latest[256]="";
    uint64_t number=0;
    struct dirent *entry;
    while((entry=readdir(dir))){
        if(!matches(prefix,entry->d_name))continue;
        uint64_t id=strtoull(entry->d_name+strlen(prefix),NULL,10);
        if(id>=number){
            number=id;
            snprintf(latest,sizeof latest,"%s",entry->d_name);
        }
    }
    require(*latest,"mysql-binlog-file");
    close(check_file(dirfd(dir),latest,log));
    release(start);
}

static bool log_changed(int fd,const char *prefix,Log *log){
    union {struct inotify_event align;char data[65536];} buffer;
    ssize_t size;
    do{size=read(fd,buffer.data,sizeof buffer.data);}while(size<0&&errno==EINTR);
    if(size<0&&errno==EAGAIN)return false;
    require(size>0,"mysql-binlog-dir");
    bool changed=false,rotated=false;
    for(ssize_t p=0;p<size;){
        struct inotify_event *event=(struct inotify_event *)(buffer.data+p);
        p+=sizeof *event+event->len;
        if(event->mask&(IN_MOVE_SELF|IN_DELETE_SELF|IN_IGNORED|IN_UNMOUNT))fail(503,"mysql-binlog-dir");
        if(event->mask&IN_Q_OVERFLOW){rotated=true;continue;}
        if(!event->len||(event->mask&IN_ISDIR)||!matches(prefix,event->name))continue;
        if(!eq(log->name,event->name)||(event->mask&(IN_CREATE|IN_DELETE|IN_MOVED_TO|IN_MOVED_FROM)))rotated=true;
        changed=true;
    }
    if(rotated){current_log(prefix,log);return true;}
    if(!changed)return false;
    void *start=mark();
    int *dir=alloc(sizeof *dir);
    *dir=open(log_dir(),O_DIRECTORY|O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
    require(*dir>=0,"mysql-binlog-dir");
    defer(close_file,dir);
    Log next;
    int binary_fd=check_file(*dir,log->name,&next);
    bool internal=next.device==log->device&&next.inode==log->inode&&w_only_internal(binary_fd,log->size,next.size);
    close(binary_fd);
    *log=next;
    release(start);
    return !internal;
}

void w_follow_log(J source){
    int fd=monitor();
    const char *prefix=log_prefix(V(source,"binlogFile"));
    Log log={0};
    current_log(prefix,&log);
    bool ready=true;
    int delay=-1;
    while(!stopping&&running()){
        if(ready){
            void *point=mark();
            alarm(1800);
            bool complete=w_sync_once(source);
            alarm(0);
            release(point);
            delay=complete?-1:delay<0?1000:W_MIN(30000,delay*2);
        }
        int signal=wake_wait(WAKE_SOURCE,delay,fd);
        ready=signal>=0||log_changed(fd,prefix,&log);
    }
}
