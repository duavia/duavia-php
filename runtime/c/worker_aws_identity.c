#include "worker.h"
#include <curl/curl.h>

typedef struct{char data[65537];size_t used;} MetaBody;

static size_t receive(void *buffer,size_t n,size_t count,void *arg){
    MetaBody *body=arg;
    if(n&&count>(sizeof body->data-1-body->used)/n)return 0;
    size_t bytes=n*count;
    memcpy(body->data+body->used,buffer,bytes);
    body->used+=bytes;
    return bytes;
}

static const char *meta(const char *url,const char *header,bool create){
    CURL *session=curl_easy_init();
    w_require(session!=NULL,503,"aws-metadata");
    MetaBody *body=alloc(sizeof(*body));
    struct curl_slist *headers=header?curl_slist_append(NULL,header):NULL;
    curl_easy_setopt(session,CURLOPT_URL,url);
    curl_easy_setopt(session,CURLOPT_PROXY,"");
    curl_easy_setopt(session,CURLOPT_TIMEOUT,3L);
    curl_easy_setopt(session,CURLOPT_CONNECTTIMEOUT,1L);
    curl_easy_setopt(session,CURLOPT_FOLLOWLOCATION,0L);
    curl_easy_setopt(session,CURLOPT_HTTPHEADER,headers);
    if(create)curl_easy_setopt(session,CURLOPT_CUSTOMREQUEST,"PUT");
    curl_easy_setopt(session,CURLOPT_WRITEFUNCTION,receive);
    curl_easy_setopt(session,CURLOPT_WRITEDATA,body);
    CURLcode rc=curl_easy_perform(session);
    long status=0;
    curl_easy_getinfo(session,CURLINFO_RESPONSE_CODE,&status);
    curl_easy_cleanup(session);
    curl_slist_free_all(headers);
    w_require(rc==CURLE_OK&&status==200&&body->used,503,"aws-metadata");
    return body->data;
}

J w_iam(void){
    const char *access=getenv("AWS_ACCESS_KEY_ID"),*secret=getenv("AWS_SECRET_ACCESS_KEY");
    if(access&&*access&&secret&&*secret){
        return O("accessKeyId",txt(access),"secretAccessKey",txt(secret),"sessionToken",txt(getenv("AWS_SESSION_TOKEN")));
    }
    const char *endpoint=getenv("AWS_CONTAINER_CREDENTIALS_RELATIVE_URI");
    J creds;
    if(endpoint&&*endpoint){
        require(endpoint[0]=='/'&&!strpbrk(endpoint," \r\n#\\"),"aws-metadata");
        creds=decode(meta(fmt("http://169.254.170.2%s",endpoint),NULL,false));
    }else{
        w_require(!eq(getenv("AWS_EC2_METADATA_DISABLED"),"true"),403,"aws-credentials");
        const char *token_value=meta("http://169.254.169.254/latest/api/token","X-aws-ec2-metadata-token-ttl-seconds: 60",true);
        require(!strpbrk(token_value,"\r\n"),"aws-metadata");
        const char *header=fmt("X-aws-ec2-metadata-token: %s",token_value);
        const char *base="http://169.254.169.254/latest/meta-data/iam/security-credentials/";
        char *role=copy(meta(base,header,false));
        role[strcspn(role,"\r\n")]=0;
        require(apiPattern("^[A-Za-z0-9_+=,.@-]{1,128}$",role),"aws-role");
        creds=decode(meta(fmt("%s%s",base,role),header,false));
    }
    return O("accessKeyId",get(creds,"AccessKeyId"),"secretAccessKey",get(creds,"SecretAccessKey"),"sessionToken",get(creds,"Token"));
}
