#include "runtime.h"
#include <arpa/inet.h>
#include <glob.h>
#include <ctype.h>

static unsigned address(const char *s,unsigned char *data){
    if(inet_pton(AF_INET,s,data)==1)return 32;
    if(inet_pton(AF_INET6,s,data)==1)return 128;
    fail(422,"invalid-address");
}
static const char *proxies(void){
    const char *env=getenv("DUAVIA_TRUSTED_PROXIES"),*directives="";
    if(!env||!*env)return "";
    char *raw=copy(env),*next;
    for(char *s=strtok_r(raw," \t\r\n",&next);s;s=strtok_r(NULL," \t\r\n",&next)){
        char *slash=strchr(s,'/');
        if(slash)*slash++=0;
        unsigned char data[16];
        unsigned width=address(s,data);
        if(slash)require(strlen(slash)<=3&&strspn(slash,"0123456789")==strlen(slash),"invalid-proxy");
        unsigned bits=slash?(unsigned)atoi(slash):width;
        require(bits&&bits<=width,"invalid-proxy");
        for(unsigned j=bits;j<width;j++)require(!(data[j/8]&(128u>>(j%8))),"invalid-proxy");
        directives=fmt("%sset_real_ip_from %s/%u;\n",directives,s,bits);
    }
    return *directives?fmt("%sreal_ip_header X-Forwarded-For;\nreal_ip_recursive on;",directives):"";
}
static char *fpm(void){
    char *env=getenv("DUAVIA_FPM");
    if(env&&*env)return env;
    char *next;
    for(char *dir=strtok_r(copy(getenv("PATH")),":",&next);dir;dir=strtok_r(NULL,":",&next)){
        glob_t matches={0};
        char *found=NULL;
        if(!glob(fmt("%s/php*fpm*",dir),0,NULL,&matches)){
            for(size_t i=0;i<matches.gl_pathc;i++){
                char *file=matches.gl_pathv[i],*p=strrchr(file,'/')+4;
                p+=strspn(p,"0123456789.");
                if(strncmp(p,"-fpm",4))continue;
                p+=4;
                if(!p[strspn(p,"0123456789.")]&&!access(file,X_OK)){found=copy(file);break;}
            }
        }
        globfree(&matches);
        if(found)return found;
    }
    fail(503,"php-fpm");
}
static void render(const char *web,const char *name,J vars){
    char *s=file_text(fmt("%s/%s",web,name));
    const char *out="";
    while(*s){
        char *p=strchr(s,'@');
        if(!p)break;
        char *end=p+1;
        while(isalpha((unsigned char)*end))end++;
        const char *key=fmt("%.*s",(int)(end-p-1),p+1);
        out=fmt("%s%.*s%s",out,(int)(p-s),s,has(vars,key)?val(vars,key):fmt("@%s",key));
        s=end;
    }
    save(name,fmt("%s%s",out,s));
}
pid_t web_backend(void){
    char *web=fmt("%s/web",root);
    const char *bind=getenv("DUAVIA_BIND");
    if(!bind||!*bind)bind="127.0.0.1";
    unsigned char addr[16];
    if(address(bind,addr)==128)bind=fmt("[%s]",bind);
    J vars=O("home",txt(home),"master",txt(master),"web",txt(web),"static",txt(fmt("%s/static",root)),
        "bind",txt(bind),"proxies",txt(proxies()));
    render(web,"nginx.conf",vars);
    if(!access(fmt("%s/pool.conf",web),F_OK)){
        render(web,"pool.conf",vars);
        return launch((char *[]){fpm(),"-F","-y",fmt("%s/pool.conf",home),NULL});
    }
    if(!access(fmt("%s/duavia.jar",web),F_OK))
        return launch((char *[]){"java",fmt("-Dduavia.root=%s",root),"-jar",fmt("%s/duavia.jar",web),NULL});
    char *js=fmt("%s/server.mjs",web);
    if(access(js,R_OK))fail(503,"web-runtime");
    return launch((char *[]){"node",js,NULL});
}
pid_t nginx(void){
    return launch((char *[]){"nginx","-e","stderr","-p",fmt("%s/",home),"-c",fmt("%s/nginx.conf",home),NULL});
}
