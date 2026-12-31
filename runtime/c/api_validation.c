#ifndef _DEFAULT_SOURCE
#define _DEFAULT_SOURCE
#endif
#include "api.h"

bool apiDay(const char *s){
    if(!apiPattern("^[0-9]{4}-[0-9]{2}-[0-9]{2}$",s))return false;
    int y=atoi(s),m=atoi(s+5),d=atoi(s+8);
    int days[]={0,31,28,31,30,31,30,31,31,30,31,30,31};
    if(y%4==0&&(y%100!=0||y%400==0))days[2]++;
    return y>0&&m>0&&m<13&&d>0&&d<=days[m];
}

bool apiMoment(const char *s,int precision,char *out){
    if(precision<0||precision>6||!apiPattern("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$",s))return false;
    char day[11]={0};
    memcpy(day,s,10);
    if(!apiDay(day))return false;
    struct tm tm={.tm_year=atoi(s)-1900,.tm_mon=atoi(s+5)-1,.tm_mday=atoi(s+8),.tm_hour=atoi(s+11),.tm_min=atoi(s+14),.tm_sec=atoi(s+17)};
    if(tm.tm_hour>23||tm.tm_min>59||tm.tm_sec>59)return false;
    const char *zone=s+strlen(s)-1;
    int offset=0;
    if(*zone!='Z'){
        zone-=5;
        int hours=atoi(zone+1),minutes=atoi(zone+4);
        if(hours>23||minutes>59)return false;
        offset=(hours*60+minutes)*(*zone=='-'?-60:60);
    }
    char fraction[]="000000";
    if(s[19]=='.')memcpy(fraction,s+20,(size_t)(zone-s-20));
    if(atoi(fraction+precision)!=0)return false;
    time_t ts=timegm(&tm)-offset;
    if(!gmtime_r(&ts,&tm)||tm.tm_year<-1899||tm.tm_year>8099)return false;
    if(out)snprintf(out,32,"%04d-%02d-%02dT%02d:%02d:%02d.%sZ",tm.tm_year+1900,tm.tm_mon+1,tm.tm_mday,tm.tm_hour,tm.tm_min,tm.tm_sec,fraction);
    return true;
}

static bool validInteger(J f,J value){
    if(!apiInt(value))return false;
    int bits=has(f,"bits")?(int)num(get(f,"bits")):64;
    if(bits<1||bits>64)return false;
    if(yes(get(f,"unsigned")))return str(value)[0]!='-'&&(bits==64||json_object_get_uint64(value)<(UINT64_C(1)<<bits));
    if(bits==64)return str(value)[0]=='-'||json_object_get_uint64(value)<=INT64_MAX;
    int64_t bound=INT64_C(1)<<(bits-1);
    return num(value)>=-bound&&num(value)<bound;
}

static bool decimal(J f,J value){
    const char *s=str(value);
    if(!apiString(value)||len(value)>68||!apiPattern("^-?[0-9]+(?:\\.[0-9]+)?$",s))return false;
    const char *dot=strchr(s,'.');
    int scale=dot?(int)strlen(dot+1):0,precision=0;
    if(has(f,"scale")&&num(get(f,"scale"))!=scale)return false;
    for(;*s;s++)if(*s!='-'&&*s!='.'&&(*s!='0'||precision))precision++;
    return (precision?precision:1)<=(has(f,"precision")?num(get(f,"precision")):65);
}

void apiValidate(J field,J value){
    if(!field)fail(422,"unknown-field");
    const char *name=val(field,"key"),*type=val(field,"type");
    if(!value){if(!yes(get(field,"nullable")))fail(422,fmt("null-%s",name));return;}
    bool valid=false;
    if(apiString(value)&&strlen(str(value))!=len(value))fail(422,fmt("invalid-%s",name));
    if(eq(type,"string")){
        size_t max=has(field,"length")?(size_t)num(get(field,"length")):get(field,"mapping")?160:SIZE_MAX;
        valid=apiString(value)&&apiChars(str(value))<=max;
    }else if(eq(type,"integer"))valid=validInteger(field,value);
    else if(eq(type,"decimal"))valid=decimal(field,value);
    else if(eq(type,"boolean"))valid=apiBool(value);
    else if(eq(type,"date"))valid=apiString(value)&&apiDay(str(value));
    else if(eq(type,"datetime"))valid=apiString(value)&&apiMoment(str(value),has(field,"fraction")?(int)num(get(field,"fraction")):6,NULL);
    if(!valid)fail(422,fmt("invalid-%s",name));
}

J apiNormalized(J field,J value){
    char instant[32];
    return value&&apiIs(field,"type","datetime")&&apiMoment(str(value),6,instant)?txt(instant):value;
}

void apiWriteCheck(J def,const char *op,J data,J expected,J allowed,J read){
    require(apiMap(data)&&apiMap(expected),"invalid-document");
    J columns=apiFields(def),rule=apiOps(def,op),names=apiKeys(data);
    if(!yes(get(def,"writesConfirmed"))||!rule||!apiSubset(names,allowed))fail(403,"field-denied");
    require(!eq(op,"update")||len(data)>0,"empty-update");
    require(!eq(op,"delete")||!len(data),"delete-fields");
    require(apiSubset(get(rule,"required"),names),"missing-required");
    J mandatory=get(rule,"expected"),old=apiKeys(expected);
    require(apiSubset(mandatory,old),"missing-expected");
    J permitted=apiIntersection(apiUnion(mandatory,get(rule,"expectedOnChange")),read);
    if(!apiSubset(old,permitted))fail(403,"expected-denied");
    apiEachObject(data,k,v){
        J f=get(columns,k);
        if(!get(f,"target")||yes(get(f,"internal")))fail(403,"read-only");
        apiValidate(f,v);
    }
    apiEachObject(expected,name,prev){apiValidate(get(columns,name),prev);}
}

void apiCheck(DB *db,const char *scope,const char *conn,const char *key,const char *op,J data,J expected){
    require(apiIn(op,"create update delete"),"event-operation");
    J grant=apiGrant(db,scope,conn,key,op),read=apiGrantRule(db,scope,conn,key,"inbound","read");
    apiWriteCheck(get(grant,"definition"),op,data,expected,get(grant,"fields"),get(read,"fields"));
}
