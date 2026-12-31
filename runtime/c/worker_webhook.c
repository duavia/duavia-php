#include "worker.h"
#include <curl/curl.h>
#include <strings.h>

static bool contact_id(const char *kind,const char *id){
    if(strlen(id)>160)return false;
    if(eq(kind,"salesforce"))return apiPattern("^[A-Za-z0-9]{15}([A-Za-z0-9]{3})?$",id);
    if(eq(kind,"sap"))return apiPattern("^[A-Za-z0-9_-]{1,10}$",id);
    return apiIn(kind,"woocommerce shopify hubspot")&&apiPattern("^[0-9]+$",id);
}

static const char *shop_id(const char *id){
    const char *prefix="gid://shopify/Customer/";
    return !strncmp(id,prefix,strlen(prefix))?id+strlen(prefix):id;
}

static J contact_result(J reply,J args,const char *kind,const char *alias,bool modifying){
    int status=I(reply,"status");
    if(status==202)return w_result("failed",202,"connector-pending",0);
    if(modifying&&!eq(kind,"shopify"))return w_http_result(reply);
    J result=w_decode(reply,"body");
    const char *id=V(result,"id");
    if(eq(kind,"shopify")){
        J errors=get(result,"errors");
        each(errors,i)if(S(get(at(errors,i),"extensions"),"code","THROTTLED"))
            return w_result("retry",status,"connector-throttled",0);
        J customer=get(get(result,"data"),modifying?"customerUpdate":"customerCreate");
        id=shop_id(V(get(customer,"customer"),"id"));
        if(len(errors)||len(get(customer,"userErrors")))id="";
    }else if(eq(kind,"sap"))id=V(get(result,"d"),"BusinessPartner");
    else if(eq(kind,"salesforce")&&!B(result,"success"))id="";
    if(!contact_id(kind,id)||(modifying&&!eq(alias,id)))return w_result("failed",status,"connector-response",0);
    if(!modifying){
        push(args,txt(id));
        exec_args(sql,"INSERT INTO ixl_connector_ids(scope_id,connection_id,object_key,connector,endpoint_id,external_id,remote_id) "
            "VALUES(?,?,?,?,?,?,?)",args);
    }
    return w_http_result(reply);
}

static void sap(Channel *p,const char *url,J headers,J settings,HttpPolicy policy){
    const char *end=strstr(url,"/A_BusinessPartner");
    require(end!=NULL,"sap-endpoint");
    J first=apiSelect(headers,"Host Authorization");
    put(first,"X-CSRF-Token",txt("Fetch"));
    J reply=w_fetch(p,"GET",fmt("%.*s/",(int)(end-url),url),first,NULL,0,0,I(settings,"connect_seconds"),I(settings,"timeout_seconds"),policy);
    int status=I(reply,"status");
    w_require(status>=200&&status<300,status>=500||status==429?503:422,"sap-preflight");
    const char *csrf=V(get(reply,"headers"),"x-csrf-token");
    require(*csrf&&strcasecmp(csrf,"fetch")&&strcasecmp(csrf,"required"),"sap-csrf");
    J cookies=get(reply,"cookies");
    const char *joined="";
    each(cookies,i){
        const char *line=str(at(cookies,i));
        size_t n=strcspn(line,";");
        if(memchr(line,'=',n))joined=fmt("%s%s%.*s",joined,*joined?"; ":"",(int)n,line);
    }
    if(*joined)put(headers,"Cookie",txt(joined));
    put(headers,"X-CSRF-Token",txt(csrf));put(headers,"Accept",txt("application/json"));
}

static const char *substitute(const char *path,const char *id){
    const char *pos=strstr(path,"{id}");
    if(!pos)return path;
    require(*id&&!eq(id,".")&&!eq(id,".."),"invalid-external-id");
    char *escaped=curl_easy_escape(NULL,id,0);
    require(escaped!=NULL,"invalid-external-id");
    defer(curl_free,escaped);
    return fmt("%.*s%s%s",(int)(pos-path),path,escaped,pos+4);
}

J w_webhook(Channel *p,J route,J job,J settings,J mapping){
    J event=w_decode(job,"body"),data=get(event,"data"),args=NULL;
    bool callback=get(job,"request_id")!=NULL,modifying=S(event,"operation","update");
    J headers=O("IXL-Correlation-Id",get(event,"correlation_id"));
    const char *url=V(route,callback?"callback":"destination"),*method="POST",*mime="application/json";
    const char *kind=V(mapping,"connector"),*alias=V(data,"id"),*body=V(job,"body");
    if(!eq(kind,"salesforce"))
        put(headers,"Idempotency-Key",get(job,callback?"request_id":"event_id"));
    size_t size=strlen(body);
    J key=worker_secret(route,*kind?kind:"outbound");
    const char *secret=V(key,"value");
    if(*secret){
        if(eq(kind,"shopify"))put(headers,"X-Shopify-Access-Token",txt(secret));
        else put(headers,"Authorization",txt(fmt("%s %s",eq(kind,"woocommerce")?"Basic":"Bearer",secret)));
    }
    if(mapping){
        w_require(*secret,403,"outbound-credential");
        method=V(mapping,"method");
        const char *path=V(mapping,"path");
        char *base=copy(url);
        size_t n=strlen(base);
        while(n&&base[n-1]=='/')base[--n]=0;
        if(*kind){
            require(apiIn(kind,"salesforce shopify woocommerce sap hubspot"),"unknown-connector");
            args=A(get(job,"scope_id"),get(job,"destination_id"),get(job,"object_key"),txt(kind),txt(md5hex(base,n)),txt(alias));
            J found=at(query_args(sql,"SELECT remote_id FROM ixl_connector_ids WHERE scope_id=? AND connection_id=? "
                "AND object_key=? AND connector=? AND endpoint_id=? AND external_id=?",args),0);
            if(found&&S(event,"operation","create"))return w_result("accepted",0,NULL,0);
            if(found)alias=V(found,"remote_id");
            if(modifying){
                if(eq(kind,"shopify"))alias=shop_id(alias);
                require(contact_id(kind,alias),"connector-id");
                put(mapping,"remote",txt(alias));
                if(eq(kind,"sap")){
                    const char *end=strstr(path,"/{id}");
                    path=fmt("%.*s(BusinessPartner='%s')",end?(int)(end-path):(int)strlen(path),path,alias);
                }
            }
        }
        url=fmt("%s%s",base,substitute(path,alias));
        if(eq(method,"DELETE")){body="";size=0;mime="";}
        else{
            put(mapping,"event",event);
            J encoded=apiEncode(mapping,data);
            body=(const char *)unbase64(V(encoded,"body"),&size);
            mime=V(encoded,"media");
        }
    }
    require(!strncmp(url,"https://",8),"invalid-endpoint");
    const char *host=url+8;
    size_t hostlen=strcspn(host,"/?");
    put(headers,"Host",txt(fmt("%.*s",(int)hostlen,host)));
    if(!host[hostlen])url=fmt("%s/",url);
    if(*mime)put(headers,"Content-Type",txt(mime));
    if(!mapping)w_sign_headers(url,method,headers,body,size,worker_secret(route,"signature"));
    HttpPolicy policy=!callback&&S(route,"channel","https")&&eq(kind,"sap")?W_SAP:W_PUBLIC;
    if(eq(kind,"sap")){
        sap(p,url,headers,settings,policy);
        if(eq(method,"PATCH"))put(headers,"If-Match",txt("*"));
    }
    J reply=w_fetch(p,method,url,headers,body,size,*kind?1048576:0,I(settings,"connect_seconds"),I(settings,"timeout_seconds"),policy);
    if(!*kind||I(reply,"status")<200||I(reply,"status")>=300)return w_http_result(reply);
    return contact_result(reply,args,kind,alias,modifying);
}
