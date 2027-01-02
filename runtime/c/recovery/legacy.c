#include "recovery.h"
#include <ctype.h>

static void emit(int fd,const char *s){
    exact_write(fd,s,strlen(s));
}

static void write_table(DB *db,const char *name,int fd){
    const char *table=quote(db,name);
    J fields=rows(db,fmt("SHOW COLUMNS FROM %s",table));
    require(len(fields)>0,"backup-columns");
    const char *names="",*projection="";
    each(fields,i){
        const char *column=quote(db,val(at(fields,i),"Field"));
        names=fmt("%s%s%s",names,i?",":"",column);
        projection=fmt("%s%sHEX(CONCAT('',%s)) AS c%zu",projection,i?",":"",column,i);
    }
    const char *prefix=fmt("INSERT INTO %s (%s) VALUES (",table,names);
    for(size_t offset=0;;offset+=64){
        void *page=mark();
        J data=rows(db,fmt("SELECT %s FROM %s LIMIT %zu,64",projection,table,offset));
        each(data,i){
            emit(fd,prefix);
            J row=at(data,i);
            each(fields,k){
                J value=get(row,fmt("c%zu",k));
                if(k)emit(fd,",");
                if(!value)emit(fd,"NULL");
                else if(!len(value))emit(fd,"''");
                else{
                    require(len(value)%2==0&&strspn(str(value),"0123456789ABCDEFabcdef")==len(value),"backup-data");
                    emit(fd,"CONCAT('',X'");
                    emit(fd,str(value));
                    emit(fd,"')");
                }
            }
            emit(fd,");\n");
        }
        bool done=len(data)<64;
        release(page);
        if(done)break;
    }
}

static void restore(DB *db,J tables,int fd){
    const char *file=fmt("%s/legacy.sql",variable("DUAVIA_SQL"));
    char *ddl=mysql_schema(file_text(file),db->version),*state=NULL;
    for(char *q=strtok_r(ddl,";",&state);q;q=strtok_r(NULL,";",&state)){
        while(isspace((unsigned char)*q))q++;
        if(!*q)continue;
        require(!strncmp(q,"CREATE TABLE ixl_",17),"backup-schema");
        execute(db,fmt("CREATE TABLE IF NOT EXISTS %s",q+13));
    }
    FILE *input=fdopen(dup(fd),"r");
    require(input!=NULL,"restore-file");
    begin(db);
    for(size_t i=len(tables);i>0;i--)execute(db,fmt("DELETE FROM %s",quote(db,str(at(tables,i-1)))));
    char *line=NULL;
    size_t capacity=0;
    ssize_t n;
    while((n=getline(&line,&capacity,input))>=0){
        require(n>20&&line[n-1]=='\n'&&line[n-2]==';'&&!strncmp(line,"INSERT INTO \x60ixl_",17),"backup-data");
        line[n-2]=0;
        void *point=mark();
        require(execute(db,line)==1,"restore-data");
        release(point);
    }
    free(line);
    require(!ferror(input)&&feof(input)&&!fclose(input),"restore-file");
    commit(db);
}

void legacy_archive(J target,J login,J tables,int fd,bool importing){
    require(eq(val(target,"database"),val(config,"database"))&&exists("paused"),"backup-target");
    J cfg=clone(config);
    if(!has(target,"mysqlSocket")){
        put(cfg,"host",get(target,"host"));
        put(cfg,"port",get(target,"port"));
    }
    DB *db=connect_db(cfg,login);
    db->managed=false;
    J info=one(db,"SELECT DATABASE() AS db_name");
    require(eq(val(info,"db_name"),val(target,"database")),"backup-target");
    if(importing){restore(db,tables,fd);return;}
    begin(db);
    each(tables,i){
        void *point=mark();
        write_table(db,str(at(tables,i)),fd);
        release(point);
    }
    commit(db);
}
