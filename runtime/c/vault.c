#include "vault.h"
#include <openssl/evp.h>
#include <openssl/rand.h>
#include <openssl/crypto.h>

static unsigned char secret[32];
static char key[33];
const char *key_id(void){return key;}
void random_data(unsigned char *out,size_t n){
    if(n>INT_MAX||RAND_bytes(out,(int)n)!=1)fail(503,"entropy");
}
static char *hex(const unsigned char *data,size_t n){
    char *result=alloc(n*2+1);
    for(size_t i=0;i<n;i++)snprintf(result+2*i,3,"%02x",data[i]);
    return result;
}
char *md5hex(const void *data,size_t size){
    unsigned char hash[16];
    if(!EVP_Digest(data,size,hash,NULL,EVP_md5(),NULL))fail(503,"digest");
    return hex(hash,sizeof hash);
}
void initialize_key(const char *file){
    size_t n;
    unsigned char *data=read_file(file,&n);
    if(n!=32)fail(503,"invalid-master");
    memcpy(secret,data,32);
    OPENSSL_cleanse(data,n);
    memcpy(key,md5hex(secret,32),33);
}
char *uuid(void){
    unsigned char b[16];
    random_data(b,16);b[6]=(b[6]&15)|64;b[8]=(b[8]&63)|128;
    char *x=hex(b,16);
    return fmt("%.8s-%.4s-%.4s-%.4s-%.12s",x,x+8,x+12,x+16,x+20);
}
static char *encode(const void *data,size_t size,bool url,bool pad){
    if(size>128u<<20)fail(413,"limit");
    char *s=alloc(4*((size+2)/3)+1);
    int n=EVP_EncodeBlock((unsigned char*)s,data,(int)size);
    if(n<0)fail(503,"encoding");
    if(url)for(char *c=s;*c;c++){if(*c=='+')*c='-';else if(*c=='/')*c='_';}
    if(!pad)while(n&&s[n-1]=='=')s[--n]=0;
    return s;
}
char *base64(const void *data,size_t size,bool url){return encode(data,size,url,!url);}
char *token(void){unsigned char raw[32];random_data(raw,32);return base64(raw,32,true);}
unsigned char *unbase64(const char *text,size_t *size){
    size_t n=strlen(text);
    if(n%4==1||n>(192u<<20))fail(400,"invalid-base64");
    char *s=alloc(n+4);
    for(size_t i=0;i<n;i++)s[i]=text[i]=='-'?'+':text[i]=='_'?'/':text[i];
    while(n%4)s[n++]='=';
    unsigned char *p=alloc(n+1);
    int k=EVP_DecodeBlock(p,(unsigned char*)s,(int)n);
    while(n&&s[n-1]=='='){--k;--n;}
    if(k<0||memchr(s,'=',n)) fail(400,"invalid-base64");
    p[k]=0;if(size)*size=(size_t)k;
    return p;
}
static void crypt_bytes(const unsigned char *material,bool encrypt,const char *aad,unsigned char *raw,char *plain,size_t n){
    EVP_CIPHER_CTX *ctx=EVP_CIPHER_CTX_new();
    if(!ctx) fail(503,"memory");
    int size=0,tail=0;
    unsigned char *src=encrypt?(unsigned char *)plain:raw+12;
    unsigned char *dst=encrypt?raw+12:(unsigned char *)plain;
    int ok=EVP_CipherInit_ex(ctx,EVP_aes_256_gcm(),NULL,material,raw,encrypt)
        &&EVP_CipherUpdate(ctx,NULL,&size,(const unsigned char *)aad,(int)strlen(aad))
        &&EVP_CipherUpdate(ctx,dst,&size,src,(int)n)
        &&(encrypt||EVP_CIPHER_CTX_ctrl(ctx,EVP_CTRL_GCM_SET_TAG,16,raw+12+n))
        &&EVP_CipherFinal_ex(ctx,dst+size,&tail)
        &&(!encrypt||EVP_CIPHER_CTX_ctrl(ctx,EVP_CTRL_GCM_GET_TAG,16,raw+12+n));
    EVP_CIPHER_CTX_free(ctx);
    if(!ok)fail(400,"invalid-seal");
}
char *seal_with(const unsigned char *material,const char *id,const char *text){
    size_t n=strlen(text);
    unsigned char *raw=alloc(n+28);
    random_data(raw,12);
    crypt_bytes(material,true,fmt("duavia.%s",id),raw,(char *)text,n);
    return fmt("%s.%s",id,encode(raw,n+28,true,true));
}
char *unseal_with(const unsigned char *material,const char *id,const char *text){
    const char *separator=strchr(text,'.');
    if(separator&&(separator-text!=32||memcmp(id,text,32)))fail(400,"invalid-seal");
    size_t n;
    unsigned char *raw=unbase64(separator?separator+1:text,&n);
    if(n<28)fail(400,"invalid-seal");
    char *out=alloc(n-27);
    crypt_bytes(material,false,separator?fmt("duavia.%s",id):"duavia",raw,out,n-28);
    return out;
}
char *seal(const char *text){return seal_with(secret,key,text);}
char *unseal(const char *text){return unseal_with(secret,key,text);}
