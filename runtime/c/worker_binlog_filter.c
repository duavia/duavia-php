#include "worker.h"
#include <ctype.h>

static uint64_t le(const unsigned char *p,int n){
    uint64_t value=0;
    for(int k=n-1;k>=0;k--)value=(value<<8)|p[k];
    return value;
}

typedef struct {
    bool open,changed;
    size_t count;
    uint64_t internal[64];
} Transaction;

static bool close_group(Transaction *group){
    if(!group->open||!group->changed)return false;
    *group=(Transaction){0};
    return true;
}

static bool control(const unsigned char *p,size_t n,Transaction *tx){
    if(n<14)return false;
    size_t offset=14+p[8]+le(p+11,2);
    if(offset>=n||p[offset-1])return false;
    const unsigned char *sql_text=p+offset;
    size_t size=n-offset;
    if((size==5||size==9)&&!memcmp(sql_text,"BEGIN",5)){
        if(tx->open)return false;
        tx->open=true;
        return true;
    }
    if((size==6||size==10)&&!memcmp(sql_text,"COMMIT",6))return close_group(tx);
    return false;
}

static bool map_table(const unsigned char *body,size_t n,Transaction *tx){
    if(!tx->open||n<11||tx->count==64)return false;
    size_t offset=10+body[8];
    if(offset>=n||body[offset-1])return false;
    size_t length=body[offset++];
    if(length<5||offset+length>=n||body[offset+length]||memcmp(body+offset,"ixl_",4))return false;
    for(size_t k=0;k<length;k++)if(body[offset+k]!='_'&&!isalnum(body[offset+k]))return false;
    tx->internal[tx->count++]=le(body,6);
    return true;
}

static bool rows_for_internal(const unsigned char *body,size_t n,Transaction *tx){
    if(!tx->open||n<8)return false;
    uint64_t id=le(body,6);
    for(size_t k=0;k<tx->count;k++){
        if(tx->internal[k]!=id)continue;
        tx->changed=true;
        if(le(body+6,2)&1)tx->count=0;
        return true;
    }
    return false;
}

bool w_only_internal(int fd,off_t from,off_t end){
    if(from<100||end<=from||end-from>8388608)return false;
    unsigned char fde[96];
    if(pread(fd,fde,sizeof fde,4)!=sizeof fde||fde[4]!=15||le(fde+19,2)!=4||fde[75]!=19||
        fde[77]!=13||fde[94]!=8)return false;
    Transaction tx={0};
    unsigned events=0;
    while(from<end){
        unsigned char header[19],body[768];
        if(++events>2048||end-from<19||pread(fd,header,sizeof header,from)!=sizeof header)return false;
        uint64_t size=le(header+9,4);
        if(size<19||size>(uint64_t)(end-from)||le(header+13,4)!=(uint64_t)from+size)return false;
        size_t n=size-19<sizeof body?size-19:sizeof body;
        if(pread(fd,body,n,from+19)!=(ssize_t)n)return false;
        from+=(off_t)size;
        switch(header[4]){
        case 33: case 34:
            if(tx.open||from==end)return false;
            break;
        case 2:
            if(size-19>n||!control(body,n,&tx))return false;
            break;
        case 19:
            if(!map_table(body,n,&tx))return false;
            break;
        case 23: case 24: case 25: case 30: case 31: case 32: case 39:
            if(!rows_for_internal(body,n,&tx))return false;
            break;
        case 16:
            if(!close_group(&tx))return false;
            break;
        default:
            return false;
        }
    }
    return !tx.open;
}
