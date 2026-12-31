#include "api.h"
#include <libxml/parser.h>
#include <libxml/tree.h>

#define XSI "http://www.w3.org/2001/XMLSchema-instance"

static void freeDocument(void *p){xmlFreeDoc(p);}
static void freeXML(void *p){xmlFree(p);}

xmlDocPtr apiXMLDocument(const unsigned char *raw,size_t size){
    if(!raw||!size||size>1048576||memchr(raw,0,size))fail(400,"malformed-payload");
    J text=bytes(raw,size);
    if(strstr(str(text),"<!DOCTYPE")||!xmlCheckUTF8(BAD_CAST str(text)))fail(400,"malformed-payload");
    xmlDocPtr doc=xmlReadMemory((const char *)raw,(int)size,NULL,NULL,XML_PARSE_NONET|XML_PARSE_NOERROR|XML_PARSE_NOWARNING);
    if(!doc)fail(400,"malformed-payload");
    defer(freeDocument,doc);
    if(doc->intSubset||doc->extSubset||(doc->encoding&&xmlStrcasecmp(doc->encoding,BAD_CAST "UTF-8"))||!xmlDocGetRootElement(doc))fail(400,"malformed-payload");
    return doc;
}

const char *apiXMLString(xmlNodePtr node,const char *attr){
    if(!node)return "";
    xmlChar *text=attr?xmlGetProp(node,BAD_CAST attr):xmlNodeGetContent(node);
    if(!text)return "";
    defer(freeXML,text);
    return (const char *)text;
}

J apiXMLDump(xmlDocPtr doc){
    xmlChar *text=NULL;
    int n=0;
    xmlDocDumpMemoryEnc(doc,&text,&n,"UTF-8");
    if(!text)fail(422,"invalid-xml");
    defer(freeXML,text);
    return bytes(text,(size_t)n);
}

xmlDocPtr apiNewXML(void){
    xmlDocPtr doc=xmlNewDoc(BAD_CAST "1.0");
    if(!doc)fail(503,"memory");
    defer(freeDocument,doc);
    return doc;
}

static J readNode(xmlNodePtr node,J types,const char *path,int depth){
    if(depth>16||node->ns||!apiPattern("^[A-Za-z_][A-Za-z0-9_-]{0,95}$",(const char *)node->name))fail(400,"malformed-payload");
    xmlAttrPtr attr=node->properties;
    if(attr){
        if(!attr->next&&!node->children&&attr->ns&&xmlStrEqual(attr->ns->href,BAD_CAST XSI)&&
            xmlStrEqual(attr->name,BAD_CAST "nil")&&eq(apiXMLString(node,"nil"),"true"))return NULL;
        fail(400,"malformed-payload");
    }
    if(xmlFirstElementChild(node)||!*path){
        J out=obj();
        for(xmlNodePtr child=node->children;child;child=child->next){
            if(child->type==XML_TEXT_NODE||child->type==XML_CDATA_SECTION_NODE){
                if(!xmlIsBlankNode(child))fail(400,"malformed-payload");
                continue;
            }
            if(child->type!=XML_ELEMENT_NODE)continue;
            const char *name=(const char *)child->name;
            if(has(out,name))fail(400,"malformed-payload");
            put(out,name,readNode(child,types,*path?fmt("%s.%s",path,name):name,depth+1));
        }
        return out;
    }
    const char *text=apiXMLString(node,NULL);
    if(apiIs(types,path,"boolean")){
        if(!apiIn(text,"true false"))fail(400,"malformed-payload");
        return boolean(eq(text,"true"));
    }
    if(apiIs(types,path,"integer")){
        if(!apiPattern("^-?[0-9]{1,20}$",text)||apiCompareNumber(text,"18446744073709551615")>0||
            apiCompareNumber(text,"-9223372036854775808")<0)fail(400,"malformed-payload");
        return *text=='-'?integer(strtoll(text,NULL,10)):own(json_object_new_uint64(strtoull(text,NULL,10)));
    }
    return txt(text);
}

J apiReadXML(J mapping,J def,const unsigned char *raw,size_t size){
    xmlNodePtr top=xmlDocGetRootElement(apiXMLDocument(raw,size));
    require(apiIs(mapping,"root",(const char *)top->name),"invalid-xml-root");
    J types=obj(),columns=apiFields(def);
    apiEachObject(get(mapping,"fields"),k,path){put(types,str(path),get(get(columns,k),"type"));}
    return readNode(top,types,"",0);
}

static void writeNodes(xmlNodePtr parent,J data){
    apiEachObject(data,name,value){
        require(apiPattern("^[A-Za-z_][A-Za-z0-9_-]{0,95}$",name),"invalid-fields");
        xmlNodePtr node=xmlNewChild(parent,NULL,BAD_CAST name,NULL);
        if(apiMap(value))writeNodes(node,value);
        else if(!value){
            xmlNsPtr ns=xmlNewNs(node,BAD_CAST XSI,BAD_CAST "xsi");
            xmlNewNsProp(node,ns,BAD_CAST "nil",BAD_CAST "true");
        }else{
            require(!apiPattern("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x{fffe}\\x{ffff}]",str(value)),"xml-character");
            xmlAddChild(node,xmlNewText(BAD_CAST str(value)));
        }
    }
}

J apiWriteXML(const char *name,J data){
    require(apiPattern("^[A-Za-z_][A-Za-z0-9_-]{0,95}$",name),"invalid-xml-root");
    xmlDocPtr doc=apiNewXML();
    xmlNodePtr top=xmlNewNode(NULL,BAD_CAST name);
    xmlDocSetRootElement(doc,top);
    writeNodes(top,data);
    return apiXMLDump(doc);
}
