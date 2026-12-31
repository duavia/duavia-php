#include "worker.h"

static const char *pattern="^https://api\\.cloudflare\\.com/client/v4/accounts/[a-fA-F0-9]{32}/queues/[a-fA-F0-9]{32}$";

J w_queue_identity(J route){
    J secret=worker_secret(route,V(route,"channel"));
    J identity=w_decode(secret,"value");
    w_require(apiMap(identity),403,"queue-credential");
    return identity;
}

static J request(Channel *p,J identity,const char *url,const char *suffix,J payload){
    w_require(apiPattern(pattern,url)&&*V(identity,"token"),403,"cloudflare-token");
    J headers=O("Authorization",txt(fmt("Bearer %s",V(identity,"token"))),"Content-Type",txt("application/json"));
    const char *body=payload?json(payload):"";
    J reply=w_fetch(p,payload?"POST":"GET",fmt("%s%s",url,suffix),headers,body,strlen(body),4<<20,4,14,0);
    int status=I(reply,"status");
    if(status==401||status==403)fail(403,"cloudflare-token");
    if(status>=500||status==408||status==425||status==429){
        if(p)return reply;
        fail(503,"cloudflare-service");
    }
    J data=w_decode(reply,"body");
    require(status>=200&&status<300&&B(data,"success"),"cloudflare-queue");
    put(reply,"result",get(data,"result"));
    return reply;
}

void worker_validate_queues(J route,J identity){
    if(S(route,"channel","aws")){w_aws_validate(route,identity);return;}
    require(S(route,"channel","cloudflare"),"queue-channel");
    const char *in=V(route,"inbound_queue_url"),*out=V(route,"queue_url");
    require(!eq(in,out)&&(*out||!*V(route,"destination")),"cloudflare-config");
    const char *urls[]={in,out};
    for(int i=0;i<2;i++){
        if(!*urls[i])continue;
        J reply=request(NULL,identity,urls[i],"",NULL);
        require(S(get(reply,"result"),"queue_id",strrchr(urls[i],'/')+1),"cloudflare-queue");
    }
}

J w_cloud_publish(Channel *channel,J route,J job){
    J event=w_public(w_decode(job,"body"));
    require(strlen(json(event))<=128000,"message-too-large");
    J body=O("body",event,"content_type",txt("json"));
    J reply=request(channel,w_queue_identity(route),V(route,"queue_url"),"/messages",body);
    int status=I(reply,"status");
    if(status>=300)return w_result("retry",status,"cloudflare-service",I(reply,"after"));
    return w_result(*V(route,"destination")?"queued":"published",status,NULL,0);
}

static bool consume(J route,J settings,const char *kind,J message){
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        rollback(sql);
        return false;
    }
    const char *raw=V(message,"body"),*type=V(get(message,"metadata"),"CF-Content-Type");
    if(!*type||apiIn(type,"bytes json"))raw=(const char *)unbase64(raw,NULL);
    else require(eq(type,"text"),"queue-payload");
    w_consume(route,settings,kind,decode(raw));
    handler=old;
    return true;
}

void w_pull(J route,J settings,const char *kind){
    J identity=w_queue_identity(route);
    const char *queue=V(route,kind);
    J input=O("batch_size",integer(eq(kind,"inbound_queue_url")?10:1),
        "visibility_timeout_ms",integer(W_MIN(43200,I(settings,"lease_seconds"))*1000));
    J reply=request(NULL,identity,queue,"/messages/pull",input);
    J messages=get(get(reply,"result"),"messages"),acks=arr(),retries=arr();
    if(!len(messages))return;
    each(messages,i){
        J message=at(messages,i),item=apiSelect(message,"lease_id");
        if(consume(route,settings,kind,message)){push(acks,item);continue;}
        J cmd=apiSelect(settings,"retry_seconds retry_cap_seconds");
        put(cmd,"action",txt("queueRetry"));
        put(cmd,"failures",integer(W_MAX(0,I(message,"attempts")-1)));
        put(item,"delay_seconds",get(w_command(NULL,cmd),"delay"));
        push(retries,item);
    }
    J output=request(NULL,identity,queue,"/messages/ack",O("acks",acks,"retries",retries));
    J saved=get(output,"result");
    w_require(!len(retries)&&!len(get(saved,"warnings"))&&
        (!has(saved,"ackCount")||(size_t)I(saved,"ackCount")==len(acks)),503,"cloudflare-queue");
}
