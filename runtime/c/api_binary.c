#include "api.h"
#include <math.h>
#include <libxml/xmlstring.h>

typedef struct{unsigned char *data;size_t pos,limit;} Pack;

static uint64_t take(Pack *p,unsigned count){
    if(count>p->limit-p->pos)fail(400,"malformed-payload");
    uint64_t result=0;
    while(count--)result=(result<<8)|p->data[p->pos++];
    return result;
}

static J readValue(Pack *p,int depth){
    if(depth>16)fail(400,"malformed-payload");
    unsigned code=(unsigned)take(p,1);
    if(code<=0x7f||code>=0xe0)return integer((int8_t)code);
    if(code==0xc0)return NULL;
    if(code==0xc2||code==0xc3)return boolean(code==0xc3);
    if(code>=0xcc&&code<=0xd3){
        unsigned n=1u<<((code-0xcc)%4);
        uint64_t i=take(p,n);
        if(code<0xd0)return own(json_object_new_uint64(i));
        if(n<8&&(i&(UINT64_C(1)<<(n*8-1))))i|=UINT64_MAX<<(n*8);
        return integer((int64_t)i);
    }
    if(code==0xca||code==0xcb){
        double value;
        if(code==0xca){uint32_t bits=(uint32_t)take(p,4);float f;memcpy(&f,&bits,4);value=f;}
        else{uint64_t bits=take(p,8);memcpy(&value,&bits,8);}
        if(!isfinite(value))fail(400,"malformed-payload");
        return own(json_object_new_double(value));
    }
    if((code>=0xa0&&code<=0xbf)||(code>=0xd9&&code<=0xdb)){
        size_t n=code<=0xbf?code&31:take(p,1u<<(code-0xd9));
        if(n>p->limit-p->pos||memchr(p->data+p->pos,0,n))fail(400,"malformed-payload");
        J text=bytes(p->data+p->pos,n);
        if(!xmlCheckUTF8((const xmlChar *)str(text)))fail(400,"malformed-payload");
        p->pos+=n;
        return text;
    }
    if((code>=0x80&&code<=0x8f)||code==0xde||code==0xdf){
        size_t n=code<0x90?code&15:take(p,code==0xde?2:4);
        if(n>4096)fail(400,"malformed-payload");
        J data=obj();
        while(n--){
            J key=readValue(p,depth+1);
            if(!apiString(key)||has(data,str(key)))fail(400,"malformed-payload");
            put(data,str(key),readValue(p,depth+1));
        }
        return data;
    }
    fail(400,"malformed-payload");
}

J apiUnpackBinary(const unsigned char *raw,size_t size){
    Pack p={(unsigned char *)raw,0,size};
    J value=readValue(&p,0);
    if(!apiMap(value)||p.pos!=size)fail(400,"malformed-payload");
    return value;
}

static void emit(Pack *p,uint64_t number,unsigned count){
    if(count>p->limit-p->pos)fail(413,"mapped-size");
    for(unsigned i=count;i>0;i--)p->data[p->pos++]=(unsigned char)(number>>(8*(i-1)));
}

static void writeText(Pack *p,const char *s,size_t n){
    if(n<=31)emit(p,0xa0+n,1);
    else if(n<=255){emit(p,0xd9,1);emit(p,n,1);}
    else if(n<=65535){emit(p,0xda,1);emit(p,n,2);}
    else{emit(p,0xdb,1);emit(p,n,4);}
    if(n>p->limit-p->pos)fail(413,"mapped-size");
    memcpy(p->data+p->pos,s,n);p->pos+=n;
}

static void writeValue(Pack *p,J value){
    if(!value)emit(p,0xc0,1);
    else if(apiBool(value))emit(p,yes(value)?0xc3:0xc2,1);
    else if(apiString(value))writeText(p,str(value),len(value));
    else if(apiInt(value)){
        bool negative=*str(value)=='-';
        uint64_t n=negative?(uint64_t)num(value):json_object_get_uint64(value);
        if((!negative&&n<128)||(negative&&num(value)>=-32))emit(p,n,1);
        else{emit(p,negative?0xd3:0xcf,1);emit(p,n,8);}
    }else if(json_object_is_type(value,json_type_double)){
        double d=json_object_get_double(value);
        uint64_t bits;
        memcpy(&bits,&d,8);
        emit(p,0xcb,1);emit(p,bits,8);
    }else if(apiMap(value)){
        require(len(value)<=4096,"invalid-fields");
        if(len(value)<=15)emit(p,0x80+len(value),1);
        else{emit(p,0xde,1);emit(p,len(value),2);}
        apiEachObject(value,k,v){writeText(p,k,strlen(k));writeValue(p,v);}
    }else fail(422,"invalid-document");
}

J apiPack(J body){
    Pack p={alloc(1048576),0,1048576};
    writeValue(&p,body);
    return bytes(p.data,p.pos);
}
