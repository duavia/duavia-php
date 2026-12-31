#include "api.h"

#define CHECK(x) require((x),"invalid-transform")

void apiTransformCheck(J mapping){
    J paths=get(mapping,"fields"),rules=get(mapping,"transforms");
    bool outbound=apiIs(mapping,"direction","outbound");
    CHECK(apiMap(paths)&&apiIs(mapping,"format","json")&&(outbound||apiIs(mapping,"direction","inbound")));
    CHECK(!has(mapping,"transforms")||apiMap(rules));
    J attributes=O("formula",txt("expr"),"concat",txt("field separator"),"currency",txt("from to rate scale"),
        "if",txt("equals yes no"),"date",txt("format"),"split",txt("separator"),"join",txt("separator"),
        "mask",txt("keep"),"redact",txt(""));
    apiEachObject(rules,k,spec){
        const char *op=val(spec,"op");
        CHECK(!eq(k,"id")&&has(paths,k)&&has(attributes,op));
        J required=apiWords(val(attributes,op));
        CHECK(len(spec)==len(required)+1);
        each(required,i){
            const char *name=str(at(required,i));
            J v=get(spec,name);
            CHECK(apiIn(name,"keep scale")?apiInt(v):(apiString(v)&&apiChars(str(v))<=256));
        }
        if(eq(op,"formula"))apiMath(val(spec,"expr"),NULL,paths,-1);
        if(eq(op,"concat"))CHECK(has(paths,val(spec,"field"))&&!apiIs(spec,"field","id"));
        if(eq(op,"currency")){
            const char *a=val(spec,"from"),*b=val(spec,"to"),*rate=val(spec,"rate");
            int64_t scale=num(get(spec,"scale"));
            CHECK(apiPattern("^[A-Z]{3}$",a)&&apiPattern("^[A-Z]{3}$",b)&&!eq(a,b)&&scale>=0&&scale<=12);
            CHECK(apiPattern("^[0-9]{1,65}(?:\\.[0-9]{1,65})?$",rate)&&apiCompareNumber(rate,"0")>0);
        }
        if(eq(op,"date"))CHECK(apiIn(val(spec,"format"),"YYYY-MM-DD DD.MM.YYYY DD/MM/YYYY YYYYMMDD"));
        if(apiIn(op,"split join")){
            size_t n=apiChars(val(spec,"separator"));
            CHECK(outbound==eq(op,"split")&&n>0&&n<=16);
        }
        if(apiIn(op,"mask redact")){
            int64_t keep=num(get(spec,"keep"));
            CHECK(outbound&&(eq(op,"redact")||(keep>=1&&keep<=16)));
        }
    }
    if(has(mapping,"connector"))adm_check_connector(mapping);
}

static J dateValue(const char *format,const char *s,bool inbound){
    bool iso=eq(format,"YYYY-MM-DD"),compact=eq(format,"YYYYMMDD");
    char sep=eq(format,"DD.MM.YYYY")?'.':'/';
    const char *date=s;
    if(inbound&&!iso){
        if(compact){CHECK(strlen(s)==8);date=fmt("%.4s-%.2s-%.2s",s,s+4,s+6);}
        else{CHECK(strlen(s)==10&&s[2]==sep&&s[5]==sep);date=fmt("%.4s-%.2s-%.2s",s+6,s+3,s);}
    }
    if(!inbound&&strlen(date)>10){CHECK(apiMoment(date,6,NULL));date=fmt("%.10s",s);}
    CHECK(apiDay(date));
    if(inbound||iso)return txt(date);
    if(compact)return txt(fmt("%.4s%.2s%.2s",date,date+5,date+8));
    return txt(fmt("%.2s%c%.2s%c%.4s",date+8,sep,date+5,sep,date));
}

static J convert(J spec,J value,J data,J field,J paths,bool inbound){
    const char *op=val(spec,"op"),*s=str(value),*sep=val(spec,"separator");
    if(eq(op,"concat")){
        J other=get(data,val(spec,"field"));
        CHECK(other&&!apiMap(other)&&!apiArray(other));
        return txt(fmt("%s%s%s",s,sep,str(other)));
    }
    if(eq(op,"if"))return get(spec,apiIs(spec,"equals",s)?"yes":"no");
    if(eq(op,"date"))return dateValue(val(spec,"format"),s,inbound);
    if(eq(op,"currency"))return txt(apiProduct(value,get(spec,"rate"),(int)num(get(spec,"scale"))));
    if(eq(op,"formula")){
        int scale=has(field,"scale")?(int)num(get(field,"scale")):-1;
        return txt(apiMath(val(spec,"expr"),data,paths,scale));
    }
    if(eq(op,"split")){
        CHECK(apiString(value)&&*sep);
        J result=arr();
        const char *p;
        while((p=strstr(s,sep))){
            CHECK(len(result)<4095);
            push(result,bytes(s,(size_t)(p-s)));s=p+strlen(sep);
        }
        push(result,txt(s));
        return result;
    }
    CHECK(eq(op,"join")&&apiArray(value)&&len(value)<=4096&&*sep);
    size_t n=1;
    each(value,i){
        J v=at(value,i);
        CHECK(v&&!apiArray(v)&&!apiMap(v));
        n+=strlen(str(v))+strlen(sep);
    }
    CHECK(n<=(1<<20));
    char *result=alloc(n),*cursor=result;
    each(value,i){
        if(i){memcpy(cursor,sep,strlen(sep));cursor+=strlen(sep);}
        const char *text=str(at(value,i));
        memcpy(cursor,text,strlen(text));cursor+=strlen(text);
    }
    return txt(result);
}

J apiTransform(J mapping,J data,J definition){
    J rules=get(mapping,"transforms");
    if(!len(rules))return data;
    bool inbound=apiIs(mapping,"direction","inbound");
    J masks=obj(),columns=definition?apiFields(definition):NULL;
    {apiEachObject(rules,k,spec){if(apiIn(val(spec,"op"),"mask redact"))put(masks,k,spec);}}
    CHECK(!inbound||!len(masks));
    J values=apiApplyMasks(masks,data),result=apiMerge(values,NULL);
    apiEachObject(rules,k,spec){
        if(!get(values,k)||get(masks,k))continue;
        J field=get(columns,k);
        J v=convert(spec,get(values,k),values,field,get(mapping,"fields"),inbound);
        if(apiIs(field,"type","boolean")){
            CHECK(apiIn(str(v),"true false"));v=boolean(eq(str(v),"true"));
        }
        if(apiIs(field,"type","integer")){
            const char *s=str(v);
            CHECK(apiPattern("^-?[0-9]{1,20}(?:\\.0+)?$",s));
            CHECK(apiCompareNumber(s,"-9223372036854775808")>=0&&apiCompareNumber(s,"18446744073709551615")<=0);
            v=*s=='-'?integer(strtoll(s,NULL,10)):own(json_object_new_uint64(strtoull(s,NULL,10)));
        }
        put(result,k,v);
    }
    return result;
}
