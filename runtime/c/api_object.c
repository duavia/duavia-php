#include "api.h"

static J grant(J grants,const char *direction,const char *op){
    return apiDecoded(get(get(grants,fmt("%s.%s",direction,op)),"fields"));
}

static J permitted(J def,J grants,const char *op){
    return apiIntersection(get(apiOps(def,op),"fields"),grant(grants,"inbound",op));
}

static J unmasked(J names,J masks){
    J result=arr();
    each(names,i)if(!has(masks,str(at(names,i))))push(result,at(names,i));
    return result;
}

static void readRoutes(J spec,J def,J visible,J columns,J read,J masks,const char *path,const char *item){
    const char *key=val(def,"key");
    J model=apiDefinitionRef(spec,fmt("%s.Read",key),apiShape(visible,read,read));
    apiRoute(spec,"get",item,fmt("%s.one",key),model,"external_id");
    J listing=apiRoute(spec,"get",path,fmt("%s.list",key),apiPage(model),"limit cursor");
    J usable=unmasked(read,masks),rule=apiOps(def,"read");
    J filters=apiIntersection(usable,get(rule,"filters")),sort=apiIntersection(usable,get(rule,"sort"));
    if(len(filters)){
        const char *name=fmt("%s.ReadFilter",key);
        J schema=apiDefinitionRef(spec,name,apiFilters(columns,filters,name));
        push(get(listing,"parameters"),O("name",txt("filters"),"in",txt("query"),"content",apiContent(schema)));
    }
    if(len(sort)){
        J fields=O("field",O("enum",sort),"desc",O("type",txt("boolean")));
        J schema=apiArrayOf(apiObject(fields,A(txt("field"))),8);
        push(get(listing,"parameters"),O("name",txt("sort"),"in",txt("query"),"content",apiContent(schema)));
    }
}

static void mappedInput(J spec,J mapping,J columns,J writable,J rule,J expected){
    const char *key=val(mapping,"object_key"),*op=val(mapping,"operation"),*name=fmt("%s.%s",key,op);
    J needed=apiUnion(NULL,get(rule,"required")),mandatory=get(rule,"expected"),selected=obj();
    bool ixl=apiIs(mapping,"format","ixl");
    if(ixl||!eq(op,"create"))push(needed,txt("id"));
    if(ixl){writable=apiUnion(writable,mandatory);needed=apiUnion(needed,mandatory);}
    apiEachObject(get(mapping,"fields"),k,v){if(eq(k,"id")||contains(writable,k))put(selected,k,v);}
    if(!apiSubset(needed,apiKeys(selected))||(eq(op,"update")&&len(selected)<2))return;
    J route=apiRoute(spec,"post",fmt("/mapped/%s/%s",key,op),fmt("%s.mapped",name),NULL,"");
    if(expected&&!ixl)push(get(route,"parameters"),apiExpected(name,len(mandatory)>0));
    put(route,"requestBody",apiMappedPayload(columns,mapping,selected,needed,rule));
}

void apiObjectRoutes(J spec,J def,J grants,J mapped,J destination){
    const char *key=val(def,"key"),*path=fmt("/objects/%s",key),*item=fmt("%s/{external_id}",path);
    J columns=apiFields(def),visible=apiMerge(columns,NULL),read=permitted(def,grants,"read");
    J masks=apiDecoded(get(get(grants,"inbound.read"),"masks"));
    if(!apiOwner(def,apiDecoded(get(get(grants,"inbound.read"),"record_filter"))))read=arr();
    apiEachObject(masks,k,v){
        (void)v;
        put(visible,k,O("type",txt("string"),"nullable",get(get(columns,k),"nullable")));
    }
    if(len(read))readRoutes(spec,def,visible,columns,read,masks,path,item);
    J exported=apiIntersection(apiIntersection(read,permitted(def,grants,"export")),grant(grants,"outbound","export"));
    if(contains(exported,"id"))push(get(spec,"items"),apiDefinitionRef(spec,fmt("%s.ExportItem",key),apiShape(visible,exported,exported)));
    bool mappedOut=false;
    apiEachObject(mapped,route,r){(void)r;if(!strncmp(route,"outbound.",9))mappedOut=true;}
    J ops=apiWords("create update delete export");
    each(ops,i){
        const char *op=str(at(ops,i)),*name=fmt("%s.%s",key,op);
        J rule=apiOps(def,op),mandatory=get(rule,"expected"),conditional=get(rule,"expectedOnChange");
        J checks=apiUnion(mandatory,conditional);
        J published=eq(op,"export")?exported:apiIntersection(read,grant(grants,"outbound",op));
        if(contains(published,"id")&&(get(destination,"destination")||get(destination,"topic_arn")||get(destination,"queue_url"))){
            if(mappedOut){
                J mapping=get(mapped,fmt("outbound.%s",op));
                if(mapping&&apiSubset(apiKeys(get(mapping,"fields")),published))apiMappedHook(spec,name,visible,mapping,rule);
            }else{
                J before=apiIntersection(published,checks),previous=len(before)?apiShape(visible,before,NULL):NULL;
                J event=apiEventShape(key,op,apiShape(visible,published,published),previous);
                push(get(spec,"published"),apiDefinitionRef(spec,fmt("%s.Outbound",name),event));
            }
        }
        if(eq(op,"export")||!rule||!yes(get(def,"writesConfirmed"))||!get(grants,fmt("inbound.%s",op)))continue;
        J required=get(rule,"required"),writable=arr(),available=permitted(def,grants,op);
        each(available,j){
            J field=at(available,j);
            if(!contains(conditional,str(field))||contains(read,str(field)))push(writable,field);
        }
        if(!apiSubset(required,writable)||!apiSubset(mandatory,read)||(eq(op,"update")&&!len(writable)))continue;
        J expected=NULL,checked=apiIntersection(checks,read);
        if(len(checked)){
            expected=apiShape(columns,checked,mandatory);
            put(expected,"x-required-on-change",apiIntersection(conditional,writable));
            apiDefinitionRef(spec,fmt("%s.Expected",name),expected);
        }
        if(eq(op,"delete")){
            J route=apiRoute(spec,"delete",item,name,NULL,"external_id");
            if(expected)push(get(route,"parameters"),apiExpected(name,len(mandatory)>0));
        }else{
            J data=apiShape(columns,writable,required);
            if(eq(op,"update"))put(data,"minProperties",integer(1));
            J args=O("data",apiDefinitionRef(spec,fmt("%s.Data",name),data));
            if(eq(op,"create"))put(args,"external_id",apiRef("ExternalId"));
            if(expected)put(args,"expected",apiRef(fmt("%s.Expected",name)));
            J command=apiDefinitionRef(spec,fmt("%s.Command",name),apiObject(args,apiWords(len(mandatory)?"data expected":"data")));
            if(eq(op,"create"))apiRoute(spec,"post",path,name,command,"");
            else apiRoute(spec,"patch",item,name,command,"external_id");
        }
        J id=A(txt("id"));
        J payload=apiShape(columns,apiUnion(apiUnion(read,writable),id),apiUnion(required,id));
        push(get(spec,"received"),apiDefinitionRef(spec,fmt("%s.Inbound",name),apiEventShape(key,op,payload,expected)));
        J inbound=get(mapped,fmt("inbound.%s",op));
        if(inbound)mappedInput(spec,inbound,columns,writable,rule,expected);
    }
}
