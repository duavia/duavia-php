#include "worker.h"
#include <openssl/hmac.h>

J w_sign_headers(const char *url,const char *method,J headers,const char *body,size_t n,J key){
    size_t size=0;
    unsigned char *secret=unbase64(V(key,"value"),&size);
    w_require(size==32&&*V(key,"id"),403,"signature-credential");
    unsigned char digest[EVP_MAX_MD_SIZE];unsigned int length=0;
    w_require(EVP_Digest(body,n,digest,&length,EVP_sha256(),NULL)==1,503,"signature");
    const char *content=fmt("sha-256=:%s:",base64(digest,length,false));
    long long now=(long long)time(NULL);
    const char *params=fmt("(\"@method\" \"@target-uri\" \"content-digest\" \"idempotency-key\");"
        "created=%lld;expires=%lld;nonce=\"%s\";keyid=\"%s\";alg=\"hmac-sha256\"",now,now+120,uuid(),V(key,"id"));
    const char *message=fmt("\"@method\": %s\n\"@target-uri\": %s\n\"content-digest\": %s\n"
        "\"idempotency-key\": %s\n\"@signature-params\": %s",method,url,content,V(headers,"Idempotency-Key"),params);
    w_require(HMAC(EVP_sha256(),secret,32,(const unsigned char*)message,strlen(message),digest,&length)!=NULL,503,"signature");
    put(headers,"Content-Digest",txt(content));
    put(headers,"Signature-Input",txt(fmt("sig1=%s",params)));
    put(headers,"Signature",txt(fmt("sig1=:%s:",base64(digest,length,false))));
    return headers;
}
