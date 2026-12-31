#include "worker.h"
#include <openssl/hmac.h>
#include <libxml/parser.h>
#include <curl/curl.h>

static const char *hexadecimal(const unsigned char *data){
    char *result=alloc(65);
    for(int i=0;i<32;i++)snprintf(result+i*2,3,"%02x",data[i]);
    return result;
}

static const char *hash(const char *text){
    unsigned char digest[EVP_MAX_MD_SIZE];
    unsigned int length=0;
    w_require(EVP_Digest(text,strlen(text),digest,&length,EVP_sha256(),NULL)==1&&length==32,503,"aws-signature");
    return hexadecimal(digest);
}

static unsigned char *sign(const void *key,size_t size,const char *message){
    unsigned char *result=alloc(32);
    unsigned int length=0;
    w_require(HMAC(EVP_sha256(),key,(int)size,(const unsigned char *)message,strlen(message),result,&length)&&length==32,
        503,"aws-signature");
    return result;
}

static J signed_headers(J id,const char *service,const char *host,const char *type,const char *body,const char *action){
    const char *region=V(id,"region");
    if(!get(id,"accessKeyId")&&!get(id,"secretAccessKey"))id=w_iam();
    const char *access=V(id,"accessKeyId"),*secret=V(id,"secretAccessKey"),*session=V(id,"sessionToken");
    w_require(*access&&*secret,403,"aws-credentials");
    time_t timestamp=time(NULL);
    struct tm utc;
    gmtime_r(&timestamp,&utc);
    char day[12],stamp[24];
    strftime(day,sizeof day,"%Y%m%d",&utc);
    strftime(stamp,sizeof stamp,"%Y%m%dT%H%M%SZ",&utc);
    J headers=O("content-type",txt(type),"host",txt(host),"x-amz-date",txt(stamp));
    if(*session)put(headers,"x-amz-security-token",txt(session));
    if(eq(service,"sqs"))put(headers,"x-amz-target",txt(fmt("AmazonSQS.%s",action)));
    J fields=apiKeys(headers);
    const char *names="",*canonical="";
    each(fields,i){
        const char *key=str(at(fields,i));
        names=fmt("%s%s%s",names,i?";":"",key);
        canonical=fmt("%s%s:%s\n",canonical,key,V(headers,key));
    }
    const char *request=fmt("POST\n/\n\n%s\n%s\n%s",canonical,names,hash(body));
    const char *scope=fmt("%s/%s/%s/aws4_request",day,region,service);
    const char *message=fmt("AWS4-HMAC-SHA256\n%s\n%s\n%s",stamp,scope,hash(request));
    const char *initial=fmt("AWS4%s",secret);
    unsigned char *key=sign(initial,strlen(initial),day);
    key=sign(key,32,region);
    key=sign(key,32,service);
    key=sign(key,32,"aws4_request");
    const char *signature=hexadecimal(sign(key,32,message));
    put(headers,"Authorization",txt(fmt("AWS4-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s",access,scope,names,signature)));
    return headers;
}

static const char *sns_body(const char *action,J input){
    const char *body=fmt("Action=%s&Version=2010-03-31",action);
    apiEachObject(input,key,value){
        char *encoded=curl_easy_escape(NULL,str(value),0);
        require(encoded!=NULL,"aws-encoding");
        defer(curl_free,encoded);
        body=fmt("%s&%s=%s",body,key,encoded);
    }
    return body;
}

static J element(xmlNode *node,int depth){
    require(depth<24,"aws-response");
    J pairs=obj(),items=arr();
    for(xmlNode *child=node->children;child;child=child->next){
        if(child->type!=XML_ELEMENT_NODE)continue;
        J value=element(child,depth+1);
        const char *name=(const char *)child->name;
        if(eq(name,"member"))push(items,value);
        else if(eq(name,"entry"))put(pairs,V(value,"key"),get(value,"value"));
        else put(pairs,name,value);
    }
    if(len(items))return items;
    if(len(pairs))return pairs;
    xmlChar *text=xmlNodeGetContent(node);
    J value=txt((const char *)text);
    xmlFree(text);
    return value;
}

static void xml_close(void *doc){xmlFreeDoc(doc);}

J w_aws_call(Channel *p,J id,const char *service,const char *action,J inputs){
    const char *region=V(id,"region");
    require(apiPattern("^[a-z0-9-]{3,48}$",region),"invalid-aws-region");
    const char *host=fmt("%s.%s.amazonaws.com",service,region);
    bool sns=eq(service,"sns");
    const char *media=sns?"application/x-www-form-urlencoded; charset=utf-8":"application/x-amz-json-1.0";
    const char *body=sns?sns_body(action,inputs):json(inputs);
    J headers=signed_headers(id,service,host,media,body,action);
    J reply=w_fetch(p,"POST",fmt("https://%s/",host),headers,body,strlen(body),4<<20,4,10,0);
    int status=I(reply,"status");
    if(status<200||status>=300){
        const char *error=V(reply,"body");
        if(status==429||status==408||status>=500||strstr(error,"Throttl"))fail(503,"aws-service");
        fail(status==403?403:422,"aws-service");
    }
    if(!sns)return w_decode(reply,"body");
    xmlDoc *doc=xmlReadMemory(V(reply,"body"),(int)len(get(reply,"body")),NULL,NULL,XML_PARSE_NONET|XML_PARSE_NOERROR|XML_PARSE_NOWARNING);
    require(doc!=NULL,"aws-response");
    defer(xml_close,doc);
    require(!doc->intSubset&&!doc->extSubset&&xmlDocGetRootElement(doc),"aws-response");
    J result=element(xmlDocGetRootElement(doc),0);
    return get(result,fmt("%sResult",action));
}
