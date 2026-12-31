#include "admin.h"
#include "api.h"

bool adm_in(const char *text,const char *options){
    return apiIn(text,options);
}

bool adm_match(const char *text,const char *expr){
    return apiPattern(fmt("^(?:%s)$",expr),text);
}

bool adm_id(J value,size_t max){
    return apiID(value,(int)max);
}

bool adm_num(J value,int64_t low,int64_t high){
    return json_object_is_type(value,json_type_int)&&num(value)>=low&&num(value)<=high;
}

bool adm_secret(const char *value,size_t max){
    return value&&*value&&strlen(value)<=max&&adm_match(value,"[!-~]+");
}

J adm_split(const char *text,const char *sep){
    if(eq(sep," "))return apiWords(text);
    J result=arr();
    char *rest=NULL;
    for(char *part=strtok_r(copy(text),sep,&rest);part;part=strtok_r(NULL,sep,&rest))push(result,txt(part));
    return result;
}

J adm_keys(J value){
    return apiKeys(value);
}

J adm_set(J items){
    J result=obj();
    each(items,i)put(result,str(at(items,i)),boolean(true));
    return result;
}

J adm_lookup(J items,const char *key,const char *value){
    each(items,i)if(eq(val(at(items,i),key),value))return at(items,i);
    return NULL;
}

static int order(const void *a,const void *b){
    return strcmp(str(*(J const *)a),str(*(J const *)b));
}

J adm_sorted(J items){
    json_object_array_sort(items,order);
    return items;
}

J adm_clean(J entry,const char *keys){
    J result=obj(),names=adm_split(keys," ");
    each(names,i){
        const char *name=str(at(names,i));
        put(result,name,get(entry,name));
    }
    return result;
}

J adm_decoded(J row,const char *key){
    return apiDecoded(get(row,key));
}

const char *adm_string(J data,const char *key){
    J v=get(data,key);
    if(!json_object_is_type(v,json_type_string)||strlen(str(v))!=(size_t)json_object_get_string_len(v))return "";
    return str(v);
}

J adm_serialized(J data){
    return data?txt(json(data)):NULL;
}

void adm_affected(int64_t count){
    if(count!=1)fail(409,"conflict");
}
