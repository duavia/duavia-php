#include "catalog.h"
static J action(const char *name){
    const char *rules[]={"NO ACTION","CASCADE","RESTRICT","SET DEFAULT","SET NULL"};
    const char *codes="acrdn",*key=strlen(name)==1?strchr(codes,*name):NULL;
    if(key)return txt(rules[key-codes]);
    char *s=copy(name);
    for(char *p=s;*p;p++)if(*p=='_')*p=' ';
    return txt(s);
}
void source_links(DB *db,const char *d,J lookup,bool fk,bool triggers){
    J keys=fk?rows(db,qForeign(d)):NULL,invalid=obj(),records=arr();
    each(keys,i){
        J r=normalize_row(at(keys,i)),t=get(lookup,val(r,"tbl")),target=get(lookup,val(r,"target_table"));
        push(records,r);
        if(!t||!valid_name(val(r,"target_table"))||!valid_name(val(r,"target_column"))||
            !named(get(t,"columns"),val(r,"col"))||(yes(get(r,"same_schema"))&&!named(get(target,"columns"),val(r,"target_column"))))
            put(invalid,fmt("%s.%s",val(r,"tbl"),val(r,"fk")),boolean(true));
    }
    each(records,i){
        J r=at(records,i),t=get(lookup,val(r,"tbl"));
        if(has(invalid,fmt("%s.%s",val(r,"tbl"),val(r,"fk"))))continue;
        add_foreign(t,get(r,"fk"),get(r,"col"),get(r,"target_table"),get(r,"target_column"),
            action(val(r,"update_rule")),action(val(r,"delete_rule")),yes(get(r,"same_schema")));
    }
    if(!triggers)return;
    J items=rows(db,qTriggers(d));
    each(items,i){
        J r=normalize_row(at(items,i));
        bool mysql=eq(d,"mysql");
        J t=get(lookup,val(r,mysql?"table":"tbl"));
        if(!t)continue;
        char *timing=copy(val(r,mysql?"timing":"timing_name"));
        if(eq(d,"oracle"))timing[strcspn(timing," ")]=0;
        char *event=copy(val(r,mysql?"event":"event_name"));
        while(event){
            char *p=strstr(event," OR ");
            if(p)*p=0;
            add_trigger(t,get(r,mysql?"trigger":"trigger_name"),txt(event),txt(timing));
            event=p?p+4:NULL;
        }
    }
}
static const char *word(char *p){
    p+=strspn(p," \t\"`");
    return fmt("%.*s",(int)strcspn(p," .,\"`()\n"),p);
}
static J rule(char *p,const char *name){
    char *v=strstr(p,name);
    if(v){
        v+=strlen(name);
        const char *options[]={"CASCADE","SET NULL","SET DEFAULT","NO ACTION",NULL};
        for(int i=0;options[i];i++)if(!strncmp(v,options[i],strlen(options[i])))return txt(options[i]);
    }
    return txt("RESTRICT");
}
static void legacy(DB *db,J t,const char *schema){
    J row=normalize_row(one(db,fmt("SHOW CREATE TABLE %s",quote(db,val(t,"name")))));
    char *data=copy(val(row,"create table")),*next;
    for(char *p=strtok_r(data,"\n",&next);p;p=strtok_r(NULL,"\n",&next)){
        char *fk=strstr(p,"FOREIGN KEY"),*ref=fk?strstr(fk,"REFERENCES "):NULL;
        if(!ref)continue;
        char *a=strchr(fk,'('),*b=strchr(ref,'(');
        require(a&&b&&strchr(a,')')&&strchr(b,')'),"invalid-reference");
        char *tail=strchr(b,')');
        *strchr(a,')')=0;*b=0;*tail=0;
        char *name=strstr(p,"CONSTRAINT "),*dot=strchr(ref,'.');
        J constraint=txt(name?word(name+11):fmt("fk_%zu",len(get(t,"foreignKeys"))));
        J target=txt(word(dot?dot+1:ref+11));
        J left=adm_split(a+1,","),right=adm_split(b+1,",");
        require(len(left)==len(right),"invalid-reference");
        each(left,i)add_foreign(t,constraint,txt(word(copy(str(at(left,i))))),target,txt(word(copy(str(at(right,i))))),
            rule(tail+1,"ON UPDATE "),rule(tail+1,"ON DELETE "),!dot||eq(schema,word(ref+11)));
    }
}
J mysql_tables(DB *db){
    J info=normalize_row(one(db,"SELECT VERSION() AS server_version,DATABASE() AS dbname"));
    int a,b,c;
    require(sscanf(val(info,"server_version"),"%d.%d.%d",&a,&b,&c)==3,"source-version");
    int version=a*10000+b*100+c;
    J tables=arr(),lookup=obj(),data=rows(db,"SHOW TABLE STATUS");
    each(data,i){
        J r=normalize_row(at(data,i));
        const char *name=val(r,"name"),*engine=val(r,"engine");
        if(!*engine)engine=val(r,"type");
        if(!*engine||apiIs(r,"comment","SEQUENCE"))continue;
        J t=table_info(tables,name,engine);
        if(!t)continue;
        put(lookup,name,t);put(t,"readOnly",boolean(strcasecmp(engine,"InnoDB")!=0));
        J cols=rows(db,fmt("SHOW %sCOLUMNS FROM %s",version>=40100?"FULL ":"",quote(db,name)));
        each(cols,k){
            J col=normalize_row(at(cols,k));
            source_column(t,O("name",get(col,"field"),"declaration",get(col,"type"),"nullable",get(col,"null"),
                "extra",get(col,"extra"),"defaultvalue",get(col,"default"),"collationName",get(col,"collation")));
        }
        J idx=rows(db,fmt("SHOW INDEX FROM %s",quote(db,name)));
        each(idx,k){
            J x=normalize_row(at(idx,k));
            add_index(t,get(x,"key_name"),get(x,"column_name"),!yes(get(x,"non_unique")),get(x,"sub_part")||apiIs(x,"visible","NO")||apiIs(x,"ignored","YES"));
        }
        if(version<50110&&!yes(get(t,"readOnly")))legacy(db,t,val(info,"dbname"));
    }
    source_links(db,"mysql",lookup,version>=50110,version>=50010);
    return tables;
}
