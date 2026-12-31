#include "recovery.h"

typedef struct {
    const char *table,*first,*second,*column;
    bool key;
} SealedField;

static J keys(const SealedField *f,J row){
    J args=A(get(row,f->first));
    if(f->second)push(args,get(row,f->second));
    return args;
}

static J page(Rotation *r,const SealedField *f,J last){
    const char *primary=f->second?fmt("%s,%s",f->first,f->second):f->first;
    const char *q=fmt("SELECT %s,%s%s FROM %s WHERE %s IS NOT NULL",primary,f->column,f->key?",key_id":"",f->table,f->column);
    J args=arr();
    if(last&&f->second){
        q=fmt("%s AND (%s>? OR (%s=? AND %s>?))",q,f->first,f->first,f->second);
        args=A(get(last,f->first),get(last,f->first),get(last,f->second));
    }else if(last){q=fmt("%s AND %s>?",q,f->first);args=keys(f,last);}
    return query_args(r->db,fmt("%s ORDER BY %s LIMIT 100 FOR UPDATE",q,primary),args);
}

static void replace(Rotation *r,const SealedField *f,J row,const char *plain){
    const char *where=f->second?fmt("%s=? AND %s=?",f->first,f->second):fmt("%s=?",f->first);
    J args=A(txt(seal_with(r->material,r->id,plain))),id=keys(f,row);
    if(f->key)push(args,txt(r->id));
    each(id,i)push(args,at(id,i));
    const char *statement=fmt("UPDATE %s SET %s=?%s WHERE %s",f->table,f->column,f->key?",key_id=?":"",where);
    if(exec_args(r->db,statement,args)!=1)fail(409,"rotation-conflict");
    const char *verify=fmt("SELECT %s%s FROM %s WHERE %s",f->column,f->key?",key_id":"",f->table,where);
    J stored=at(query_args(r->db,verify,id),0);
    require(stored&&(!f->key||eq(val(stored,"key_id"),r->id))&&
        same(plain,unseal_with(r->material,r->id,val(stored,f->column))),"rotation-verification");
}

void rotate_credentials(Rotation *r,bool write){
    static const SealedField columns[]={
        {"ixl_credentials","credential_id",NULL,"material",true},
        {"ixl_business_routes","route_id",NULL,"token",false},
        {"ixl_reconciliations","run_id",NULL,"cursor_data",false},
        {"ixl_reconciliation_rows","run_id","external_id","payload",false}
    };
    for(size_t n=0;n<sizeof columns/sizeof columns[0];n++){
        const SealedField *field=&columns[n];
        J cursor=obj();
        for(;;){
            void *point=mark();
            rotate_begin(r);
            J batch=page(r,field,get(cursor,"last"));
            size_t count=len(batch);
            each(batch,i){
                void *record=mark();
                J row=at(batch,i);
                const char *encoded=val(row,field->column),*plain=rotate_plain(r,encoded);
                if(write&&(!rotate_current(r,encoded)||(field->key&&!eq(val(row,"key_id"),r->id))))
                    replace(r,field,row,plain);
                release(record);
            }
            if(count){
                J last=at(batch,count-1),next=obj();
                put(next,field->first,get(last,field->first));
                if(field->second)put(next,field->second,get(last,field->second));
                put(cursor,"last",next);
            }
            rotate_commit(r);
            release(point);
            if(count<100)break;
        }
    }
}
