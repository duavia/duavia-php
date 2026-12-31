#include "api.h"
#include <archive.h>
#include <archive_entry.h>
#include <libxml/parser.h>
#include <libxml/xmlschemas.h>
#include <sys/wait.h>
#include <sys/syscall.h>
#include <sys/stat.h>
#include <errno.h>

static void freeArchive(void *p){archive_read_free(p);}
static void freeDocument(void *p){xmlFreeDoc(p);}
static xmlNodePtr child(xmlNodePtr node,const char *name){
    if(node)for(xmlNodePtr item=xmlFirstElementChild(node);item;item=xmlNextElementSibling(item)){
        if(!name||xmlStrEqual(item->name,BAD_CAST name))return item;
    }
    return NULL;
}
static const char *space(xmlNodePtr node){return node&&node->ns?(const char *)node->ns->href:"";}

static void validate(xmlDocPtr doc,xmlSchemaParserCtxtPtr parser){
    if(!parser)fail(503,"schema-unavailable");
    xmlSchemaPtr schema=xmlSchemaParse(parser);
    xmlSchemaFreeParserCtxt(parser);
    if(!schema)fail(503,"schema-unavailable");
    xmlSchemaValidCtxtPtr context=xmlSchemaNewValidCtxt(schema);
    int rc=context?xmlSchemaValidateDoc(context,doc):-1;
    if(context)xmlSchemaFreeValidCtxt(context);
    xmlSchemaFree(schema);
    require(!rc,"invalid-profile-document");
}

static void iso(xmlDocPtr doc,const char *namespace){
    const char *message=strrchr(namespace,':');
    require(message&&apiPattern("^[a-z]{4}\\.[0-9]{3}\\.[0-9]{3}\\.[0-9]{2}$",message+1),"invalid-profile-document");
    const char *name=fmt("%s.xsd",message+1);
    struct archive *a=archive_read_new();
    if(!a)fail(503,"schema-unavailable");
    defer(freeArchive,a);
    archive_read_support_format_zip(a);
    if(archive_read_open_filename(a,fmt("%s/standards/iso/schemas.zip",root),65536))fail(503,"schema-unavailable");
    struct archive_entry *f;
    while(archive_read_next_header(a,&f)==ARCHIVE_OK){
        if(!eq(archive_entry_pathname(f),name))continue;
        int64_t n=archive_entry_size(f);
        require(n>0&&n<=33554432,"invalid-schema");
        char *data=alloc((size_t)n+1);
        if(archive_read_data(a,data,(size_t)n)!=n)fail(503,"schema-unavailable");
        validate(doc,xmlSchemaNewMemParserCtxt(data,(int)n));
        return;
    }
    fail(422,"invalid-profile-document");
}

static void svrl(xmlNodePtr parent,bool *fired){
    for(xmlNodePtr node=xmlFirstElementChild(parent);node;node=xmlNextElementSibling(node)){
        if(eq(space(node),"http://purl.oclc.org/dsdl/svrl")){
            const char *name=(const char *)node->name;
            if(eq(name,"fired-rule"))*fired=true;
            if(eq(name,"error"))fail(422,"peppol-rule-error");
            if(apiIn(name,"failed-assert successful-report"))
                require(apiIn(apiXMLString(node,"flag"),"warning information info"),"peppol-rule-violation");
        }
        svrl(node,fired);
    }
}

static void peppol(J raw,const char *name){
    const char *style=fmt("-xsl:%s/standards/peppol/%s-EN16931-UBL.xsl",root,name);
    int input=(int)syscall(SYS_memfd_create,"duavia-document",1u);
    int output=(int)syscall(SYS_memfd_create,"duavia-report",1u);
    if(input<0||output<0||write(input,str(raw),len(raw))!=(ssize_t)len(raw)||lseek(input,0,SEEK_SET)!=0){
        if(input>=0)close(input);
        if(output>=0)close(output);
        fail(503,"peppol-validator-unavailable");
    }
    pid_t pid=fork();
    if(pid==0){
        if(dup2(input,STDIN_FILENO)<0||dup2(output,STDOUT_FILENO)<0)_exit(127);
        alarm(30);
        execlp("duavia-xslt","duavia-xslt",style,"-s:-",(char *)NULL);
        _exit(127);
    }
    close(input);
    int status=0;
    pid_t stopped=-1;
    if(pid>0)do{stopped=waitpid(pid,&status,0);}while(stopped<0&&errno==EINTR);
    off_t n=lseek(output,0,SEEK_END);
    if(pid<=0||stopped!=pid||status||n<=0||n>16777216){close(output);fail(503,"peppol-validator-unavailable");}
    char *text=alloc((size_t)n+1);
    ssize_t readSize=pread(output,text,(size_t)n,0);
    close(output);
    if(readSize!=n)fail(503,"peppol-validator-unavailable");
    xmlDocPtr report=xmlReadMemory(text,(int)n,NULL,NULL,XML_PARSE_NONET|XML_PARSE_NOERROR|XML_PARSE_NOWARNING);
    if(!report)fail(503,"peppol-validator-unavailable");
    defer(freeDocument,report);
    xmlNodePtr top=xmlDocGetRootElement(report);
    bool fired=false;
    if(top&&xmlStrEqual(top->name,BAD_CAST "schematron-output"))svrl(top,&fired);
    if(!fired)fail(503,"peppol-validator-unavailable");
}

const char *apiStandardXML(const char *format,J raw){
    xmlDocPtr doc=apiXMLDocument((const unsigned char *)str(raw),len(raw));
    xmlNodePtr top=xmlDocGetRootElement(doc);
    const char *name=(const char *)top->name,*namespace=space(top),*path=NULL,*id=NULL;
    if(eq(format,"isodoc")){
        iso(doc,namespace);
        xmlNodePtr msg=eq(name,"AppHdr")?child(top,"BizMsgIdr"):child(child(child(top,NULL),"GrpHdr"),"MsgId");
        return apiXMLString(msg,NULL);
    }
    if(eq(format,"epcisxml")){
        if(eq(name,"EPCISDocument"))path="epcis/epcglobal-epcis-2_0.xsd";
        if(eq(name,"EPCISQueryDocument"))path="epcis/epcglobal-epcis-query-2_0.xsd";
        if(eq(name,"EPCISMasterDataDocument"))path="epcis/epcglobal-epcis-masterdata-2_0.xsd";
        xmlNodePtr header=child(child(top,"EPCISHeader"),"StandardBusinessDocumentHeader");
        id=apiXMLString(child(child(header,"DocumentIdentification"),"InstanceIdentifier"),NULL);
    }else if(eq(format,"fhirxml")){
        require(eq(namespace,"http://hl7.org/fhir"),"invalid-fhir-resource");
        path="fhir/fhir-single.xsd";
        id=apiXMLString(child(top,"id"),"value");
    }else if(apiIn(format,"peppoldoc peppolcredit")){
        const char *kind=eq(format,"peppolcredit")?"CreditNote":"Invoice";
        require(eq(name,kind)&&eq(namespace,fmt("urn:oasis:names:specification:ubl:schema:xsd:%s-2",kind)),"peppol-document");
        path=fmt("peppol/xsd/maindoc/UBL-%s-2.1.xsd",kind);
        id=apiXMLString(child(top,"ID"),NULL);
        require(*id,"missing-document-id");
    }
    require(path!=NULL,"invalid-profile-document");
    validate(doc,xmlSchemaNewParserCtxt(fmt("%s/standards/%s",root,path)));
    if(apiIn(format,"peppoldoc peppolcredit")){peppol(raw,"CEN");peppol(raw,"PEPPOL");}
    return id;
}
