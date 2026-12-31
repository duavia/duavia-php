#include "recovery.h"
#include <openssl/evp.h>
#include <ctype.h>

static const char *names[]={"config","metadata","admin.crt","admin.key","server.crt","server.key","install-source","mysql-ca.pem","openai",NULL};
static const char *parts[]={"schema","admin","cdc","business_logic","reconciliation","source_cdc",NULL};
static unsigned char *key;

static int compare(const void *a,const void *b){return strcmp(str(*(J const *)a),str(*(J const *)b));}

static const char *schema(J tables){
    const char *folder=variable("DUAVIA_SQL"),*definitions="";
    bool legacy=yes(get(config,"legacyMysql"));
    for(int i=0;legacy?i==0:parts[i]!=NULL;i++){
        const char *data=file_text(fmt("%s/%s.sql",folder,legacy?"legacy":parts[i]));
        definitions=fmt("%s%s%s",definitions,i?"\n":"",data);
        for(const char *p=data;(p=strstr(p,"CREATE TABLE "));){
            p+=13;
            if(!strncmp(p,"IF NOT EXISTS ",14))p+=14;
            if(*p=='`')p++;
            const char *start=p;
            while(isalnum((unsigned char)*p)||*p=='_')p++;
            require(!strncmp(start,"ixl_",4)&&p-start<=64,"schema");
            J name=bytes(start,(size_t)(p-start));
            if(!contains(tables,str(name)))push(tables,name);
        }
    }
    const char *needed[]={"ixl_inbox","ixl_outbox","ixl_cdc_offsets","ixl_cdc_history","ixl_source_cdc",
        "ixl_business_routes","ixl_reconciliations",NULL};
    for(int i=0;needed[i];i++)require(contains(tables,needed[i]),"schema");
    if(!legacy)json_object_array_sort(tables,compare);
    return md5hex(definitions,strlen(definitions));
}

static const char *mac(const char *path,const void *raw,size_t size,int output){
    EVP_MD_CTX *ctx=EVP_MD_CTX_new();
    EVP_PKEY *pkey=EVP_PKEY_new_raw_private_key(EVP_PKEY_HMAC,NULL,key,32);
    require(ctx&&pkey&&EVP_DigestSignInit(ctx,NULL,EVP_md5(),NULL,pkey)==1,"backup-mac");
    if(path){
        int fd=open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
        struct stat st;
        require(fd>=0&&!fstat(fd,&st)&&S_ISREG(st.st_mode),"backup-file");
        unsigned char buffer[65536];
        for(;;){
            ssize_t n=read(fd,buffer,sizeof buffer);
            if(n<0&&errno==EINTR)continue;
            require(n>=0,"backup-file");
            if(!n)break;
            require(EVP_DigestSignUpdate(ctx,buffer,(size_t)n)==1,"backup-mac");
            if(output>=0)exact_write(output,buffer,(size_t)n);
        }
        close(fd);
    }else require(EVP_DigestSignUpdate(ctx,raw,size)==1,"backup-mac");
    unsigned char digest[16];size_t n=sizeof digest;
    require(EVP_DigestSignFinal(ctx,digest,&n)==1&&n==16,"backup-mac");
    EVP_PKEY_free(pkey);
    EVP_MD_CTX_free(ctx);
    char *result=alloc(33);
    for(int i=0;i<16;i++)snprintf(result+i*2,3,"%02x",digest[i]);
    return result;
}

static J authenticate(const char *path,const char *spec){
    size_t n=0;
    const char *raw=read_file(fmt("%s/manifest",path),&n);
    require(same(mac(NULL,raw,n,-1),file_text(fmt("%s/signature",path))),"invalid-signature");
    J info=decode(raw),files=get(info,"files");
    require(eq(val(info,"schema"),spec)&&has(files,"config")&&has(files,"tables.sql"),"backup-schema");
    json_object_object_foreach(files,name,value){
        bool allowed=eq(name,"tables.sql");
        for(int i=0;names[i];i++)if(eq(name,names[i]))allowed=true;
        require(allowed&&same(mac(fmt("%s/%s",path,name),NULL,0,-1),str(value)),"invalid-backup");
    }
    return info;
}

static void discard(void *ptr){
    char *path=ptr;
    if(!*path)return;
    for(int i=0;names[i];i++){
        char name[4096];
        int n=snprintf(name,sizeof name,"%s/%s",path,names[i]);
        if(n>0&&n<(int)sizeof name)unlink(name);
    }
    unlinkat(AT_FDCWD,fmt("%s/tables.sql",path),0);
    unlinkat(AT_FDCWD,fmt("%s/manifest",path),0);
    unlinkat(AT_FDCWD,fmt("%s/signature",path),0);
    rmdir(path);
}

static void backup(const char *spec,J tables){
    const char *root_dir=fmt("%s/backups",base);
    struct stat status;
    require((mkdir(root_dir,0700)==0||errno==EEXIST)&&!lstat(root_dir,&status)&&S_ISDIR(status.st_mode)&&
        !(status.st_mode&0077)&&status.st_uid==geteuid(),"private-backup");
    char *folder=mkdtemp(fmt("%s/duavia-XXXXXX",root_dir));
    require(folder!=NULL,"backup-dir");
    defer(discard,folder);
    J target=client_target();
    const char *file=fmt("%s/tables.sql",folder);
    int fd=open(file,O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC,0600);
    require(fd>=0,"backup-file");
    client_sql(target,tables,fd,false);
    require(!fsync(fd)&&!close(fd),"backup-file");
    J files=O("tables.sql",txt(mac(file,NULL,0,-1)));
    for(int i=0;names[i];i++){
        const char *name=names[i];
        if(!exists(name))continue;
        size_t n=0;
        const void *value=read_file(fmt("%s/%s",home,name),&n);
        store(folder,name,value,n,0600,false);
        put(files,name,txt(mac(NULL,value,n,-1)));
    }
    const char *doc=json(O("target",target,"schema",txt(spec),"files",files));
    store(folder,"manifest",doc,strlen(doc),0600,false);
    store(folder,"signature",mac(NULL,doc,strlen(doc),-1),32,0600,false);
    authenticate(folder,spec);
    sync_folder(root_dir);
    puts(folder);
    *folder=0;
}

void archive_host(const char *action,const char *path){
    size_t size=0;
    key=read_file(master,&size);
    require(size==32,"invalid-master");
    initialize_key(master);
    config=decode(unseal(load("config")));
    require(config!=NULL,"invalid-config");
    J tables=arr();
    const char *spec=schema(tables);
    if(eq(action,"backup")){backup(spec,tables);return;}
    J info=authenticate(path,spec);
    if(eq(action,"verify"))return;
    J target=client_target(),files=get(info,"files");
    require(json_object_equal(target,get(info,"target")),"backup-target");
    char *tmp=fmt("%s/.restore-XXXXXX",base);
    int fd=mkstemp(tmp);
    require(fd>=0&&!unlink(tmp),"restore-file");
    const char *hash=mac(fmt("%s/tables.sql",path),NULL,0,fd);
    require(same(hash,val(files,"tables.sql"))&&lseek(fd,0,SEEK_CUR)>0&&lseek(fd,0,SEEK_SET)==0,"invalid-backup");
    store(home,"paused","1",1,0600,true);
    store(home,"reconcile","1",1,0600,true);
    client_sql(target,tables,fd,true);
    close(fd);
    for(int i=0;names[i];i++){
        const char *name=names[i];
        if(!has(files,name)){if(eq(name,"openai"))erase(name);continue;}
        const void *value=read_file(fmt("%s/%s",path,name),&size);
        require(same(mac(NULL,value,size,-1),val(files,name)),"invalid-backup");
        store(home,name,value,size,0600,true);
    }
    sync_folder(home);
}
