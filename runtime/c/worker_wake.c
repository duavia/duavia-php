#include "service.h"
#include <errno.h>
#include <poll.h>
#include <sys/eventfd.h>

volatile sig_atomic_t stopping;
static int signals[3]={-1,-1,-1};

void wake_init(void){
    for(size_t i=0;i<3;i++){
        signals[i]=eventfd(0,EFD_NONBLOCK|EFD_CLOEXEC);
        if(signals[i]<0)fail(503,"worker-events");
    }
}

void wake_post(unsigned flags){
    for(unsigned i=0;i<3;i++){
        if(!(flags&(1u<<i))||signals[i]<0)continue;
        int sent;
        do{sent=eventfd_write(signals[i],1);}while(sent<0&&errno==EINTR);
        if(sent<0&&errno!=EAGAIN)fprintf(stderr,"Duavia worker wake failed\n");
    }
}

int wake_wait(unsigned flag,int timeout,int extra){
    int fd=signals[flag==WAKE_OUTBOX?0:flag==WAKE_DELIVERY?1:2];
    struct pollfd fds[]={{.fd=fd,.events=POLLIN},{.fd=extra,.events=POLLIN}};
    int ready;
    do{ready=poll(fds,2,timeout);}while(ready<0&&errno==EINTR&&!stopping);
    if(stopping||!ready)return 0;
    if(ready<0||((fds[0].revents|fds[1].revents)&(POLLERR|POLLNVAL|POLLHUP)))fail(503,"worker-events");
    if(fds[0].revents&POLLIN){
        eventfd_t n;
        int result;
        do{result=eventfd_read(fd,&n);}while(result<0&&errno==EINTR);
        if(result<0&&errno!=EAGAIN)fail(503,"worker-events");
        return 1;
    }
    return -1;
}
