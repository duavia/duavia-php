#include "admin.h"
#include "worker.h"
#include <arpa/inet.h>

static J hex_address(const unsigned char *data,unsigned size){
    char text[33];
    for(unsigned i=0;i<size;i++)snprintf(text+2*i,3,"%02x",(unsigned)data[i]);
    return txt(text);
}

static void networks(J scope,J id,J values){
    require(json_object_is_type(values,json_type_array),"invalid-allowed-ips");
    execute(sql,"DELETE FROM ixl_connection_networks WHERE scope_id=? AND connection_id=?",scope,id);
    J distinct=obj();
    each(values,i){
        J raw=at(values,i);
        require(adm_id(raw,64),"invalid-allowed-ips");
        char *address=copy(str(raw)),*bits=strchr(address,'/');
        if(bits){*bits++=0;require(adm_match(bits,"[0-9]{1,3}"),"invalid-allowed-ips");}
        int family=strchr(address,':')?AF_INET6:AF_INET;
        unsigned size=family==AF_INET6?16:4;
        unsigned prefix=bits?(unsigned)atoi(bits):size*8;
        unsigned char first[16]={0},last[16];
        require(prefix<=size*8&&inet_pton(family,address,first)==1,"invalid-allowed-ips");
        static const unsigned char mapped[12]={0,0,0,0,0,0,0,0,0,0,255,255};
        if(family==AF_INET6&&!memcmp(first,mapped,12)){
            require(prefix>=96,"invalid-allowed-ips");
            memmove(first,first+12,4);
            prefix-=96;
            family=AF_INET;
            size=4;
        }
        memcpy(last,first,size);
        for(unsigned n=prefix;n<size*8;n++){
            unsigned char mask=(unsigned char)(128u>>(n%8));
            require(!(first[n/8]&mask),"invalid-allowed-ips");
            last[n/8]|=mask;
        }
        char label[INET6_ADDRSTRLEN];
        require(inet_ntop(family,first,label,sizeof label)!=NULL,"invalid-allowed-ips");
        const char *network=prefix==size*8?label:fmt("%s/%u",label,prefix);
        if(has(distinct,network))continue;
        put(distinct,network,boolean(true));
        execute(sql,"INSERT INTO ixl_connection_networks(scope_id,connection_id,network,first_ip,last_ip) VALUES(?,?,?,UNHEX(?),UNHEX(?))",
            scope,id,txt(network),hex_address(first,size),hex_address(last,size));
    }
}

J adm_connection(J actor,J body){
    J scope=get(actor,"scope"),key=get(body,"connection_key"),channel=get(body,"channel");
    require(adm_in(adm_string(body,"channel"),"https aws cloudflare network")&&adm_id(key,96)&&
            strspn(str(key)," ")<strlen(str(key)),"connection-key");
    bool edit=*adm_string(body,"connection_id");
    J id=edit?get(body,"connection_id"):txt(token());
    if(edit){
        J current=one(sql,"SELECT channel FROM ixl_connections WHERE scope_id=? AND connection_id=? FOR UPDATE",scope,id);
        if(!current)fail(404,"connection");
        if(!S(current,"channel",str(channel))){
            if(one(sql,"SELECT 1 FROM ixl_deliveries WHERE scope_id=? AND destination_id=? "
                "AND status NOT IN ('accepted','published','abandoned') LIMIT 1 FOR UPDATE",scope,id)||
                one(sql,"SELECT 1 FROM ixl_inbox WHERE scope_id=? AND connection_id=? "
                "AND status IN ('pending','processing') LIMIT 1 FOR UPDATE",scope,id)||
                one(sql,"SELECT 1 FROM ixl_outbox WHERE scope_id=? AND destination_id=? AND planned_at IS NULL "
                "LIMIT 1 FOR UPDATE",scope,id))fail(409,"pending-deliveries");
        }
    }
    J route=O("scope_id",scope,"connection_id",id,"channel",channel);
    bool network=eq(str(channel),"network");
    if(network){
        require(!len(get(body,"allowed_ips"))&&(!edit||!one(sql,"SELECT 1 FROM ixl_connection_networks WHERE scope_id=? "
            "AND connection_id=? LIMIT 1 FOR UPDATE",scope,id)),"invalid-allowed-ips");
        J keys=apiWords("destination callback aws cloudflare topic_arn queue_url inbound_queue_url sns_dlq sqs_dlq");
        each(keys,i){
            J value=get(body,str(at(keys,i)));
            require(!value||(apiString(value)&&(!len(value)||(!i&&eq(str(value),NETWORK_MARKER)))),"invalid-endpoint");
        }
        put(route,"destination",txt(NETWORK_MARKER));
    }
    bool sap_only=false;
    for(int i=0;!network&&i<2;i++){
        const char *name=i?"callback":"destination",*endpoint=adm_string(body,name);
        if(!*endpoint)continue;
        require(strlen(endpoint)<=2048,"invalid-endpoint");
        WorkerAddress address=worker_ip(endpoint,!i&&eq(str(channel),"https")?W_SAP:W_PUBLIC);
        if(!i)sap_only=address.sap_only;
        put(route,name,txt(endpoint));
    }
    J auth=network?NULL:adm_queue(body,route);
    J args=A(key,channel),columns=adm_split("destination callback topic_arn queue_url inbound_queue_url sns_dlq sqs_dlq"," ");
    each(columns,i)push(args,get(route,str(at(columns,i))));
    push(args,boolean(yes(get(body,"relay"))));
    push(args,scope);
    push(args,id);
    if(edit){
        J existing=rows(sql,sap_only?
            "SELECT fields FROM ixl_rest_mappings WHERE scope_id=? AND connection_id=? AND direction='outbound'":
            "SELECT 1 FROM ixl_rest_mappings WHERE scope_id=? AND connection_id=? AND direction='outbound' LIMIT 1",scope,id);
        if(len(existing))require((eq(str(channel),"https")||get(route,"queue_url"))&&get(route,"destination")&&
            !strpbrk(val(route,"destination"),"?#\\ "),"invalid-endpoint");
        if(sap_only)each(existing,i){
            J stored=adm_decoded(at(existing,i),"fields");
            require(get(stored,"compiled")&&S(stored,"connector","sap"),"invalid-endpoint");
        }
        exec_args(sql,"UPDATE ixl_connections SET connection_key=?,channel=?,destination=?,callback=?,topic_arn=?,queue_url=?,"
            "inbound_queue_url=?,sns_dlq=?,sqs_dlq=?,relay=? WHERE scope_id=? AND connection_id=?",args);
    }else exec_args(sql,"INSERT INTO ixl_connections(connection_key,channel,destination,callback,topic_arn,queue_url,"
        "inbound_queue_url,sns_dlq,sqs_dlq,relay,scope_id,connection_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",args);
    adm_queue_secret(route,auth);
    if(has(body,"allowed_ips"))networks(scope,id,get(body,"allowed_ips"));
    return O("connection_id",id);
}
