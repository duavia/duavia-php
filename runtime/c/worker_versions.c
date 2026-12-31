#include "worker.h"
#include <strings.h>

static void projected(DB *db,const char *table,const char *suffix,J args,Changes *changes){
    J names=get(changes->columns,table);
    bool oracle=eq(dialect(db),"oracle");
    const char *selected="";
    each(names,i)selected=fmt("%s%s%s AS k%zu",selected,i?",":"",quote(db,str(at(names,i))),i);
    if(!len(names))selected=oracle?"VERSIONS_STARTSCN":"TOP (1) __$operation";
    J data=query_args(db,fmt("SELECT %s FROM %s",selected,suffix),args);
    each(data,i){
        J row=obj();
        each(names,j)put(row,str(at(names,j)),get(at(data,i),fmt("k%zu",j)));
        w_record(changes,table,row);
    }
}

static const char *instance_name(const char *name){
    require(*name&&strlen(name)<=128,"cdc-coverage");
    char *result=alloc(2*strlen(name)+1),*p=result;
    while(*name){if(*name==']')*p++=']';*p++=*name++;}
    return result;
}

const char *w_versions(DB *db,J settings,const char *position,Changes *changes){
    J high=w_high(db),tables=apiKeys(changes->targets);
    if(eq(dialect(db),"oracle")){
        int64_t last=num(txt(position));
        require(last>0&&last<=num(high),"cdc-position");
        if(last==num(high))return position;
        each(tables,i){
            const char *table=str(at(tables,i));
            const char *suffix=fmt("%s VERSIONS BETWEEN SCN ? AND ? WHERE (VERSIONS_STARTSCN>? OR VERSIONS_ENDSCN>?)%s",
                quote(db,table),len(get(changes->columns,table))?"":" AND ROWNUM=1");
            projected(db,table,suffix,A(txt(position),high,txt(position),txt(position)),changes);
        }
    }else{
        require(eq(dialect(db),"sqlserver")&&apiPattern("^[0-9A-Fa-f]{20}$",position)&&
            strcasecmp(position,str(high))<=0,"cdc-position");
        if(!strcasecmp(position,str(high)))return position;
        J start=one(db,"SELECT CONVERT(varchar(20),sys.fn_cdc_increment_lsn(CONVERT(binary(10),?,2)),2) AS pos",txt(position));
        const char *lo=V(start,"pos");
        require(strlen(lo)==20,"cdc-position");
        each(tables,i){
            const char *table=str(at(tables,i));
            const char *instance=V(get(settings,"instances"),table);
            const char *escaped=instance_name(instance);
            J minimum=one(db,"SELECT CONVERT(varchar(20),sys.fn_cdc_get_min_lsn(?),2) AS pos",txt(instance));
            const char *bound=V(minimum,"pos");
            w_require(strlen(bound)==20&&!eq(bound,"00000000000000000000")&&strcasecmp(lo,bound)>=0,409,"cdc-retention");
            const char *expr=fmt("cdc.[fn_cdc_get_all_changes_%s](CONVERT(binary(10),?,2),CONVERT(binary(10),?,2),'all update old')",escaped);
            projected(db,table,expr,A(txt(lo),high),changes);
        }
    }
    return str(high);
}
