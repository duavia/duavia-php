#include "api.h"

static bool iban(const char *id){
    if(strlen(id)<12||strlen(id)>34)return false;
    J patterns=O("BG",txt("[A-Z]{4}[0-9]{6}[A-Z0-9]{8}"),"CY",txt("[0-9]{8}[A-Z0-9]{16}"),
        "FR",txt("[0-9]{10}[A-Z0-9]{11}[0-9]{2}"),"GR",txt("[0-9]{7}[A-Z0-9]{16}"),
        "IE",txt("[A-Z]{4}[0-9]{14}"),"IT",txt("[A-Z][0-9]{10}[A-Z0-9]{12}"),
        "LI",txt("[0-9]{5}[A-Z0-9]{12}"),"LU",txt("[0-9]{3}[A-Z0-9]{13}"),
        "LV",txt("[A-Z]{4}[A-Z0-9]{13}"),"MT",txt("[A-Z]{4}[0-9]{5}[A-Z0-9]{18}"),
        "NL",txt("[A-Z]{4}[0-9]{10}"),"RO",txt("[A-Z]{4}[A-Z0-9]{16}"));
    J sizes=decode("{\"AT\":16,\"BE\":12,\"CZ\":20,\"DE\":18,\"DK\":14,\"EE\":16,\"ES\":20,\"FI\":14,"
        "\"HR\":17,\"HU\":24,\"IS\":22,\"LT\":16,\"NO\":11,\"PL\":24,\"PT\":21,\"SE\":20,\"SI\":15,\"SK\":20}");
    const char *country=str(bytes(id,2));
    const char *pattern=has(sizes,country)?fmt("[0-9]{%s}",val(sizes,country)):val(patterns,country);
    if(!*pattern||!apiPattern(fmt("^[0-9]{2}%s$",pattern),id+2))return false;
    int check=atoi(str(bytes(id+2,2)));
    if(check<2||check>98)return false;
    int mod=0;
    for(const char *p=fmt("%s%.4s",id+4,id);*p;p++)mod=(*p>='A'?mod*100+*p-55:mod*10+*p-'0')%97;
    return mod==1;
}

static void transfer(J values){
    const char *amount=val(values,"amount"),*at=val(values,"createdAt"),*date=val(values,"executionDate");
    require(apiIs(values,"currency","EUR")&&apiCompareNumber(amount,"0.01")>=0&&apiCompareNumber(amount,"999999999.99")<=0,"profile-transfer-amount");
    require(apiMoment(at,6,NULL)&&apiDay(date)&&strncmp(date,at,10)>=0,"profile-date");
    apiEachObject(values,k,v){
        const char *s=str(v);
        if(apiIn(k,"messageId paymentId instructionId endToEndId"))
            require(apiChars(s)<=35&&*s!='/'&&s[strlen(s)-1]!='/'&&!strstr(s,"//"),"profile-payment-id");
        if(apiIn(k,"initiator debtorName creditorName"))require(apiChars(s)<=70,"profile-party");
        if(eq(k,"remittance"))require(apiChars(s)<=140,"profile-remittance");
        if(apiIn(k,"debtorBic creditorBic"))require(apiPattern("^[A-Z0-9]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?$",s),"profile-bic");
        if(apiIn(k,"debtorIban creditorIban"))require(iban(s),"profile-iban");
    }
}

static void party(J values,const char *prefix){
    const char *countries="AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK";
    const char *country=val(values,fmt("%sCountry",prefix)),*scheme=val(values,fmt("%sScheme",prefix));
    const char *endpoint=val(values,fmt("%sEndpoint",prefix)),*vat=val(values,fmt("%sVatId",prefix));
    require(apiIn(country,countries),"profile-country");
    if(eq(scheme,"0088")){
        require(apiPattern("^[0-9]{13}$",endpoint),"profile-gln");
        int total=0;
        for(int i=0;i<13;i++)total+=(endpoint[i]-'0')*(i%2?3:1);
        require(total%10==0,"profile-gln");
    }else require(eq(scheme,"9947")&&eq(country,"RO")&&apiPattern("^RO[0-9]{2,10}$",endpoint),"profile-endpoint");
    if(*vat){
        require(apiPattern("^[A-Z]{2}[A-Z0-9]{2,14}$",vat),"profile-vat-id");
        const char *code=str(bytes(vat,2));
        require((eq(code,"EL")||(apiIn(code,countries)&&!eq(code,"GR")))&&
            (!eq(code,"RO")||apiPattern("^RO[0-9]{2,10}$",vat)),"profile-vat-id");
    }
}

static void invoice(J v){
    const char *issue=val(v,"issueDate"),*due=val(v,"dueDate");
    require(apiDay(issue)&&apiDay(due)&&strcmp(issue,due)<=0,"profile-date");
    require(apiIn(val(v,"currency"),"EUR RON"),"profile-currency");
    require(apiIn(val(v,"unitCode"),"C62 HUR KGM DAY"),"profile-unit");
    party(v,"seller");party(v,"buyer");
    require(apiCompareNumber(val(v,"quantity"),"0")>0&&apiCompareNumber(val(v,"unitPrice"),"0")>0&&
        apiCompareNumber(val(v,"vatRate"),"0")>0&&apiCompareNumber(val(v,"vatRate"),"100")<=0,"profile-line");
    const char *names[]={"netAmount","vatAmount","payableAmount"};
    const char *expressions[]={"quantity*unitPrice","netAmount*vatRate/100","netAmount+vatAmount"};
    for(int n=0;n<3;n++){
        const char *value=apiMath(expressions[n],v,v,2),*name=names[n];
        if(has(v,name))require(apiCompareNumber(val(v,name),value)==0,"profile-total");
        put(v,name,txt(value));
    }
    require(apiCompareNumber(val(v,"netAmount"),"0")>0&&apiCompareNumber(val(v,"payableAmount"),"1000000000000000000")<0,"profile-amount");
}

void apiPaymentCheck(J model,J data){
    J keys=apiKeys(data),scales=get(model,"scales");
    require(apiSubset(keys,get(model,"fields"))&&apiSubset(get(model,"required"),keys),"profile-fields");
    apiEachObject(data,k,v){
        const char *s=str(v);
        if(has(scales,k)){
            require(apiPattern(fmt("^[0-9]{1,18}(?:\\.[0-9]{1,%s})?$",val(scales,k)),s),"profile-number");
            if(!apiString(v)){J value=txt(s);put(data,k,value);s=str(value);}
        }else require(apiString(v),"profile-field");
        require(apiChars(s)<=1024&&apiPattern("\\S",s)&&!apiPattern("[\\x00-\\x08\\x0b-\\x1f\\x{fffe}\\x{ffff}]",s),"profile-field");
    }
    if(apiIs(model,"standard","isodoc"))transfer(data);
    else invoice(data);
}
