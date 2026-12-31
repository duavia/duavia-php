#include "admin.h"
#include "worker.h"
#include <ctype.h>

J adm_regions(void){
    return adm_split("af-south-1 ap-east-1 ap-east-2 ap-northeast-1 ap-northeast-2 ap-northeast-3 "
        "ap-south-1 ap-south-2 ap-southeast-1 ap-southeast-2 ap-southeast-3 ap-southeast-4 ap-southeast-5 "
        "ap-southeast-6 ap-southeast-7 ca-central-1 ca-west-1 eu-central-1 eu-central-2 eu-north-1 eu-south-1 eu-south-2 "
        "eu-west-1 eu-west-2 eu-west-3 il-central-1 me-central-1 me-south-1 mx-central-1 sa-east-1 us-east-1 us-east-2 us-west-1 us-west-2"," ");
}

static J retained(J route,const char *kind){
    J row=one(sql,"SELECT material FROM ixl_credentials WHERE scope_id=? AND connection_id=? AND kind=? "
        "AND status='active' AND revoked_at IS NULL AND valid_from<=UTC_TIMESTAMP(6) "
        "AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6)) ORDER BY valid_from DESC LIMIT 1 FOR UPDATE",
        get(route,"scope_id"),get(route,"connection_id"),txt(kind));
    if(!row)fail(409,eq(kind,"aws")?"aws-key-required":"cloudflare-token-required");
    J auth=decode(unseal(val(row,"material")));
    require(json_object_is_type(auth,json_type_object),"invalid-key");
    return auth;
}

static J queue_url(J aws,const char *key){
    const char *name=adm_string(aws,key);
    if(!*name)return NULL;
    require(adm_match(name,"[A-Za-z0-9_-]{1,80}"),"invalid-queue-url");
    return txt(fmt("https://sqs.%s.amazonaws.com/%s/%s",val(aws,"region"),val(aws,"account"),name));
}

static J aws_config(J aws,J route){
    const char *mode=adm_string(aws,"mode"),*region=adm_string(aws,"region"),*account=adm_string(aws,"account");
    require(contains(adm_regions(),region)&&adm_match(account,"[0-9]{12}"),"invalid-aws-region");
    require(adm_in(mode,"combined sqs sns"),"aws-route");
    if(!eq(mode,"sqs")){
        require(adm_match(adm_string(aws,"topic"),"[A-Za-z0-9_-]{1,256}"),"invalid-sns-topic");
        put(route,"topic_arn",txt(fmt("arn:aws:sns:%s:%s:%s",region,account,val(aws,"topic"))));
        put(route,"sns_dlq",queue_url(aws,"snsErrors"));
    }
    if(!eq(mode,"sns")){
        put(route,"queue_url",queue_url(aws,"output"));
        put(route,"inbound_queue_url",queue_url(aws,"input"));
        if(get(route,"queue_url"))put(route,"sqs_dlq",queue_url(aws,"sqsErrors"));
    }
    J output=get(route,"queue_url"),input=get(route,"inbound_queue_url");
    require(!eq(mode,"sns")||!get(route,"destination"),"aws-route");
    require(!eq(mode,"sqs")||output||input,"aws-route");
    require(!eq(mode,"combined")||(output&&get(route,"sns_dlq")),"aws-route");
    require(!output||(get(route,"destination")&&get(route,"sqs_dlq")),"aws-route");
    const char *method=adm_string(aws,"auth");
    if(eq(method,"keep")){
        J old=retained(route,"aws");
        put(old,"region",txt(region));
        return old;
    }
    J auth=O("region",txt(region));
    if(eq(method,"iam"))return auth;
    require(eq(method,"keys"),"aws-key-required");
    require(adm_match(adm_string(aws,"accessKeyId"),"[A-Za-z0-9]{16,128}")&&
        adm_match(adm_string(aws,"secretAccessKey"),"[A-Za-z0-9+/=]{32,128}"),"aws-key-invalid");
    put(auth,"accessKeyId",get(aws,"accessKeyId"));
    put(auth,"secretAccessKey",get(aws,"secretAccessKey"));
    if(*adm_string(aws,"sessionToken")){
        require(adm_secret(val(aws,"sessionToken"),8192),"aws-key-invalid");
        put(auth,"sessionToken",get(aws,"sessionToken"));
    }
    return auth;
}

static char *cloud_id(const char *text){
    require(adm_match(text,"[A-Fa-f0-9]{32}"),"cloudflare-config");
    char *result=copy(text);
    for(char *p=result;*p;p++)*p=(char)tolower((unsigned char)*p);
    return result;
}

static J cloud_config(J cf,J route){
    const char *account=cloud_id(adm_string(cf,"account"));
    for(int i=0;i<2;i++){
        const char *id=adm_string(cf,i?"output":"input");
        if(*id)put(route,i?"queue_url":"inbound_queue_url",
            txt(fmt("https://api.cloudflare.com/client/v4/accounts/%s/queues/%s",account,cloud_id(id))));
    }
    require(!eq(val(route,"queue_url"),val(route,"inbound_queue_url")),"duplicate-queue");
    const char *secret=adm_string(cf,"token");
    if(!*secret)secret=val(retained(route,"cloudflare"),"token");
    require(adm_secret(secret,2048),"cloudflare-token");
    return O("token",txt(secret));
}

J adm_queue(J body,J route){
    if(eq(val(route,"channel"),"https"))return NULL;
    J auth=eq(val(route,"channel"),"cloudflare")?cloud_config(get(body,"cloudflare"),route):aws_config(get(body,"aws"),route);
    worker_validate_queues(route,auth);
    for(int i=0;i<2;i++){
        J queue=get(route,i?"inbound_queue_url":"queue_url");
        if(queue&&one(sql,"SELECT connection_id FROM ixl_connections WHERE NOT (scope_id=? AND connection_id=?) "
            "AND (queue_url=? OR inbound_queue_url=?) LIMIT 1 FOR UPDATE",get(route,"scope_id"),get(route,"connection_id"),queue,queue))
            fail(409,"queue-owner");
    }
    return auth;
}
