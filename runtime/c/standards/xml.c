#include "pack.h"
#include <libxml/tree.h>
#include <libxml/parser.h>
#include <regex.h>
#include <errno.h>
#define REVISION "840843417e5746c1f5b15f023044870bc3e650a8"
#define SOURCE "https://codeload.github.com/tatenadev/iso20022/zip/" REVISION
#define PREFIX "iso20022-" REVISION "/"
static void links(xmlNode *node,J files){
    for(;node;node=node->next){
        if(node->type!=XML_ELEMENT_NODE)continue;
        if(xmlStrEqual(node->name,BAD_CAST "import")||xmlStrEqual(node->name,BAD_CAST "include")||xmlStrEqual(node->name,BAD_CAST "redefine")){
            xmlChar *ref=xmlGetProp(node,BAD_CAST "schemaLocation");
            require(ref!=NULL,"xsd-link");
            const char *path=(const char*)ref;
            if(!strncmp(path,GS1,strlen(GS1)))path+=strlen(GS1);
            if(eq(path,"epcglobal-epcis.xsd"))path="epcglobal-epcis-2_0.xsd";
            require(has(files,path),"xsd-dependency");
            xmlSetProp(node,BAD_CAST "schemaLocation",BAD_CAST path);
            xmlFree(ref);
        }
        links(node->children,files);
    }
}
static const char *schema(const char *data,J files,const char *name){
    xmlDocPtr xml=xmlReadMemory(data,strlen(data),NULL,NULL,XML_PARSE_NONET);
    require(xml&&!xml->intSubset&&!xml->extSubset,"xsd");
    xmlNode *node=xmlDocGetRootElement(xml);
    require(node&&node->ns&&xmlStrEqual(node->ns->href,BAD_CAST "http://www.w3.org/2001/XMLSchema")
        &&xmlStrEqual(node->name,BAD_CAST "schema"),name);
    xmlChar *value=xmlGetProp(node,BAD_CAST "targetNamespace");
    require(value&&*value,"xsd-namespace");
    char *ns=copy((const char*)value);
    xmlFree(value);
    links(node,files);
    if(files){
        require(eq(ns,val(files,name)),name);
        xmlChar *raw;
        int n;
        xmlDocDumpMemoryEnc(xml,&raw,&n,"UTF-8");
        require(n>0&&raw,name);
        store(fmt("epcis/%s",name),(const char*)raw);
        xmlFree(raw);
    }
    xmlFreeDoc(xml);
    return ns;
}
static void epcis(void){
    J files=O("epcglobal-epcis-2_0.xsd",txt("urn:epcglobal:epcis:xsd:2"),
        "epcglobal-epcis-query-2_0.xsd",txt("urn:epcglobal:epcis-query:xsd:2"),
        "epcglobal-epcis-masterdata-2_0.xsd",txt("urn:epcglobal:epcis-masterdata:xsd:2"),
        "epcglobal.xsd",txt("urn:epcglobal:xsd:1"));
    const char *names[]={"StandardBusinessDocumentHeader","DocumentIdentification","Partner","Manifest","BusinessScope","BasicTypes",NULL};
    for(int i=0;names[i];i++)put(files,fmt("%s.xsd",names[i]),txt("http://www.unece.org/cefact/namespaces/StandardBusinessDocumentHeader"));
    json_object_object_foreach(files,name,ns){
        (void)ns;
        schema(download(fmt(GS1 "%s",name),NULL,1<<20,NULL),files,name);
    }
}
static void add(struct archive *out,const char *name,const char *text){
    struct archive_entry *f=archive_entry_new();
    archive_entry_set_pathname(f,name);
    archive_entry_set_size(f,strlen(text));
    archive_entry_set_filetype(f,AE_IFREG);
    archive_entry_set_perm(f,0644);
    require(!archive_write_header(out,f)&&archive_write_data(out,text,strlen(text))==(ssize_t)strlen(text),name);
    archive_entry_free(f);
}
void xml_schemas(void){
    void *m=mark();
    epcis();
    struct archive *a=unpack(SOURCE,NULL),*out=archive_write_new();
    require(!mkdir("iso",0755)||errno==EEXIST,"iso");
    require(!archive_write_set_format_zip(out)&&!archive_write_open_filename(out,"iso/schemas.zip"),"iso-zip");
    struct archive_entry *f;
    J index=obj();
    regex_t re;
    require(!regcomp(&re,"^[a-z]{4}[.][0-9]{3}[.][0-9]{3}[.][0-9]{2}[.]xsd$",REG_EXTENDED|REG_NOSUB),"iso-name");
    bool pain=false,license=false;
    while(archive_read_next_header(a,&f)==ARCHIVE_OK){
        const char *path=archive_entry_pathname(f);
        if(eq(path,PREFIX "LICENSE")){add(out,"LICENSE",extract(a,f));license=true;continue;}
        if(strncmp(path,PREFIX "xsd/",strlen(PREFIX "xsd/"))||!strstr(path,".xsd"))continue;
        const char *name=path+strlen(PREFIX "xsd/");
        require(!regexec(&re,name,0,NULL,0),name);
        void *item=mark();
        char *data=extract(a,f);
        const char *ns=schema(data,NULL,name),*suffix=strrchr(ns,':');
        if(eq(name,"acmt.001.001.01.xsd")&&eq(suffix,":acmt.001.001.02")){release(item);continue;}
        require(suffix&&eq(fmt("%s.xsd",suffix+1),name),name);
        if(eq(name,"pain.001.001.09.xsd"))pain=true;
        put(index,ns,txt(name));
        add(out,name,data);
        release(item);
    }
    regfree(&re);
    require(license&&pain&&len(index)==3248,"incomplete-iso");
    add(out,"catalogue.json",json(O("source",txt(SOURCE),"namespaces",index)));
    require(!archive_write_close(out),"iso-write");
    archive_write_free(out);
    archive_read_free(a);
    release(m);
}
