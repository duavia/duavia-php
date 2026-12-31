#include "api.h"

static J projectBatch(const char *scope,const char *conn,const char *key,J def,J allowed,J records){
    J result=arr();
    require(apiArray(records),"invalid-document");
    each(records,i){
        J row=at(records,i),data=apiDecoded(get(row,"data"));
        if(!apiMatches(sql,scope,conn,key,"inbound","read",data)||
           !apiMatches(sql,scope,conn,key,"inbound","export",data)||
           !apiMatches(sql,scope,conn,key,"outbound","export",data))continue;
        push(result,apiProject(sql,scope,conn,def,val(row,"local_key"),data,allowed,true));
    }
    return result;
}

J api(const char *command,J args){
    if(eq(command,"validateProfile")&&len(args)==1){apiValidateMapping(sql,at(args,0));return obj();}
    if(!running())fail(503,"unavailable");
    size_t n=apiIn(command,"contract networkContract networkWake")?2:apiIn(command,"mcp portal requestStatus")?3:
        apiIn(command,"one project event networkEvent")?4:apiIn(command,"scan map")?7:eq(command,"receive")?8:0;
    if(!n)fail(404,"unknown-job");
    if(!apiArray(args)||len(args)!=n)fail(400,"invalid-request");
    J client=apiIn(command,"mcp portal map")?at(args,0):args;
    if(!apiID(at(client,0),96)||!apiID(at(client,1),96))fail(403,"denied");
    const char *scope=str(at(client,0)),*conn=str(at(client,1)),*key=str(at(args,2));
    if(eq(command,"contract"))return apiContract(scope,conn);
    if(apiIn(command,"networkContract networkEvent networkWake"))return networkJob(command,args);
    if(eq(command,"requestStatus"))return apiRequestStatus(scope,conn,key);
    if(eq(command,"mcp"))return apiMCP(scope,conn,at(args,1),key);
    if(eq(command,"portal"))return apiPortal(scope,conn,str(at(args,1)),at(args,2));
    if(eq(command,"map"))return apiMapped(scope,conn,args);
    if(eq(command,"event"))return apiEvent(scope,conn,key,at(args,3));
    if(eq(command,"receive"))return apiReceive(scope,conn,key,str(at(args,3)),str(at(args,4)),at(args,5),at(args,6),at(args,7),NULL);
    begin(sql);
    J grant=apiGrant(sql,scope,conn,key,eq(command,"project")?"export":"read");
    J def=get(grant,"definition"),allowed=get(grant,"fields"),result;
    if(eq(command,"scan"))result=apiScan(sql,scope,conn,key,def,allowed,at(args,3),at(args,4),at(args,5),(int)num(at(args,6)));
    else if(eq(command,"one"))result=apiRead(sql,scope,conn,key,def,allowed,str(at(args,3)));
    else result=projectBatch(scope,conn,key,def,allowed,at(args,3));
    commit(sql);
    return result;
}
