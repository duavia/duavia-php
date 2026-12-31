#include "worker.h"
#include <errno.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/un.h>

static int64_t now_ms(void){
    struct timespec time;
    clock_gettime(CLOCK_MONOTONIC,&time);
    return (int64_t)time.tv_sec*1000+time.tv_nsec/1000000;
}

static bool ready(int fd,short events,int64_t until){
    struct pollfd item={.fd=fd,.events=events};
    while(!stopping){
        int64_t left=until-now_ms();
        if(left<=0)return false;
        int n=poll(&item,1,(int)left);
        if(n<0&&errno==EINTR)continue;
        return n>0&&(item.revents&events);
    }
    return false;
}

static bool exchange(int fd,struct sockaddr_un *address,const char *line,char *buffer){
    int64_t until=now_ms()+35000;
    if(connect(fd,(struct sockaddr *)address,sizeof *address)<0){
        if(errno!=EINPROGRESS||!ready(fd,POLLOUT,until))return false;
        int error=0;
        socklen_t size=sizeof error;
        if(getsockopt(fd,SOL_SOCKET,SO_ERROR,&error,&size)<0||error)return false;
    }
    size_t left=strlen(line);
    while(left){
        if(!ready(fd,POLLOUT,until))return false;
        ssize_t sent=send(fd,line,left,MSG_NOSIGNAL);
        if(sent<0&&(errno==EINTR||errno==EAGAIN))continue;
        if(sent<=0)return false;
        line+=sent;
        left-=(size_t)sent;
    }
    size_t used=0;
    while(used<65536&&ready(fd,POLLIN,until)){
        ssize_t n=recv(fd,buffer+used,65536-used,0);
        if(n<0&&(errno==EINTR||errno==EAGAIN))continue;
        if(n<=0||memchr(buffer+used,0,(size_t)n))return false;
        char *end=memchr(buffer+used,'\n',(size_t)n);
        if(end){
            *end=0;
            return true;
        }
        used+=(size_t)n;
    }
    return false;
}

static J deliver(J args){
    struct sockaddr_un address={.sun_family=AF_UNIX};
    int n=snprintf(address.sun_path,sizeof address.sun_path,"%s/network.sock",home);
    if(n<0||(size_t)n>=sizeof address.sun_path)return NULL;
    const char *line=fmt("%s\n",json(A(txt("deliver"),args)));
    char *buffer=alloc(65536);
    int fd=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC|SOCK_NONBLOCK,0);
    if(fd<0)return NULL;
    bool complete=exchange(fd,&address,line,buffer);
    close(fd);
    return complete?decode(buffer):NULL;
}

J w_network(J job,bool invalid){
    J event=w_decode(job,"body");
    if(invalid||get(job,"request_id")||!get(job,"event_id")||!S(event,"event_id",V(job,"event_id"))||
        !S(event,"delivery_id",V(job,"delivery_id"))||!S(event,"object_key",V(job,"object_key"))||
        !apiIn(V(event,"operation"),"create update delete")||has(event,"batch_id")||has(event,"_rest"))
        return w_result("blocked",0,"network-denied",0);
    J reply=deliver(A(get(job,"scope_id"),get(job,"destination_id"),get(job,"delivery_id"),event));
    if(apiArray(reply)&&len(reply)==2&&apiInt(at(reply,0))){
        int64_t code=num(at(reply,0));
        J receipt=at(reply,1);
        if(code==202&&apiID(get(receipt,"request_id"),96)&&apiID(get(receipt,"status"),64))
            return w_result("accepted",0,NULL,0);
        if(code==403||code==422)return w_result("blocked",0,"network-denied",0);
    }
    return w_result("retry",0,"network-offline",0);
}
