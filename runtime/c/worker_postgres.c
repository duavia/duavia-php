#include "worker.h"

typedef struct{const unsigned char *p;size_t left;} Frame;

static const unsigned char *take(Frame *frame,size_t n){
    require(n<=frame->left,"cdc-frame");
    const unsigned char *start=frame->p;
    frame->p+=n;
    frame->left-=n;
    return start;
}

static uint32_t number(Frame *frame,int width){
    const unsigned char *start=take(frame,(size_t)width);
    uint32_t value=0;
    for(int i=0;i<width;i++)value=value*256+start[i];
    return value;
}

static const char *name(Frame *frame){
    const unsigned char *end=memchr(frame->p,0,frame->left);
    require(end!=NULL,"cdc-frame");
    return (const char *)take(frame,(size_t)(end-frame->p)+1);
}

static J relation(Frame *frame,J settings,Changes *c){
    const char *ns=name(frame),*table=name(frame);
    if(!S(settings,"schema",ns))table="";
    take(frame,1);
    uint32_t n=number(frame,2);
    J fields=arr(),selected=get(c->columns,table);
    for(uint32_t i=0;i<n;i++){
        take(frame,1);
        const char *field=name(frame);
        uint32_t oid=number(frame,4);
        take(frame,4);
        bool supported=oid==20||oid==21||oid==23||oid==25||oid==1042||oid==1043||oid==2950;
        push(fields,supported&&contains(selected,field)?txt(field):NULL);
    }
    return O("table",txt(table),"fields",fields);
}

static J tuple(Frame *frame,J relation_row){
    J fields=get(relation_row,"fields"),values=obj();
    require(number(frame,2)==len(fields),"cdc-frame");
    each(fields,i){
        int kind=(int)number(frame,1);
        if(kind=='n'||kind=='u')continue;
        require(kind=='t',"cdc-frame");
        uint32_t size=number(frame,4);
        const unsigned char *data=take(frame,size);
        if(at(fields,i))put(values,str(at(fields,i)),bytes(data,size));
    }
    return values;
}

const char *w_pg_changes(DB *db,J settings,const char *position,Changes *c){
    J slot=get(settings,"slot");
    one(db,"SELECT end_lsn FROM pg_replication_slot_advance(?,?::pg_lsn)",slot,txt(position));
    const char *end=V(one(db,"SELECT pg_current_wal_flush_lsn()::text AS pos"),"pos");
    J data=rows(db,"SELECT data FROM pg_logical_slot_peek_binary_changes(?,?::pg_lsn,4000,"
        "'proto_version','1','publication_names',?)",slot,txt(end),get(settings,"publication"));
    J relations=obj();
    bool pending=false;
    each(data,i){
        J raw=get(at(data,i),"data");
        Frame f={(const unsigned char *)str(raw),len(raw)};
        int type=(int)number(&f,1);
        if(type=='B'){require(!pending,"cdc-transaction");pending=true;}
        else if(type=='C'){
            require(pending,"cdc-transaction");
            take(&f,9);
            uint32_t hi=number(&f,4),lo=number(&f,4);
            end=fmt("%X/%X",hi,lo);
            pending=false;
        }else if(type=='R'){
            const char *id=fmt("%u",number(&f,4));
            put(relations,id,relation(&f,settings,c));
        }else if(type=='T'){
            uint32_t count=number(&f,4);
            take(&f,1);
            require(count<=f.left/4,"cdc-frame");
            for(uint32_t j=0;j<count;j++){
                J rel=get(relations,fmt("%u",number(&f,4)));
                require(rel,"cdc-frame");
                w_record(c,V(rel,"table"),NULL);
            }
        }else if(type=='I'||type=='U'||type=='D'){
            J rel=get(relations,fmt("%u",number(&f,4)));
            require(rel&&pending,"cdc-frame");
            int marker=(int)number(&f,1);
            if(marker=='K'||marker=='O'){
                w_record(c,V(rel,"table"),tuple(&f,rel));
                if(type=='D')continue;
                marker=(int)number(&f,1);
            }
            require(marker=='N',"cdc-frame");
            w_record(c,V(rel,"table"),tuple(&f,rel));
        }else require(type=='O'||type=='Y',"cdc-frame");
    }
    require(!pending,"cdc-transaction");
    return end;
}
