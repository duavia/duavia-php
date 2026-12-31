#include "api.h"
#include <libxml/tree.h>

static const char *local(J element){
    const char *name=val(element,"name"),*colon=strchr(name,':');
    return colon?colon+1:name;
}

static const char *prefix(J element){
    const char *name=val(element,"name"),*colon=strchr(name,':');
    return colon?str(bytes(name,(size_t)(colon-name))):"";
}

static J field(const char *value){
    return *value=='$'?O("type",txt("string"),"x-field",txt(value+1)):O("const",txt(value));
}

static J shape(J element,J spaces){
    const char *p=prefix(element);
    J metadata=O("name",txt(local(element)),"namespace",get(spaces,p));
    if(*p)put(metadata,"prefix",txt(p));
    J children=get(element,"children"),result=NULL;
    if(len(children)){
        J props=obj(),required=arr();
        each(children,i){
            J node=at(children,i);
            put(props,val(node,"name"),shape(node,spaces));
            if(!has(node,"when"))push(required,get(node,"name"));
        }
        result=apiObject(props,required);
    }else{
        result=field(val(element,"value"));
        J attrs=obj();
        apiEachObject(get(element,"attrs"),k,v){put(attrs,k,field(str(v)));}
        if(len(attrs))put(result,"x-xml-attributes",attrs);
    }
    put(result,"xml",metadata);
    return result;
}

J apiInvoiceShape(J model){return shape(get(model,"model"),get(model,"spaces"));}

static void bindValue(J model,J values,const char *name,const char *value){
    if(*name!='$'){require(eq(name,value),"profile-constant");return;}
    name++;
    if(has(values,name)){
        const char *old=val(values,name);
        bool match=eq(old,value);
        if(!match&&has(get(model,"scales"),name)){
            require(apiPattern("^[0-9]+(?:\\.[0-9]+)?$",value),"profile-number");
            match=apiCompareNumber(old,value)==0;
        }
        require(match,"profile-inconsistent");
    }
    put(values,name,txt(value));
}

static bool corresponds(J model,J element,xmlNodePtr node){
    return node&&node->ns&&xmlStrEqual(node->name,BAD_CAST local(element))&&
        xmlStrEqual(node->ns->href,BAD_CAST val(get(model,"spaces"),prefix(element)));
}

static void readElement(J model,J element,xmlNodePtr node,J values){
    require(corresponds(model,element,node),"profile-element");
    J attrs=get(element,"attrs"),children=get(element,"children");
    size_t count=0;
    for(xmlAttrPtr attr=node->properties;attr;attr=attr->next){
        const char *k=(const char *)attr->name;
        require(!attr->ns&&has(attrs,k),"profile-attributes");
        bindValue(model,values,val(attrs,k),apiXMLString(node,k));
        count++;
    }
    require(count==len(attrs),"profile-attributes");
    xmlNodePtr current=xmlFirstElementChild(node);
    if(!len(children)){
        require(!current,"profile-children");
        bindValue(model,values,val(element,"value"),apiXMLString(node,NULL));
        return;
    }
    each(children,i){
        J child=at(children,i);
        if(!corresponds(model,child,current)){
            require(has(child,"when"),"profile-order");
            continue;
        }
        readElement(model,child,current,values);
        current=xmlNextElementSibling(current);
    }
    require(!current,"profile-cardinality");
}

static const char *resolve(J values,const char *name){return name[0]=='$'?val(values,name+1):name;}

static void assemble(xmlNodePtr node,J element,J values){
    J attrs=get(element,"attrs"),children=get(element,"children");
    apiEachObject(attrs,k,v){xmlNewProp(node,BAD_CAST k,BAD_CAST resolve(values,str(v)));}
    if(!len(children))xmlAddChild(node,xmlNewText(BAD_CAST resolve(values,val(element,"value"))));
    each(children,i){
        J child=at(children,i);
        if(get(child,"when")&&!has(values,val(child,"when")))continue;
        const char *p=prefix(child);
        xmlNsPtr ns=xmlSearchNs(node->doc,node,*p?BAD_CAST p:NULL);
        require(ns!=NULL,"profile-namespace");
        assemble(xmlNewChild(node,ns,BAD_CAST local(child),NULL),child,values);
    }
}

J apiInvoice(const char *format,J values,J raw){
    J model=get(apiPaymentModels(),format),element=get(model,"model");
    const char *standard=val(model,"standard");
    if(raw){
        apiStandard(standard,raw);
        values=obj();
        xmlDocPtr doc=apiXMLDocument((const unsigned char *)str(raw),len(raw));
        readElement(model,element,xmlDocGetRootElement(doc),values);
        apiPaymentCheck(model,values);
        return values;
    }
    apiPaymentCheck(model,values);
    xmlDocPtr doc=apiNewXML();
    xmlNodePtr top=xmlNewNode(NULL,BAD_CAST local(element));
    xmlDocSetRootElement(doc,top);
    apiEachObject(get(model,"spaces"),p,uri){
        xmlNsPtr ns=xmlNewNs(top,BAD_CAST str(uri),*p?BAD_CAST p:NULL);
        if(!*p)xmlSetNs(top,ns);
    }
    assemble(top,element,values);
    J output=apiXMLDump(doc);
    apiStandard(standard,output);
    return output;
}
