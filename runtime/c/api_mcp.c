#include "api.h"

#define PREFIX "io.modelcontextprotocol/"
#define CURRENT "2026-07-28"
#define VERSIONS CURRENT " 2025-11-25 2025-06-18 2025-03-26"

static J serverInfo(void){return O("name",txt("Duavia"),"version",txt("1"));}
static J problem(J id,int code,const char *message,int status,J data){
    J issue=O("code",integer(code),"message",txt(message));
    if(data)put(issue,"data",data);
    return O("status",integer(status),"body",O("jsonrpc",txt("2.0"),"id",id,"error",issue));
}

static J complete(J id,bool modern,J value){
    if(modern){put(value,"resultType",txt("complete"));put(value,"_meta",O(PREFIX "serverInfo",serverInfo()));}
    return O("status",integer(200),"body",O("jsonrpc",txt("2.0"),"id",id,"result",value));
}

static J parsePacket(const char *encoded){
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){handler=old;return NULL;}
    size_t n=0;
    unsigned char *raw=unbase64(encoded,&n);
    J request=apiJSON(raw,n);
    handler=old;
    return request;
}

static const char *unpackName(const char *s){
    size_t n=strlen(s);
    if(n<11||strncmp(s,"=?base64?",9)||strcmp(s+n-2,"?="))return s;
    size_t size=0;
    unsigned char *raw=unbase64(str(bytes(s+9,n-11)),&size);
    return raw?str(bytes(raw,size)):"";
}

static J invoke(const char *scope,const char *conn,const char *name,J args){
    if(eq(name,"requestStatus"))return apiRequestStatus(scope,conn,val(args,"request_id"));
    char *key=copy(name),*op=strchr(key,'.');
    require(op!=NULL,"invalid-arguments");
    *op++=0;
    J params=A(txt(scope),txt(conn),txt(key));
    if(eq(op,"one")){push(params,get(args,"external_id"));return api("one",params);}
    if(eq(op,"list")){
        J context=A(txt(name));
        push(context,get(args,"filters"));push(context,get(args,"sort"));
        push(params,get(args,"filters"));push(params,get(args,"sort"));
        push(params,apiCursor(scope,conn,context,get(args,"cursor")));
        push(params,has(args,"limit")?get(args,"limit"):integer(50));
        J page=api("scan",params);
        return O("items",get(page,"items"),"next_cursor",apiNext(scope,conn,context,get(page,"next")));
    }
    const char *idem=val(args,"idempotency_key");
    require(!strchr(idem,','),"idempotency-key");
    return apiReceive(scope,conn,idem,key,op,get(args,"external_id"),
        has(args,"data")?get(args,"data"):obj(),has(args,"expected")?get(args,"expected"):obj(),NULL);
}

static J callTool(const char *scope,const char *conn,J params,J catalog,J id,bool modern){
    const char *name=val(params,"name");
    J tool=get(catalog,name),args=has(params,"arguments")?get(params,"arguments"):obj();
    if(!tool)return problem(id,-32602,"Unknown tool",400,NULL);
    if(!apiMap(args)||!apiSchemaValidate(get(tool,"inputSchema"),args))return problem(id,-32602,"invalid-arguments",400,NULL);
    jmp_buf h,*old=handler;
    handler=&h;
    J result;
    bool failed=false;
    if(setjmp(h)){
        handler=old;
        if(sql->active)rollback(sql);
        result=O("status",integer(error_status),"code",txt(error_code));failed=true;
    }else result=invoke(scope,conn,name,args);
    handler=old;
    return complete(id,modern,O("isError",boolean(failed),"content",A(O("type",txt("text"),"text",txt(json(result)))),"structuredContent",result));
}

static J listTools(const char *scope,const char *conn,J params,J catalog,J id,bool modern){
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){handler=old;return problem(id,-32602,"invalid-cursor",400,NULL);}
    J context=txt("tools/list"),after=apiCursor(scope,conn,context,get(params,"cursor"));
    handler=old;
    J names=apiKeys(catalog),tools=arr(),page=O("tools",tools);
    each(names,i){
        const char *name=str(at(names,i));
        if(strcmp(name,str(after))<=0)continue;
        if(len(tools)==50){put(page,"nextCursor",apiNext(scope,conn,context,get(at(tools,49),"name")));break;}
        push(tools,get(catalog,name));
    }
    return complete(id,modern,page);
}

J apiMCP(const char *scope,const char *conn,J headers,const char *encoded){
    J request=parsePacket(encoded);
    if(!request)return problem(NULL,-32700,"Parse error",400,NULL);
    J id=get(request,"id"),params=has(request,"params")?get(request,"params"):obj();
    if(!apiIs(request,"jsonrpc","2.0")||!apiString(get(request,"method")))return problem(NULL,-32600,"Invalid request",400,NULL);
    const char *method=val(request,"method"),*version=val(headers,"version");
    if(!has(request,"id")&&!strncmp(method,"notifications/",14))return O("status",integer(202),"body",(J)NULL);
    if(!apiString(id)&&!apiInt(id))return problem(NULL,-32600,"Invalid request",400,NULL);
    if(!apiMap(params))return problem(id,-32602,"Invalid params",400,NULL);
    J meta=has(params,"_meta")?get(params,"_meta"):obj(),body=get(meta,PREFIX "protocolVersion");
    if(!apiMap(meta))return problem(id,-32602,"Invalid metadata",400,NULL);
    bool modern=body||eq(version,CURRENT)||eq(method,"server/discover");
    if(get(headers,"version")&&!apiIn(version,VERSIONS))
        return problem(id,-32022,"Unsupported protocol version",400,O("supported",apiWords(VERSIONS),"requested",txt(version)));
    if(modern){
        if(!apiString(body)||!apiMap(get(meta,PREFIX "clientCapabilities")))return problem(id,-32602,"Invalid metadata",400,NULL);
        if(!eq(str(body),version)||!eq(version,CURRENT)||!apiIs(headers,"method",method))return problem(id,-32020,"Header mismatch",400,NULL);
        if(eq(method,"tools/call")&&(!*val(headers,"name")||!apiIs(params,"name",unpackName(val(headers,"name")))))
            return problem(id,-32020,"Header mismatch",400,NULL);
    }
    J capabilities=O("tools",obj());
    if(eq(method,"initialize")&&!modern){
        J v=get(params,"protocolVersion");
        if(!apiString(v)||!apiMap(get(params,"capabilities")))return problem(id,-32602,"Invalid params",400,NULL);
        if(!apiIn(str(v),"2025-11-25 2025-06-18 2025-03-26"))v=txt("2025-11-25");
        return complete(id,false,O("protocolVersion",v,"capabilities",capabilities,"serverInfo",serverInfo()));
    }
    if(eq(method,"server/discover"))return complete(id,modern,O("capabilities",capabilities,"supportedVersions",apiWords(VERSIONS)));
    if(eq(method,"ping"))return complete(id,modern,obj());
    if(!apiIn(method,"tools/list tools/call"))return problem(id,-32601,"Method not found",modern?404:200,NULL);
    J tools=apiTools(apiContract(scope,conn),false);
    return eq(method,"tools/list")?listTools(scope,conn,params,tools,id,modern):callTool(scope,conn,params,tools,id,modern);
}
