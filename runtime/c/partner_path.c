#include "partner.h"
#include <curl/curl.h>

void partner_path(const char *path,bool placeholder){
    require(*path=='/'&&!strstr(path,"//"),"invalid-path");
    J parts=adm_split(path,"/");
    each(parts,i){
        const char *part=str(at(parts,i));
        if(placeholder&&eq(part,"{id}")){placeholder=false;continue;}
        require(apiPattern("^(?:[A-Za-z0-9._~!$&'()*+,=:@-]|%[0-9a-fA-F]{2})+$",part),"invalid-path");
        int length=0;
        char *decoded=curl_easy_unescape(NULL,part,0,&length);
        require(decoded!=NULL,"invalid-path");
        defer(curl_free,decoded);
        require(length>0&&strlen(decoded)==(size_t)length&&apiID(txt(decoded),length)&&!eq(decoded,".")&&
            !eq(decoded,"..")&&!strpbrk(decoded,"/\\{}?#%"),"invalid-path");
    }
}

static void free_url(void *url){curl_url_cleanup(url);}

const char *partner_base(const char *url){
    require(adm_match(url,"https://[!-~]+")&&!strpbrk(url,"?#\\"),"invalid-endpoint");
    CURLU *u=curl_url();
    require(u!=NULL,"invalid-endpoint");
    defer(free_url,u);
    require(!curl_url_set(u,CURLUPART_URL,url,CURLU_DISALLOW_USER|CURLU_PATH_AS_IS),"invalid-endpoint");
    char *port=NULL;
    if(!curl_url_get(u,CURLUPART_PORT,&port,0)){
        defer(curl_free,port);
        require(eq(port,"443"),"invalid-endpoint");
    }
    char *base=copy(url),*path=strchr(base+8,'/');
    require(path!=base+8,"invalid-endpoint");
    if(path)partner_path(path,false);
    size_t n=strlen(base);
    if(base[n-1]=='/')base[n-1]=0;
    return base;
}
