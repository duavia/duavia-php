#include "admin.h"
#include "api.h"

static J contact(const char *label,const char *path,const char *names,const char *mandatory,const char *method,const char *auth){
    const char *target=eq(auth,"X-Shopify-Access-Token")?path:fmt("%s/{id}",path);
    J create=O("method",txt("POST"),"path",txt(path),"required",apiWords(mandatory));
    J change=O("method",txt(method),"path",txt(target),"required",arr());
    return O("label",txt(label),"fields",apiWords(names),"auth",txt(auth),"operations",O("create",create,"update",change));
}

J adm_connectors(void){
    return O("salesforce",contact("Salesforce · Contact","/services/data/v64.0/sobjects/Contact",
        "FirstName LastName Email Phone MobilePhone Title Department MailingStreet MailingCity "
        "MailingState MailingPostalCode MailingCountry Description","LastName","PATCH","Bearer"),
        "hubspot",contact("HubSpot · Contacts","/crm/objects/2026-09/contacts",
        "properties.firstname properties.lastname properties.email properties.company properties.phone "
        "properties.mobilephone properties.jobtitle properties.address properties.city properties.country "
        "properties.zip properties.website properties.hs_legal_basis","properties.email","PATCH","Bearer"),
        "woocommerce",contact("WooCommerce · Customers","/wp-json/wc/v3/customers",
        "email first_name last_name billing.first_name billing.last_name billing.address_1 "
        "billing.address_2 billing.company billing.phone billing.city billing.state billing.postcode "
        "billing.country shipping.address_1 shipping.city shipping.country","email","PUT","Basic"),
        "shopify",contact("Shopify · Customer","/admin/api/2026-10/graphql.json",
        "firstName lastName email phone locale note tags taxExempt","email","POST","X-Shopify-Access-Token"),
        "sap",contact("SAP S/4HANA · Business Partner","/sap/opu/odata/sap/API_BUSINESS_PARTNER/A_BusinessPartner",
        "OrganizationBPName1 OrganizationBPName2 OrganizationBPName3 OrganizationBPName4 "
        "SearchTerm1 SearchTerm2 BusinessPartnerIDByExtSystem BusinessPartnerGrouping AuthorizationGroup",
        "OrganizationBPName1","PATCH","Bearer"));
}

void adm_check_connector(J mapping){
    J connector=get(adm_connectors(),adm_string(mapping,"connector"));
    J route=get(get(connector,"operations"),adm_string(mapping,"operation")),paths=arr(),values=get(mapping,"fields");
    require(route&&apiMap(values)&&len(values)&&apiIs(mapping,"direction","outbound")&&apiIs(mapping,"format","json")&&
        apiIs(mapping,"method",val(route,"method"))&&apiIs(mapping,"path",val(route,"path")),"invalid-connector");
    apiEachObject(values,key,path){(void)key;push(paths,path);}
    require(apiSubset(paths,get(connector,"fields"))&&apiSubset(get(route,"required"),paths),"invalid-connector");
}

static J catalog_options(J actor){
    J scope=get(actor,"scope");
    J objects=rows(sql,"SELECT object_key,definition FROM ixl_objects WHERE status='active' AND definition IS NOT NULL ORDER BY object_key");
    J conns=rows(sql,"SELECT connection_id,connection_key,channel,status FROM ixl_connections WHERE scope_id=? ORDER BY connection_key",scope);
    J result=O("objects",objects,"connections",conns);
    if(contains(get(actor,"roles"),"Admin")){
        J connectors=obj(),options=adm_connectors();
        apiEachObject(options,k,v){put(connectors,k,get(v,"label"));}
        put(result,"connectors",connectors);
        J credentials=rows(sql,"SELECT DISTINCT connection_id FROM ixl_credentials WHERE scope_id=? AND kind='aws' "
            "AND status='active' AND revoked_at IS NULL AND valid_from<=UTC_TIMESTAMP(6) "
            "AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6))",scope),configured=arr();
        each(credentials,i)push(configured,get(at(credentials,i),"connection_id"));
        put(result,"aws",O("regions",adm_regions(),"configured",configured));
    }
    return result;
}

J adm_features(J actor,const char *action,J body){
    if(eq(action,"catalog"))return catalog_options(actor);
    if(eq(action,"restProfile"))return apiDescribe(get(body,"schema"));
    J id=adm_resolve(actor,body);
    J items=rows(sql,"SELECT object_key,direction,operation,method,path,fields,format,root FROM ixl_rest_mappings "
        "WHERE scope_id=? AND connection_id=? ORDER BY object_key,direction,operation",get(actor,"scope"),id);
    each(items,i){
        J item=apiUnpack(at(items,i));
        json_object_object_del(item,"compiled");
        if(apiIs(item,"format","ngds"))put(item,"profile",apiDescribe(get(item,"schema")));
    }
    J objects=rows(sql,"SELECT object_key,label,definition FROM ixl_objects WHERE status='active' AND definition IS NOT NULL ORDER BY object_key");
    each(objects,i)put(at(objects,i),"definition",adm_decoded(at(objects,i),"definition"));
    return O("items",items,"objects",objects,"profiles",apiProfileCatalog(),"connectors",adm_connectors());
}
