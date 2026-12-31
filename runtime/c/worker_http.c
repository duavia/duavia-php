#include "worker.h"
#include <arpa/inet.h>
#include <netdb.h>
#include <curl/curl.h>

static bool ipv4_ok(uint32_t ip,bool internal){
    bool local=ip>>24==10||ip>>24==127||ip>>20==0xac1||ip>>16==0xc0a8;
    if(internal)return local;
    return !local&&ip>>24!=0&&ip>>28<14&&ip>>22!=0x191&&ip>>16!=0xa9fe&&
        ip>>8!=0xc00000&&ip>>8!=0xc00002&&ip>>8!=0xc05863&&ip>>15!=0x18c24&&
        ip>>8!=0xc63364&&ip>>8!=0xcb0071&&ip!=0xa83f8110;
}

static bool ipv6_ok(struct in6_addr *ip,bool internal){
    unsigned char *b=ip->s6_addr;
    if(IN6_IS_ADDR_V4MAPPED(ip)){
        uint32_t v4;
        memcpy(&v4,b+12,sizeof v4);
        return ipv4_ok(ntohl(v4),internal);
    }
    if(internal)return IN6_IS_ADDR_LOOPBACK(ip)||(b[0]&254)==252;
    return (b[0]&224)==32&&!(b[0]==32&&b[1]==1&&(b[2]<2||(b[2]==13&&b[3]==184)))&&
        !(b[0]==32&&b[1]==2)&&!(b[0]==63&&b[1]==255&&b[2]<16);
}

static void curl_free_url(void *ptr){curl_url_cleanup(ptr);}
static void free_address(void *ptr){freeaddrinfo(ptr);}

WorkerAddress worker_ip(const char *url,HttpPolicy policy){
    bool internal=policy==W_INTERNAL,sap_only=false;
    require(url&&!strncmp(url,"https://",8)&&!strpbrk(url,"#\\\r\n\t ")&&strlen(url)<=8192,"invalid-endpoint");
    const char *authority=url+8;
    require(!memchr(authority,'@',strcspn(authority,"/?")),"invalid-endpoint");
    CURLU *u=curl_url();
    w_require(u!=NULL,503,"url");
    defer(curl_free_url,u);
    require(!curl_url_set(u,CURLUPART_URL,url,CURLU_DISALLOW_USER|CURLU_PATH_AS_IS),"invalid-endpoint");
    char *host=NULL,*port=NULL;
    require(!curl_url_get(u,CURLUPART_HOST,&host,0),"invalid-host");
    defer(curl_free,host);
    require(*host&&host[strlen(host)-1]!='.'&&!strchr(host,'%'),"invalid-host");
    if(!curl_url_get(u,CURLUPART_PORT,&port,0)){
        defer(curl_free,port);
        sap_only=policy==W_SAP&&(eq(port,"44300")||eq(port,"44309"));
        require((internal||eq(port,"443")||sap_only)&&atoi(port)>0&&atoi(port)<=65535,"invalid-port");
    }
    if(host[0]=='['){host[strlen(host)-1]=0;host++;}
    struct addrinfo hints={.ai_family=AF_UNSPEC,.ai_socktype=SOCK_STREAM},*result=NULL;
    w_require(!getaddrinfo(host,port?port:"443",&hints,&result)&&result,503,"unknown-host");
    defer(free_address,result);
    char *address=alloc(INET6_ADDRSTRLEN);
    for(struct addrinfo *it=result;it;it=it->ai_next){
        void *ip;
        if(it->ai_family==AF_INET){
            struct in_addr *v=&((struct sockaddr_in*)it->ai_addr)->sin_addr;
            require(ipv4_ok(ntohl(v->s_addr),internal),"network-denied");
            ip=v;
        }else{
            require(it->ai_family==AF_INET6,"invalid-address");
            struct in6_addr *v=&((struct sockaddr_in6*)it->ai_addr)->sin6_addr;
            require(ipv6_ok(v,internal),"network-denied");
            ip=v;
        }
        if(it==result)require(inet_ntop(it->ai_family,ip,address,INET6_ADDRSTRLEN)!=NULL,"invalid-address");
    }
    return (WorkerAddress){address,sap_only};
}

J w_fetch(Channel *p,const char *method,const char *url,J headers,const char *body,size_t n,int maximum,int conn,int timeout,HttpPolicy policy){
    const char *ip=worker_ip(url,policy).ip;
    J request=O("action",txt("http"),"method",txt(method),"url",txt(url),"address",txt(ip),"headers",headers?headers:obj(),
        "body",txt(base64(body?body:"",n,false)),"maximum",integer(maximum),"connect",integer(conn),"timeout",integer(timeout));
    J out=w_command(p,request);
    if(S(out,"error","tls"))fail(422,"tls-or-signature");
    if(S(out,"error","too-large"))fail(422,"connector-response");
    w_require(S(out,"error","")&&I(out,"status")>=100&&I(out,"status")<=599,503,"network");
    size_t size=0;
    unsigned char *data=unbase64(V(out,"body"),&size);
    require(size<=(size_t)maximum,"connector-response");
    put(out,"body",bytes(data,size));
    return out;
}

J worker_http(const char *method,const char *url,J headers,const char *body,size_t n,int maximum){
    return w_fetch(NULL,method,url,headers,body,n,maximum,5,30,W_PUBLIC);
}

J w_http_result(J reply){
    int code=I(reply,"status");
    if(code>=200&&code<300)return w_result("accepted",code,NULL,0);
    return w_result(code>=500||code==429||code==408?"retry":"failed",code,fmt("http-%d",code),I(reply,"after"));
}
