#include "pack.h"
#include <curl/curl.h>
#include <libxml/HTMLparser.h>
#include <libxml/xpath.h>
#include <errno.h>
#include <sys/wait.h>

typedef struct { char *data;size_t n,max; } Buffer;
static size_t append(char *s,size_t size,size_t count,void *target){
    Buffer *b=target;
    size_t n=size*count;
    if(n>b->max-b->n)return 0;
    memcpy(b->data+b->n,s,n);b->n+=n;return n;
}
char *download(const char *url,const char *digest,size_t max,size_t *size){
    CURL *c=curl_easy_init();
    require(c!=NULL,"curl");
    Buffer b={alloc(max+1),0,max};
    curl_easy_setopt(c,CURLOPT_URL,url);
    curl_easy_setopt(c,CURLOPT_USERAGENT,"Duavia schema packaging");
    curl_easy_setopt(c,CURLOPT_TIMEOUT,120L);
    curl_easy_setopt(c,CURLOPT_WRITEFUNCTION,append);
    curl_easy_setopt(c,CURLOPT_WRITEDATA,&b);
    CURLcode res;
    long status=0;
    size_t host=strcspn(url+8,"/")+8;
    for(int redirects=0;;redirects++){
        res=curl_easy_perform(c);
        curl_easy_getinfo(c,CURLINFO_RESPONSE_CODE,&status);
        if(res||status<300||status>=400||redirects>=5)break;
        char *next=NULL;
        curl_easy_getinfo(c,CURLINFO_REDIRECT_URL,&next);
        require(next&&!strncmp(url,next,host)&&next[host]=='/',url);
        curl_easy_setopt(c,CURLOPT_URL,copy(next));
        b.n=0;
    }
    b.data[b.n]=0;
    curl_easy_cleanup(c);
    require(!res&&status==200,fmt("%s %ld %s",url,status,curl_easy_strerror(res)));
    require(!digest||eq(md5hex(b.data,b.n),digest),url);
    if(b.n>=3&&!memcmp(b.data,"\xef\xbb\xbf",3)){b.data+=3;b.n-=3;}
    if(size)*size=b.n;
    return b.data;
}
struct archive *unpack(const char *url,const char *digest){
    size_t n;
    char *data=download(url,digest,192u<<20,&n);
    struct archive *a=archive_read_new();
    archive_read_support_format_zip(a);
    require(!archive_read_open_memory(a,data,n),url);
    return a;
}
char *extract(struct archive *a,struct archive_entry *entry){
    int64_t n=archive_entry_size(entry);
    require(n>0&&n<=(32<<20),"archive-entry");
    char *data=alloc(n+1);
    require(archive_read_data(a,data,n)==n,"archive-data");
    return data;
}
void store(const char *name,const char *data){
    char *path=copy(name);
    for(char *p=path;*p;p++)if(*p=='/'){
        *p=0;require(!mkdir(path,0755)||errno==EEXIST,path);*p='/';
    }
    FILE *f=fopen(name,"wb");
    size_t n=strlen(data);
    require(f&&fwrite(data,1,n,f)==n&&!fclose(f),name);
}
static void extract_files(const char *url,const char *digest,J files,bool common){
    void *m=mark();
    struct archive *a=unpack(url,digest);
    struct archive_entry *entry;
    size_t count=0;
    while(archive_read_next_header(a,&entry)==ARCHIVE_OK){
        const char *name=archive_entry_pathname(entry),*path=val(files,name);
        if(*path)count++;
        else if(common&&!strncmp(name,"xsd/common/",11)&&strspn(name+11,"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.-_")==strlen(name+11)&&strstr(name,".xsd"))path=fmt("peppol/%s",name);
        else continue;
        char *data=extract(a,entry);
        if(eq(name,"fhir.schema.json")){
            json_tokener *parser=json_tokener_new_ex(256);
            J schema=own(json_tokener_parse_ex(parser,data,strlen(data)));
            require(len(get(schema,"oneOf"))>0,fmt("FHIR schema, %s at byte %zu",
                json_tokener_error_desc(json_tokener_get_error(parser)),json_tokener_get_parse_end(parser)));
            json_tokener_free(parser);
        }
        store(path,data);
    }
    archive_read_free(a);
    require(count==len(files),url);
    release(m);
}
static void xslt(char *a,char *b,char *c){
    pid_t pid=fork();
    if(!pid){
        if(!chdir("peppol"))execlp("xslt3","xslt3",a,b,c,NULL);
        _exit(1);
    }
    int status;
    require(pid>0&&waitpid(pid,&status,0)==pid&&!status,"xslt3");
}
static void peppol(void){
    extract_files("https://repo.maven.apache.org/maven2/name/dmaus/schxslt/schxslt2/1.10.3/schxslt2-1.10.3.jar",
        "ba392027ccf2f5fe4356c032885152e1",O("content/transpile.xsl",txt("peppol/transpile.xsl")),false);
    J specs=O("CEN-EN16931-UBL",txt("c3cc61e8d32dd16c2a354dc0a10bc033"),"PEPPOL-EN16931-UBL",txt("712cc641b2dc464cb1a0f4d877b0d8d5"));
    json_object_object_foreach(specs,name,digest){
        void *m=mark();
        char *url=fmt("https://raw.githubusercontent.com/OpenPEPPOL/peppol-bis-invoice-3/3.0.22/rules/sch/%s.sch",name);
        store(fmt("peppol/%s.sch",name),download(url,str(digest),64<<20,NULL));
        xslt("-xsl:transpile.xsl",fmt("-s:%s.sch",name),fmt("-o:%s.xsl",name));
        xslt(fmt("-xsl:%s.xsl",name),fmt("-export:%s.sef.json",name),"-nogo");
        release(m);
    }
    extract_files("https://docs.oasis-open.org/ubl/os-UBL-2.1/UBL-2.1.zip","d6122e53220eb8e2732ef0d0c7474b21",
        O("xsd/maindoc/UBL-Invoice-2.1.xsd",txt("peppol/xsd/maindoc/UBL-Invoice-2.1.xsd"),
          "xsd/maindoc/UBL-CreditNote-2.1.xsd",txt("peppol/xsd/maindoc/UBL-CreditNote-2.1.xsd")),true);
}
static void refs(J doc,J result){
    if(json_object_is_type(doc,json_type_array)){each(doc,i)refs(at(doc,i),result);}
    if(!json_object_is_type(doc,json_type_object))return;
    json_object_object_foreach(doc,k,v){
        if(eq(k,"$ref"))put(result,str(v),O("$ref",v));
        else refs(v,result);
    }
}
static void document(const char *name,J doc){
    J result=obj();
    refs(doc,result);
    json_object_object_foreach(result,k,v){
        (void)v;
        require(!strncmp(k,"#/definitions/",14)&&has(get(doc,"definitions"),k+14),name);
    }
    store(name,json(doc));
}
static void roster(const char *service){
    void *m=mark();
    char *url=fmt("https://www.imsglobal.org/spec/oneroster/v1p2/%s/bind/rest",service);
    char *html=download(url,NULL,16<<20,NULL);
    xmlDocPtr page=htmlReadMemory(html,strlen(html),NULL,"UTF-8",HTML_PARSE_NOERROR|HTML_PARSE_NOWARNING|HTML_PARSE_NONET);
    require(page!=NULL,url);
    xmlXPathContextPtr ctx=xmlXPathNewContext(page);
    xmlXPathObjectPtr nodes=xmlXPathEvalExpression(BAD_CAST "//pre",ctx);
    J doc=NULL;
    if(nodes&&nodes->nodesetval)for(int i=0;i<nodes->nodesetval->nodeNr;i++){
        xmlChar *text=xmlNodeGetContent(nodes->nodesetval->nodeTab[i]);
        J data=decode((const char*)text);
        xmlFree(text);
        if(eq(val(data,"openapi"),"3.1.0")){require(!doc,url);doc=data;}
    }
    xmlXPathFreeObject(nodes);xmlXPathFreeContext(ctx);xmlFreeDoc(page);
    J info=get(doc,"info"),entries=obj(),roots=arr();
    require(eq(val(info,"version"),"1.2"),url);
    refs(get(doc,"paths"),entries);
    json_object_object_foreach(entries,k,v){(void)k;push(roots,v);}
    require(len(roots)>0,url);
    document(fmt("oneroster-%s.json",service),O("$schema",txt("https://json-schema.org/draft/2020-12/schema"),
        "title",txt(fmt("OneRoster 1.2 %s",service)),"source",txt(url),"license",get(info,"license"),
        "definitions",get(get(doc,"components"),"schemas"),"anyOf",roots));
    release(m);
}
int main(int argc,char **argv){
    require(argc==2&&(!mkdir(argv[1],0755)||errno==EEXIST)&&!chdir(argv[1]),"standards-directory");
    extract_files("https://hl7.org/fhir/R4/fhir.schema.json.zip",NULL,O("fhir.schema.json",txt("fhir/fhir.schema.json")),false);
    extract_files("https://hl7.org/fhir/R4/fhir-all-xsd.zip",NULL,O("fhir-single.xsd",txt("fhir/fhir-single.xsd"),
        "xml.xsd",txt("fhir/xml.xsd"),"fhir-xhtml.xsd",txt("fhir/fhir-xhtml.xsd")),false);
    J doc=decode(download(GS1 "epcis-json-schema.json",NULL,16<<20,NULL));
    require(eq(val(doc,"$id"),GS1 "epcis-json-schema.json"),"epcis");
    document("epcis-2.0.json",doc);
    roster("rostering");roster("gradebook");roster("resource");
    xml_schemas();
    peppol();
    return 0;
}
