#include "service.h"
#include <stdarg.h>
#include <limits.h>

typedef struct item { void (*fn)(void *); void *value; struct item *next; } Item;
static Item *head;
static char code[256];
jmp_buf *handler;
int error_status;
const char *error_code;
_Noreturn void fail(int status,const char *reason) {
    if(reason!=code) snprintf(code,sizeof code,"%s",reason?reason:"invalid");
    error_status=status;
    error_code=code;
    if(handler) longjmp(*handler,1);
    fprintf(stderr,"Duavia %s\n",code);
    _exit(1);
}
void require(bool ok,const char *reason){if(!ok) fail(422,reason);}
void *mark(void){return head;}
void defer(void (*fn)(void *),void *resource){
    Item *i=malloc(sizeof *i);
    if(!i) fail(503,"memory");
    *i=(Item){fn,resource,head};
    head=i;
}
void release(void *point){
    while(head&&head!=point){
        Item *i=head;
        head=i->next;
        i->fn(i->value);
        free(i);
    }
}
void *alloc(size_t n){
    if(n>(512u<<20)) fail(413,"limit");
    void *s=calloc(1,n?n:1);
    if(!s) fail(503,"memory");
    defer(free,s);
    return s;
}
char *copy(const char *text){
    size_t n=strlen(text)+1;
    return memcpy(alloc(n),text,n);
}
char *fmt(const char *format,...){
    va_list a,b;
    va_start(a,format);va_copy(b,a);
    int n=vsnprintf(NULL,0,format,b);
    va_end(b);
    if(n<0) fail(422,"format");
    char *result=alloc((size_t)n+1);
    vsnprintf(result,(size_t)n+1,format,a);
    va_end(a);
    return result;
}
static void drop(void *p){json_object_put(p);}
J own(J value){if(value) defer(drop,value);return value;}
J obj(void){return own(json_object_new_object());}
J arr(void){return own(json_object_new_array());}
J txt(const char *s){return s?own(json_object_new_string(s)):NULL;}
J bytes(const void *p,size_t n){if(n>INT_MAX) fail(413,"limit");return own(json_object_new_string_len(p,(int)n));}
J integer(int64_t n){return own(json_object_new_int64(n));}
J boolean(bool b){return own(json_object_new_boolean(b));}
J get(J parent,const char *name){
    J result=NULL;
    if(name&&json_object_is_type(parent,json_type_object)) json_object_object_get_ex(parent,name,&result);
    return result;
}
J at(J array,size_t index){return json_object_is_type(array,json_type_array)?json_object_array_get_idx(array,index):NULL;}
size_t len(J value){
    switch(json_object_get_type(value)){
    case json_type_array:return json_object_array_length(value);
    case json_type_object:return json_object_object_length(value);
    case json_type_string:return json_object_get_string_len(value);
    default:return 0;
    }
}
void put(J parent,const char *key,J value){
    require(json_object_is_type(parent,json_type_object)&&key,"invalid-document");
    if(json_object_object_add(parent,key,json_object_get(value))!=0) fail(503,"memory");
}
void push(J array,J value){
    require(json_object_is_type(array,json_type_array),"invalid-list");
    if(json_object_array_add(array,json_object_get(value))!=0) fail(503,"memory");
}
bool has(J parent,const char *key){
    J v;
    return json_object_is_type(parent,json_type_object)&&key&&json_object_object_get_ex(parent,key,&v);
}
const char *str(J v){return v?json_object_get_string(v):"";}
const char *val(J parent,const char *key){return str(get(parent,key));}
int64_t num(J v){return json_object_get_int64(v);}
bool eq(const char *a,const char *b){return a&&b&&strcmp(a,b)==0;}
bool yes(J v){return eq(str(v),"1")||eq(str(v),"true")||eq(str(v),"YES");}
bool contains(J a,const char *s){each(a,i) if(eq(str(at(a,i)),s))return true;return false;}
const char *json(J value){return json_object_to_json_string_ext(value,JSON_C_TO_STRING_PLAIN|JSON_C_TO_STRING_NOSLASHESCAPE);}
J decode(const char *s){
    if(!s||!*s)return NULL;
    json_tokener *t=json_tokener_new_ex(256);
    if(!t)fail(503,"memory");
    json_tokener_set_flags(t,JSON_TOKENER_STRICT|JSON_TOKENER_VALIDATE_UTF8);
    J v=json_tokener_parse_ex(t,s,(int)strlen(s)+1);
    json_tokener_free(t);
    return own(v);
}
J clone(J v){
    if(!v)return NULL;
    J result=NULL;
    if(json_object_deep_copy(v,&result,NULL))fail(503,"memory");
    return own(result);
}
J dv_object(const char *first,...){
    J result=obj();
    va_list args;
    va_start(args,first);
    for(const char *key=first;key;key=va_arg(args,const char *))put(result,key,va_arg(args,J));
    va_end(args);return result;
}
J dv_list(size_t count,const J *values){
    J result=arr();
    for(size_t i=0;i<count;i++)push(result,values[i]);
    return result;
}
