#include "api.h"
#include <ctype.h>
#include <gmp.h>

#define CHECK(x) require((x),"invalid-transform")
typedef struct {const char *text;J data,keys;int depth;} Formula;
static void clearQ(void *p){mpq_clear((mpq_ptr)p);}
static void clearZ(void *p){mpz_clear((mpz_ptr)p);}
static mpq_ptr rational(void){
    mpq_ptr n=alloc(sizeof(mpq_t));mpq_init(n);defer(clearQ,n);return n;
}
static mpz_ptr big(void){
    mpz_ptr n=alloc(sizeof(mpz_t));mpz_init(n);defer(clearZ,n);return n;
}

static mpq_ptr number(const char *text){
    CHECK(text&&strlen(text)<=262&&apiPattern("^-?[0-9]+(?:\\.[0-9]+)?$",text));
    char *digits=copy(text),*dot=strchr(digits,'.');
    mpq_ptr n=rational();
    if(dot){
        size_t scale=strlen(dot+1);
        memmove(dot,dot+1,scale+1);
        mpz_ui_pow_ui(mpq_denref(n),10,scale);
    }
    CHECK(mpz_set_str(mpq_numref(n),digits,10)==0);
    mpq_canonicalize(n);
    return n;
}

static const char *decimal(mpq_ptr n,int places){
    CHECK(places>=-1&&places<=130);
    unsigned scale=places<0?130u:(unsigned)places;
    mpz_ptr multiple=big(),rounded=big(),rest=big();
    mpz_ui_pow_ui(multiple,10,scale);
    mpz_mul(multiple,multiple,mpq_numref(n));mpz_abs(multiple,multiple);
    mpz_tdiv_qr(rounded,rest,multiple,mpq_denref(n));
    mpz_mul_ui(rest,rest,2);
    if(mpz_cmp(rest,mpq_denref(n))>=0)mpz_add_ui(rounded,rounded,1);
    size_t digits=mpz_sizeinbase(rounded,10);
    CHECK(digits<=scale+132);
    char *s=mpz_get_str(alloc(digits+2),10,rounded);
    size_t count=strlen(s);
    char *out=alloc(count+scale+5),*p=out;
    if(mpq_sgn(n)<0&&mpz_sgn(rounded))*p++='-';
    if(count<=scale)*p++='0';
    else{memcpy(p,s,count-scale);p+=count-scale;}
    if(scale){
        *p++='.';
        if(count<scale){memset(p,'0',scale-count);p+=scale-count;}
        size_t used=count<scale?count:scale;
        memcpy(p,s+count-used,used);p+=used;
        if(places<0){
            while(p[-1]=='0')p--;
            if(p[-1]=='.')p--;
        }
    }
    *p=0;
    return out;
}

const char *apiFixed(const char *value,int scale){return decimal(number(value),scale);}
const char *apiProduct(J value,J rate,int scale){
    mpq_ptr n=number(str(value)),r=number(str(rate));
    mpq_mul(n,n,r);
    return decimal(n,scale);
}

static char peek(Formula *p){while(*p->text==' ')p->text++;return *p->text;}
static mpq_ptr expression(Formula *p,int priority);

static mpq_ptr operand(Formula *p){
    char c=peek(p);
    if(c=='-'){
        p->text++;CHECK(++p->depth<=12);
        mpq_ptr n=operand(p);p->depth--;
        mpq_neg(n,n);
        return n;
    }
    if(c=='('){
        p->text++;CHECK(++p->depth<=12);
        mpq_ptr n=expression(p,0);p->depth--;
        CHECK(peek(p)==')');p->text++;
        return n;
    }
    const char *start=p->text;
    if(isalpha((unsigned char)c)||c=='_'){
        while(isalnum((unsigned char)*p->text)||*p->text=='_')p->text++;
        const char *key=str(bytes(start,(size_t)(p->text-start)));
        CHECK(!eq(key,"id")&&has(p->keys,key));
        return number(p->data?val(p->data,key):"1");
    }
    while(isdigit((unsigned char)*p->text)||*p->text=='.')p->text++;
    CHECK(start<p->text);
    return number(str(bytes(start,(size_t)(p->text-start))));
}

static mpq_ptr expression(Formula *p,int priority){
    mpq_ptr left=operand(p);
    for(;;){
        char op=peek(p);
        int rank=op=='*'||op=='/'?2:op=='+'||op=='-'?1:0;
        if(rank<=priority)break;
        p->text++;
        mpq_ptr right=expression(p,rank);
        if(!p->data)continue;
        if(op=='+')mpq_add(left,left,right);
        if(op=='-')mpq_sub(left,left,right);
        if(op=='*')mpq_mul(left,left,right);
        if(op=='/'){CHECK(mpq_sgn(right)!=0);mpq_div(left,left,right);}
    }
    return left;
}

const char *apiMath(const char *expr,J data,J keys,int scale){
    CHECK(strlen(expr)<=256&&*expr);
    Formula parser={expr,data,keys,0};
    mpq_ptr value=expression(&parser,0);
    CHECK(!peek(&parser));
    return decimal(value,scale);
}
