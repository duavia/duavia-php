#include "recovery.h"
#include <grp.h>
#include <sys/prctl.h>
#include <sys/wait.h>

static unsigned char *current_key(void){
    size_t size=0;
    unsigned char *key=read_file(master,&size);
    require(size==32,"invalid-master");
    return key;
}

static unsigned char *next_key(void){
    struct stat status;
    require(lstat(pending,&status)==0&&S_ISREG(status.st_mode)&&status.st_uid==geteuid()&&
        !(status.st_mode&0077)&&status.st_size==96,"invalid-rotation");
    size_t size=0;
    unsigned char *payload=read_file(pending,&size);
    require(size==96,"invalid-rotation");
    const char *id=md5hex(current_key(),32);
    require((!CRYPTO_memcmp(payload,id,32)||!CRYPTO_memcmp(payload+32,id,32))&&
        !CRYPTO_memcmp(payload+32,md5hex(payload+64,32),32),"invalid-rotation");
    return payload+64;
}

static void prepare(void){
    if(!present(pending)){
        require(exists("paused"),"pause-required");
        unsigned char data[96];
        random_data(data+64,32);
        memcpy(data,md5hex(current_key(),32),32);
        memcpy(data+32,md5hex(data+64,32),32);
        store(base,"rotation",data,sizeof data,0400,false);
        OPENSSL_cleanse(data,sizeof data);
    }
    next_key();
    sync_folder(base);
}

static void child(int input,int output,pid_t parent){
    prctl(PR_SET_PDEATHSIG,SIGKILL);
    if(getppid()!=parent||dup2(input,STDIN_FILENO)<0||dup2(output,STDOUT_FILENO)<0)_exit(126);
    w_close_fds();
    if(docker){
        execlp("docker","docker","compose","--project-directory",base,"-f",fmt("%s/compose.yaml",base),
            "run","--rm","--no-deps","-T","--pull","never","--entrypoint","/app/bin/duavia-recovery",
            "duavia","switch",(char *)NULL);
    }else{
        const char *file=fmt("%s/native/bin/duavia-recovery",base);
        if(geteuid()==0&&(setgroups(0,NULL)||setgid(uid_for("DUAVIA_GID"))||setuid(uid_for("DUAVIA_UID"))))_exit(126);
        if(chdir(base)||clearenv()||setenv("DUAVIA_HOME",home,1)||setenv("DUAVIA_MASTER",master,1))_exit(126);
        execl(file,file,"switch",(char *)NULL);
    }
    _exit(127);
}

static void stop_child(void *arg){
    pid_t pid=*(pid_t *)arg;
    if(pid>0){kill(pid,SIGKILL);waitpid(pid,NULL,0);}
}

static void rotate(void){
    unsigned char *key=next_key();
    store(home,"paused","1",1,0600,true);
    int input[2],output[2];
    require(!pipe(input)&&!pipe(output),"rotation-pipe");
    pid_t *pid=alloc(sizeof(pid_t));
    pid_t parent=getpid();
    *pid=fork();
    if(!*pid)child(input[0],output[1],parent);
    require(*pid>0,"rotation-process");
    defer(stop_child,pid);
    close(input[0]);close(output[1]);
    exact_write(input[1],key,32);
    char id[33];
    exact_read(output[0],id,sizeof id);
    require(id[32]=='\n'&&!CRYPTO_memcmp(id,md5hex(key,32),32),"rotation-incomplete");
    if(CRYPTO_memcmp(current_key(),key,32))store(base,"master",key,32,0400,true);
    sync_folder(base);
    require(!CRYPTO_memcmp(current_key(),key,32),"rotation-incomplete");
    exact_write(input[1],"1",1);
    close(input[1]);close(output[0]);
    int status=0;
    pid_t waited;
    do{waited=waitpid(*pid,&status,0);}while(waited<0&&errno==EINTR);
    *pid=0;
    require(waited>0&&WIFEXITED(status)&&WEXITSTATUS(status)==0,"rotation-incomplete");
}

void rotate_host(const char *action){
    if(eq(action,"prepare"))prepare();
    else if(eq(action,"rotate"))rotate();
    else{
        check_status(true);
        require(!CRYPTO_memcmp(current_key(),next_key(),32)&&!unlink(pending),"rotation-incomplete");
        sync_folder(base);
    }
}
