#include "api.h"
#define PCRE2_CODE_UNIT_WIDTH 8
#include <pcre2.h>
#include <ctype.h>

bool apiPattern(const char *pattern,const char *text){
    if(!pattern||!text||strlen(pattern)>32768)return false;
    int err;
    PCRE2_SIZE offset;
    pcre2_code *code=pcre2_compile((PCRE2_SPTR)pattern,PCRE2_ZERO_TERMINATED,PCRE2_UTF|PCRE2_DOLLAR_ENDONLY,&err,&offset,NULL);
    if(!code)return false;
    pcre2_match_data *data=pcre2_match_data_create_from_pattern(code,NULL);
    pcre2_match_context *ctx=pcre2_match_context_create(NULL);
    if(ctx){pcre2_set_match_limit(ctx,1000000);pcre2_set_depth_limit(ctx,512);}
    bool ok=data&&ctx&&pcre2_match(code,(PCRE2_SPTR)text,PCRE2_ZERO_TERMINATED,0,0,data,ctx)>=0;
    pcre2_match_context_free(ctx);
    pcre2_match_data_free(data);
    pcre2_code_free(code);
    return ok;
}

size_t apiChars(const char *text){
    size_t n=0;
    for(const unsigned char *p=(const unsigned char *)text;p&&*p;p++)n+=((*p&192)!=128);
    return n;
}

bool apiIn(const char *value,const char *words){
    if(!value||!*value||strchr(value,' '))return false;
    size_t length=strlen(value);
    for(const char *p=words;p&&*p;){
        p+=strspn(p," ");
        size_t n=strcspn(p," ");
        if(length==n&&!strncmp(value,p,n))return true;
        p+=n;
    }
    return false;
}

J apiWords(const char *text){
    J result=arr();
    char *state=NULL;
    for(char *p=strtok_r(copy(text)," ",&state);p;p=strtok_r(NULL," ",&state))push(result,txt(p));
    return result;
}

bool apiID(J value,int max){
    return apiString(value)&&strlen(str(value))==(size_t)json_object_get_string_len(value)
        &&apiChars(str(value))<=(size_t)max&&apiPattern("^[^\\p{C}\\p{Zl}\\p{Zp}]+$",str(value));
}

static int keyOrder(const void *left,const void *right){
    return strcmp(str(*(J const *)left),str(*(J const *)right));
}

J apiKeys(J value){
    J result=arr();
    apiEachObject(value,k,v){(void)v;push(result,txt(k));}
    json_object_array_sort(result,keyOrder);
    return result;
}

J apiSelect(J data,const char *names){
    J result=obj();
    apiEachObject(data,k,v){if(apiIn(k,names))put(result,k,v);}
    return result;
}

J apiMerge(J a,J b){
    J result=obj();
    {apiEachObject(a,k,v){put(result,k,v);}}
    {apiEachObject(b,k,v){put(result,k,v);}}
    return result;
}

J apiIntersection(J a,J b){
    J result=arr();
    if(apiArray(a)&&apiArray(b))each(a,i){
        J item=at(a,i);
        if(contains(b,str(item))&&!contains(result,str(item)))push(result,item);
    }
    return result;
}

J apiUnion(J a,J b){
    J result=arr();
    if(apiArray(a))each(a,i){if(!contains(result,str(at(a,i))))push(result,at(a,i));}
    if(apiArray(b))each(b,i){if(!contains(result,str(at(b,i))))push(result,at(b,i));}
    return result;
}

bool apiSubset(J a,J b){
    if(a&&!apiArray(a))return false;
    each(a,i){if(!contains(b,str(at(a,i))))return false;}
    return true;
}

J apiDecoded(J value){return apiString(value)&&*str(value)?decode(str(value)):value;}

static const char *significant(const char *p){
    while(*p=='0')p++;
    return p;
}

int apiCompareNumber(const char *a,const char *b){
    int na=(*a=='-'),nb=(*b=='-');
    a=significant(a+na);b=significant(b+nb);
    if(!a[strspn(a,"0.")])na=0;
    if(!b[strspn(b,"0.")])nb=0;
    if(na!=nb)return nb-na;
    size_t x=strcspn(a,"."),y=strcspn(b,".");
    int direction=na?-1:1;
    if(x!=y)return x>y?direction:-direction;
    int comparison=strncmp(a,b,x);
    if(comparison)return comparison>0?direction:-direction;
    a+=x;b+=y;
    if(*a=='.')a++;
    if(*b=='.')b++;
    while(*a||*b){
        char ca=*a?*a++:'0',cb=*b?*b++:'0';
        if(ca!=cb)return ca>cb?direction:-direction;
    }
    return 0;
}
