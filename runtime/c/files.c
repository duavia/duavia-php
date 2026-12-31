#include "vault.h"
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <ctype.h>
const char *home,*master,*root,*binary="duavia-cdc-c";

static char *path_for(const char *name){
    require(name&&*name&&!strchr(name,'/')&&!eq(name,".")&&!eq(name,".."),"invalid-path");
    return fmt("%s/%s",home,name);
}
void *read_file(const char *path,size_t *size){
    int fd=open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
    struct stat st;
    if(fd<0)fail(503,"file-open");
    if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_size>(256<<20)){
        close(fd);fail(503,"file-size");
    }
    size_t n=(size_t)st.st_size;
    char *data=alloc(n+1);
    for(size_t pos=0;pos<n;){
        ssize_t got=read(fd,data+pos,n-pos);
        if(got<0&&errno==EINTR)continue;
        if(got<=0){close(fd);fail(503,"file-read");}
        pos+=(size_t)got;
    }
    close(fd);
    if(size)*size=n;
    return data;
}
char *file_text(const char *path){return read_file(path,NULL);}
bool exists(const char *name){
    struct stat st;
    return lstat(path_for(name),&st)==0&&S_ISREG(st.st_mode);
}
char *load(const char *name){
    if(!exists(name))return copy("");
    char *s=file_text(path_for(name));
    size_t n=strlen(s);
    while(n&&isspace((unsigned char)s[n-1]))s[--n]=0;
    return s;
}
void write_file(const char *path,const void *data,size_t size){
    char *temp=fmt("%s.XXXXXX",path);
    int fd=mkstemp(temp);
    if(fd<0)fail(503,"file-open");
    size_t n=0;
    while(n<size){
        ssize_t k=write(fd,(const char*)data+n,size-n);
        if(k<0&&errno==EINTR)continue;
        if(k<=0)break;
        n+=(size_t)k;
    }
    int err=fsync(fd);
    if(close(fd)||err||n!=size||rename(temp,path)){
        unlink(temp);fail(503,"file-write");
    }
}
void save(const char *name,const char *text){write_file(path_for(name),text,strlen(text));}
void erase(const char *name){if(unlink(path_for(name))&&errno!=ENOENT)fail(503,"file-remove");}
