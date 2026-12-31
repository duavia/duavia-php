#include "worker.h"
#include <strings.h>

static const char *arn(J id,const char *url){
    if(!*url)return "";
    const char *prefix=fmt("https://sqs.%s.amazonaws.com/",V(id,"region"));
    size_t n=strlen(prefix);
    require(!strncmp(url,prefix,n)&&apiPattern("^[0-9]{12}/[A-Za-z0-9_-]{1,80}$",url+n),"invalid-queue-url");
    return fmt("arn:aws:sqs:%s:%.12s:%s",V(id,"region"),url+n,url+n+13);
}

static J attributes(Channel *channel,J id,const char *queue,const char *fields){
    arn(id,queue);
    J input=O("QueueUrl",txt(queue),"AttributeNames",apiWords(fields));
    J result=w_aws_call(channel,id,"sqs","GetQueueAttributes",input);
    return get(result,"Attributes");
}

static void policy(J id,J attrs,const char *queue,const char *topic){
    J entries=get(w_decode(attrs,"Policy"),"Statement");
    bool matched=false;
    require(apiArray(entries)&&get(attrs,"RedrivePolicy"),"sqs-policy");
    each(entries,i){
        J rule=at(entries,i);
        if(!S(rule,"Effect","Allow"))continue;
        J principal=get(rule,"Principal");
        require(len(principal)==1&&S(rule,"Resource",arn(id,queue))&&
            !strcasecmp(V(rule,"Action"),"sqs:sendmessage"),"queue-access");
        if(*topic){
            const char *source="";
            apiEachObject(get(get(rule,"Condition"),"ArnEquals"),name,value){
                if(!strcasecmp(name,"aws:sourcearn"))source=str(value);
            }
            require(S(principal,"Service","sns.amazonaws.com")&&eq(source,topic),"sns-principal");
        }else require(apiPattern("^arn:aws:iam::[0-9]{12}:role/[a-zA-Z0-9_+=,.@/-]+$",V(principal,"AWS")),"inbound-producer");
        matched=true;
    }
    require(matched,"sqs-policy");
}

static int outbound(Channel *p,J route,J id){
    const char *q=V(route,"queue_url"),*topic=V(route,"topic_arn");
    if(*topic){
        const char *prefix=fmt("arn:aws:sns:%s:",V(id,"region"));
        require(!strncmp(topic,prefix,strlen(prefix))&&apiPattern("^[0-9]{12}:[a-zA-Z0-9_-]{1,256}$",
            topic+strlen(prefix)),"invalid-sns-topic");
        J list=w_aws_call(p,id,"sns","ListSubscriptionsByTopic",O("TopicArn",txt(topic)));
        require(!*V(list,"NextToken")&&len(get(list,"Subscriptions"))==1,"dedicated-topic");
        J sub=at(get(list,"Subscriptions"),0);
        if(*q)require(S(sub,"Protocol","sqs")&&S(sub,"Endpoint",arn(id,q)),"invalid-subscription");
        J reply=w_aws_call(p,id,"sns","GetSubscriptionAttributes",apiSelect(sub,"SubscriptionArn"));
        J detail=get(reply,"Attributes");
        if(get(route,"sns_dlq"))require(S(w_decode(detail,"RedrivePolicy"),"deadLetterTargetArn",
            arn(id,V(route,"sns_dlq"))),"sns-dead-letter");
        if(*q)require(!has(detail,"FilterPolicy")&&B(detail,"RawMessageDelivery"),"invalid-raw-delivery");
    }
    if(!*q)return 262144;
    J attrs=attributes(p,id,q,"Policy RedrivePolicy MaximumMessageSize");
    policy(id,attrs,q,topic);
    require(S(w_decode(attrs,"RedrivePolicy"),"deadLetterTargetArn",arn(id,V(route,"sqs_dlq"))),"sqs-dead-letter");
    return *topic?W_MIN(262144,I(attrs,"MaximumMessageSize")):I(attrs,"MaximumMessageSize");
}

static void depth(J route,J id,J snapshot){
    const char *names[]={"sns_dlq","sqs_dlq"};
    for(int i=0;i<2;i++){
        const char *q=V(route,names[i]);
        if(!*q)continue;
        J attrs=attributes(NULL,id,q,"ApproximateNumberOfMessages");
        put(snapshot,names[i],integer(I(attrs,"ApproximateNumberOfMessages")));
    }
}

void w_aws_monitor(J route,J snapshot){depth(route,w_queue_identity(route),snapshot);}

void w_aws_validate(J route,J id){
    const char *topic=V(route,"topic_arn"),*q=V(route,"queue_url"),*incoming=V(route,"inbound_queue_url");
    require((*q||*topic||*incoming)&&(!*q==!*V(route,"sqs_dlq"))&&
        (*topic||!*V(route,"sns_dlq"))&&(!*q||!*topic||*V(route,"sns_dlq")),"invalid-queue-configuration");
    J names=apiWords("queue_url inbound_queue_url sns_dlq sqs_dlq"),seen=arr();
    each(names,i){
        const char *url=V(route,str(at(names,i)));
        if(!*url)continue;
        require(!contains(seen,url),"invalid-queue-url");
        push(seen,txt(url));
        arn(id,url);
    }
    if(*q||*topic)outbound(NULL,route,id);
    if(*incoming)policy(id,attributes(NULL,id,incoming,"Policy RedrivePolicy"),incoming,"");
    depth(route,id,obj());
}

J w_aws_publish(Channel *channel,J route,J job){
    J id=w_queue_identity(route);
    int limit=outbound(channel,route,id);
    const char *message=json(w_public(w_decode(job,"body")));
    require(limit>0&&strlen(message)<=(size_t)limit,"message-too-large");
    if(get(route,"topic_arn"))w_aws_call(channel,id,"sns","Publish",O("TopicArn",get(route,"topic_arn"),"Message",txt(message)));
    else w_aws_call(channel,id,"sqs","SendMessage",O("QueueUrl",get(route,"queue_url"),"MessageBody",txt(message)));
    return w_result(get(route,"queue_url")?"queued":"published",0,NULL,0);
}

void w_aws_consume(J route,J settings,const char *kind){
    J id=w_queue_identity(route);
    const char *queue=V(route,kind);
    arn(id,queue);
    if(eq(kind,"inbound_queue_url"))policy(id,attributes(NULL,id,queue,"Policy RedrivePolicy"),queue,"");
    J input=O("QueueUrl",txt(queue),"MaxNumberOfMessages",integer(1),"WaitTimeSeconds",integer(1),
        "VisibilityTimeout",integer(W_MIN(I(settings,"lease_seconds"),43200)));
    J messages=get(w_aws_call(NULL,id,"sqs","ReceiveMessage",input),"Messages");
    each(messages,i){
        J item=at(messages,i);
        w_consume(route,settings,kind,w_decode(item,"Body"));
        w_aws_call(NULL,id,"sqs","DeleteMessage",O("QueueUrl",txt(queue),"ReceiptHandle",get(item,"ReceiptHandle")));
    }
}
