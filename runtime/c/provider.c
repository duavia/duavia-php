#include "api.h"
#include <arpa/inet.h>
#include <netdb.h>
#include <curl/curl.h>

static bool private4(const unsigned char *p){
    return p[0]==10||p[0]==127||(p[0]==172&&(p[1]&240)==16)||(p[0]==192&&p[1]==168);
}

static bool localIP(struct addrinfo *info){
    if(info->ai_family==AF_INET)return private4((const unsigned char *)&((struct sockaddr_in *)info->ai_addr)->sin_addr);
    if(info->ai_family!=AF_INET6)return false;
    const struct in6_addr *ip=&((struct sockaddr_in6 *)info->ai_addr)->sin6_addr;
    if(IN6_IS_ADDR_V4MAPPED(ip))return private4(ip->s6_addr+12);
    return IN6_IS_ADDR_LOOPBACK(ip)||(ip->s6_addr[0]&254)==252;
}

static const char *localModel(const char *origin){
    require(apiPattern("^https?://(?:[a-zA-Z0-9._-]+|\\[[0-9a-fA-F:]+\\])(?::[0-9]{1,5})?$",origin),"ai-config");
    char *host=copy(strstr(origin,"://")+3);
    const char *port=!strncmp(origin,"https:",6)?"443":"80";
    bool literal=*host=='[';
    if(literal){
        host++;
        char *end=strchr(host,']');
        if(end[1]==':')port=end+2;
        *end=0;
    }else if(strchr(host,':')){
        char *colon=strchr(host,':');
        *colon=0;port=colon+1;
    }
    require(atoi(port)>0&&atoi(port)<=65535,"ai-config");
    struct addrinfo hints={.ai_family=AF_UNSPEC,.ai_socktype=SOCK_STREAM},*result=NULL;
    require(getaddrinfo(host,NULL,&hints,&result)==0&&result,"ai-config");
    char address[INET6_ADDRSTRLEN]={0};
    bool valid=!getnameinfo(result->ai_addr,result->ai_addrlen,address,sizeof address,NULL,0,NI_NUMERICHOST);
    for(struct addrinfo *item=result;item;item=item->ai_next)if(!localIP(item))valid=false;
    freeaddrinfo(result);
    require(valid,"ai-config");
    if(literal)return NULL;
    return strchr(address,':')?fmt("%s:%d:[%s]",host,atoi(port),address):fmt("%s:%d:%s",host,atoi(port),address);
}

static J modelContract(J body){
    J contract=decode(file_text(fmt("%s/contracts/openai.json",root)));
    J format=get(get(contract,"text"),"format");
    require(apiIs(format,"type","json_schema")&&yes(get(format,"strict"))&&apiBool(get(contract,"store"))&&!yes(get(contract,"store")),"ai-config");
    put(contract,"input",get(body,"input"));
    J integration=get(body,"integration");
    if(!integration)return contract;
    require(apiMap(integration)&&len(integration)==3&&apiID(get(integration,"partner"),96)&&
        apiIn(val(integration,"access"),"own all"),"ai-selection");
    J document=get(integration,"documentation");
    require(apiString(document)&&len(document)<=262144&&len(document)==strlen(str(document))&&apiPattern("\\S",str(document)),"ai-document");
    J input=decode(val(body,"input"));
    require(apiMap(input)&&apiPattern("\\S",val(input,"description")),"ai-selection");
    put(contract,"input",txt(json(apiMerge(input,integration))));
    J spec=decode(file_text(fmt("%s/contracts/ai-integration.json",root)));
    J props=get(get(format,"schema"),"properties"),owner=get(get(props,"ownership"),"properties");
    require(apiMap(owner)&&apiMap(get(spec,"extensions")),"ai-config");
    json_object_object_del(props,"partner");
    put(get(owner,"mode"),"enum",A(get(integration,"access")));
    if(apiIs(integration,"access","all")){
        put(get(owner,"source"),"enum",A(txt("")));
        put(get(owner,"lookup"),"enum",A(txt("")));
    }
    props=apiMerge(props,get(spec,"extensions"));
    J wrapped=O("objects",apiArrayOf(apiObject(props,apiKeys(props)),0));
    put(format,"name",txt("duavia_integration"));
    put(format,"schema",apiObject(wrapped,A(txt("objects"))));
    put(contract,"max_output_tokens",integer(16384));
    put(contract,"instructions",get(spec,"instructions"));
    return contract;
}

typedef struct{char *data;size_t length;bool tooBig;} Reply;
static size_t receive(char *ptr,size_t size,size_t count,void *arg){
    Reply *reply=arg;
    size_t n=size*count;
    if(n>1048576-reply->length){reply->tooBig=true;return 0;}
    memcpy(reply->data+reply->length,ptr,n);
    reply->length+=n;
    return n;
}

static J request(J cfg,J contract){
    const char *endpoint="https://api.openai.com/v1/responses",*ip=NULL;
    J data=contract,format=get(get(contract,"text"),"format");
    if(!apiIs(cfg,"provider","OpenAI")){
        const char *origin=val(cfg,"origin");
        ip=localModel(origin);
        J messages=A(O("role",txt("system"),"content",get(contract,"instructions")),O("role",txt("user"),"content",get(contract,"input")));
        data=O("model",get(cfg,"model"),"stream",boolean(false),"messages",messages);
        if(apiIs(cfg,"provider","Ollama")){
            endpoint=fmt("%s/api/chat",origin);
            put(data,"format",get(format,"schema"));
        }else{
            endpoint=fmt("%s/v1/chat/completions",origin);
            J schema=apiMerge(format,NULL);
            json_object_object_del(schema,"type");
            put(data,"response_format",O("type",txt("json_schema"),"json_schema",schema));
        }
    }
    Reply reply={.data=alloc(1048577)};
    const char *authorization=fmt("Authorization: Bearer %s",val(cfg,"apiKey"));
    CURL *curl=curl_easy_init();
    if(!curl)fail(503,"ai-request");
    struct curl_slist *resolve=ip?curl_slist_append(NULL,ip):NULL;
    struct curl_slist *headers=curl_slist_append(NULL,"Content-Type: application/json");
    bool valid=headers&&(!ip||resolve);
    if(*val(cfg,"apiKey")){
        struct curl_slist *more=curl_slist_append(headers,authorization);
        if(more)headers=more;else valid=false;
    }
    curl_easy_setopt(curl,CURLOPT_URL,endpoint);
    curl_easy_setopt(curl,CURLOPT_FOLLOWLOCATION,0L);
    curl_easy_setopt(curl,CURLOPT_PROXY,"");
    curl_easy_setopt(curl,CURLOPT_CONNECTTIMEOUT,6L);
    curl_easy_setopt(curl,CURLOPT_TIMEOUT,180L);
    curl_easy_setopt(curl,CURLOPT_HTTPHEADER,headers);
    curl_easy_setopt(curl,CURLOPT_POSTFIELDS,json(data));
    curl_easy_setopt(curl,CURLOPT_WRITEFUNCTION,receive);
    curl_easy_setopt(curl,CURLOPT_WRITEDATA,&reply);
    if(ip&&curl_easy_setopt(curl,CURLOPT_RESOLVE,resolve)!=CURLE_OK)valid=false;
    CURLcode rc=valid?curl_easy_perform(curl):CURLE_FAILED_INIT;
    long status=0;
    curl_easy_getinfo(curl,CURLINFO_RESPONSE_CODE,&status);
    curl_easy_cleanup(curl);
    curl_slist_free_all(headers);curl_slist_free_all(resolve);
    require(!reply.tooBig,"ai-response");
    if(rc!=CURLE_OK||status!=200)fail(503,"ai-request");
    return decode(reply.data);
}

static J suggestion(J cfg,J contract){
    J result=request(cfg,contract),content=NULL;
    if(apiIs(cfg,"provider","OpenAI")){
        require(apiIs(result,"status","completed")&&!get(result,"error"),"ai-response");
        J output=get(result,"output");
        each(output,i){
            J msg=at(output,i),items=get(msg,"content");
            if(apiIs(msg,"type","reasoning"))continue;
            require(!content&&apiIs(msg,"role","assistant")&&apiIs(msg,"status","completed")&&len(items)==1&&apiIs(at(items,0),"type","output_text"),"ai-response");
            content=get(at(items,0),"text");
        }
    }else if(apiIs(cfg,"provider","Ollama")){
        require(yes(get(result,"done"))&&!apiIs(result,"done_reason","length"),"ai-response");
        content=get(get(result,"message"),"content");
    }else{
        J choices=get(result,"choices");
        require(len(choices)==1&&apiIs(at(choices,0),"finish_reason","stop"),"ai-response");
        content=get(get(at(choices,0),"message"),"content");
    }
    J proposal=decode(str(content)),format=get(get(contract,"text"),"format");
    require(apiMap(proposal)&&apiSchemaValidate(get(format,"schema"),proposal),"ai-response");
    if(apiIs(format,"name","duavia_integration")){
        size_t n=len(get(proposal,"objects"));
        require(n>0&&n<=8,"ai-no-match");
        return O("integration",proposal);
    }
    return O("proposal",proposal);
}

J provider(const char *action,J body){
    bool settings=eq(action,"aiSettings");
    if(settings&&len(body)){
        const char *raw=val(body,"apiKey");
        require(apiSubset(apiKeys(body),apiWords("provider apiKey origin model"))&&apiPattern("^[A-Za-z0-9._~+/=-]{0,2048}$",raw),"ai-config");
        if(get(body,"provider")&&!apiIs(body,"provider","OpenAI")){
            require(apiIn(val(body,"provider"),"vLLM Ollama")&&apiPattern("^[A-Za-z0-9._:/-]{1,200}$",val(body,"model")),"ai-config");
            char *origin=copy(val(body,"origin"));
            size_t n=strlen(origin);
            if(n&&origin[n-1]=='/')origin[n-1]=0;
            localModel(origin);
            put(body,"origin",txt(origin));
            raw=json(body);
        }
        if(!*raw)erase("openai");
        else save("openai",seal(raw));
    }
    if(!exists("openai")){
        require(settings,"ai-config");
        return O("connected",boolean(false));
    }
    const char *raw=unseal(load("openai"));
    J cfg=*raw=='{'?decode(raw):O("provider",txt("OpenAI"),"apiKey",txt(raw));
    require(apiMap(cfg),"ai-config");
    if(settings){json_object_object_del(cfg,"apiKey");put(cfg,"connected",boolean(true));return cfg;}
    return suggestion(cfg,modelContract(body));
}
