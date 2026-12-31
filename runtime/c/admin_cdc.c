#include "admin.h"
#include "worker.h"

static J cdc_status(J driver,bool supported){
    J state=one(sql,"SELECT * FROM ixl_source_cdc WHERE slot=1");
    J info=O("driver",driver,"supported",boolean(supported),"enabled",boolean(state!=NULL));
    if(state){
        J settings=adm_decoded(state,"settings");
        put(info,"configuration_id",get(state,"configuration_id"));
        put(info,"position",get(state,"position_token"));
        put(info,"updated",get(state,"updated_at"));
        put(info,"problem",get(state,"problem"));
        put(info,"tracked",adm_decoded(state,"tracked"));
        put(info,"slot",get(settings,"slot"));
        put(info,"publication",get(settings,"publication"));
    }
    return info;
}

J adm_cdc(const char *action,J body){
    J source=get(config,"source"),driver=get(source,"driver");
    bool supported=adm_in(str(driver),"postgresql sqlserver oracle");
    if(eq(action,"nativeCdcStatus"))return cdc_status(driver,supported);
    J enabled=get(body,"enabled");
    require(supported&&json_object_is_type(enabled,json_type_boolean),"cdc-source");
    J current=one(sql,"SELECT configuration_id FROM ixl_source_cdc WHERE slot=1 FOR UPDATE");
    if(!json_object_equal(get(current,"configuration_id"),get(body,"configuration_id")))fail(409,"cdc-changed");
    if(!yes(enabled)){
        execute(sql,"DELETE FROM ixl_source_cdc WHERE slot=1");
        return cdc_status(driver,supported);
    }
    J items=rows(sql,"SELECT definition FROM ixl_objects WHERE status='active' ORDER BY object_key FOR UPDATE"),tables=obj();
    each(items,i){
        J model=adm_decoded(at(items,i),"definition"),relations=get(model,"relations");
        put(tables,val(model,"root"),boolean(true));
        each(relations,j)put(tables,val(at(relations,j),"table"),boolean(true));
    }
    J prepared=cdc_prepare(source,body,adm_sorted(adm_keys(tables)));
    char *id=uuid(),*p=id;
    for(char *q=id;*q;q++)if(*q!='-')*p++=*q;
    *p=0;
    execute(sql,"INSERT INTO ixl_source_cdc(slot,configuration_id,driver,settings,position_token,tracked) "
        "VALUES(1,?,?,?,?,'[]') AS next_config ON DUPLICATE KEY UPDATE configuration_id=next_config.configuration_id,"
        "driver=next_config.driver,settings=next_config.settings,position_token=next_config.position_token,tracked='[]',problem=NULL",
        txt(id),driver,adm_serialized(get(prepared,"settings")),get(prepared,"position"));
    return cdc_status(driver,supported);
}
