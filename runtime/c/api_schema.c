#include "api.h"
#include <math.h>

typedef struct {J schema;size_t budget;} Validator;

J apiSchemaRef(J schema,const char *ref){
    if(strncmp(ref,"#/",2))return NULL;
    char *state=NULL;
    for(char *part=strtok_r(copy(ref+2),"/",&state);part;part=strtok_r(NULL,"/",&state)){
        char *out=part;
        for(char *p=part;*p;p++){
            if(*p=='~'&&(p[1]=='0'||p[1]=='1'))*out++=(*++p=='0')?'~':'/';
            else *out++=*p;
        }
        *out=0;
        if(apiArray(schema)&&apiPattern("^[0-9]+$",part))schema=at(schema,(size_t)strtoul(part,NULL,10));
        else schema=get(schema,part);
        if(!schema)break;
    }
    return schema;
}

static bool hasType(const char *type,J data){
    if(eq(type,"object"))return apiMap(data);
    if(eq(type,"array"))return apiArray(data);
    if(eq(type,"boolean"))return apiBool(data);
    if(eq(type,"string"))return apiString(data);
    if(eq(type,"null"))return !data;
    if(eq(type,"number"))return apiInt(data)||json_object_is_type(data,json_type_double);
    if(eq(type,"integer"))return apiInt(data)||(json_object_is_type(data,json_type_double)&&floor(json_object_get_double(data))==json_object_get_double(data));
    return false;
}

static bool stringCheck(J schema,const char *s){
    size_t n=apiChars(s);
    if(get(schema,"minLength")&&n<(size_t)num(get(schema,"minLength")))return false;
    if(get(schema,"maxLength")&&n>(size_t)num(get(schema,"maxLength")))return false;
    if(get(schema,"pattern")&&!apiPattern(val(schema,"pattern"),s))return false;
    const char *format=val(schema,"format");
    if(eq(format,"date"))return apiDay(s);
    if(eq(format,"date-time"))return apiMoment(s,6,NULL);
    if(eq(format,"email"))return apiPattern("^[^\\s@]+@[^\\s@]+$",s);
    if(eq(format,"uri"))return apiPattern("^[A-Za-z][A-Za-z0-9+.-]*:[^\\s]+$",s);
    if(eq(format,"uuid"))return apiPattern("^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$",s);
    return true;
}

static bool numberCheck(J schema,J data){
    double n=json_object_get_double(data);
    if(!isfinite(n))return false;
    if(get(schema,"minimum")&&n<json_object_get_double(get(schema,"minimum")))return false;
    if(get(schema,"maximum")&&n>json_object_get_double(get(schema,"maximum")))return false;
    if(get(schema,"exclusiveMinimum")&&n<=json_object_get_double(get(schema,"exclusiveMinimum")))return false;
    if(get(schema,"exclusiveMaximum")&&n>=json_object_get_double(get(schema,"exclusiveMaximum")))return false;
    if(get(schema,"multipleOf")){
        double m=json_object_get_double(get(schema,"multipleOf"));
        if(m<=0||fabs(n/m-round(n/m))>1e-10)return false;
    }
    return true;
}

static bool matches(Validator *v,J schema,J data,int depth);
static bool objectCheck(Validator *v,J schema,J data,int depth){
    if(get(schema,"minProperties")&&len(data)<(size_t)num(get(schema,"minProperties")))return false;
    if(get(schema,"maxProperties")&&len(data)>(size_t)num(get(schema,"maxProperties")))return false;
    J required=get(schema,"required"),props=get(schema,"properties"),extra=get(schema,"additionalProperties");
    each(required,i)if(!has(data,str(at(required,i))))return false;
    apiEachObject(data,key,value){
        bool known=has(props,key);
        if(known&&!matches(v,get(props,key),value,depth+1))return false;
        if(get(schema,"propertyNames")&&!matches(v,get(schema,"propertyNames"),txt(key),depth+1))return false;
        J patterns=get(schema,"patternProperties");
        if(patterns){
            apiEachObject(patterns,pattern,test){
                if(!apiPattern(pattern,key))continue;
                known=true;
                if(!matches(v,test,value,depth+1))return false;
            }
        }
        if(!known&&extra&&!matches(v,extra,value,depth+1))return false;
        J deps=get(get(schema,"dependentRequired"),key);
        each(deps,i)if(!has(data,str(at(deps,i))))return false;
    }
    return true;
}

static bool arrayCheck(Validator *v,J schema,J data,int depth){
    if(get(schema,"minItems")&&len(data)<(size_t)num(get(schema,"minItems")))return false;
    if(get(schema,"maxItems")&&len(data)>(size_t)num(get(schema,"maxItems")))return false;
    J items=get(schema,"items"),prefix=get(schema,"prefixItems"),containsRule=get(schema,"contains");
    if(apiArray(items)){prefix=items;items=get(schema,"additionalItems");}
    size_t count=0;
    each(data,i){
        J item=at(data,i),rule=i<len(prefix)?at(prefix,i):items;
        if(rule&&!matches(v,rule,item,depth+1))return false;
        if(containsRule&&matches(v,containsRule,item,depth+1))count++;
        if(yes(get(schema,"uniqueItems")))for(size_t j=0;j<i;j++){
            if(!v->budget||json_object_equal(item,at(data,j)))return false;
            v->budget--;
        }
    }
    if(containsRule&&count<(has(schema,"minContains")?(size_t)num(get(schema,"minContains")):1))return false;
    return !has(schema,"maxContains")||count<=(size_t)num(get(schema,"maxContains"));
}

static bool matches(Validator *v,J schema,J data,int depth){
    if(!v->budget||depth>128)return false;
    v->budget--;
    if(apiBool(schema))return yes(schema);
    if(!apiMap(schema))return false;
    if(has(schema,"$ref")&&!matches(v,apiSchemaRef(v->schema,val(schema,"$ref")),data,depth+1))return false;
    J type=get(schema,"type");
    if(apiArray(type)){
        bool found=false;
        each(type,i)if(hasType(str(at(type,i)),data)){found=true;break;}
        if(!found)return false;
    }else if(type&&!hasType(str(type),data))return false;
    if(has(schema,"const")&&!json_object_equal(data,get(schema,"const")))return false;
    if(has(schema,"enum")){
        J list=get(schema,"enum");
        bool found=false;
        each(list,i)if(json_object_equal(data,at(list,i))){found=true;break;}
        if(!found)return false;
    }
    const char *groups[]={"allOf","anyOf","oneOf"};
    for(int i=0;i<3;i++){
        J list=get(schema,groups[i]);
        if(!list)continue;
        int n=0;
        each(list,j){
            bool ok=matches(v,at(list,j),data,depth+1);
            if(i==0&&!ok)return false;
            if(ok)n++;
            if(i==1&&ok)break;
            if(i==2&&n>1)return false;
        }
        if(!n)return false;
    }
    if(get(schema,"not")&&matches(v,get(schema,"not"),data,depth+1))return false;
    if(get(schema,"if")){
        J rule=get(schema,matches(v,get(schema,"if"),data,depth+1)?"then":"else");
        if(rule&&!matches(v,rule,data,depth+1))return false;
    }
    if(apiMap(data))return objectCheck(v,schema,data,depth);
    if(apiArray(data))return arrayCheck(v,schema,data,depth);
    if(apiString(data))return stringCheck(schema,str(data));
    if(apiInt(data)||json_object_is_type(data,json_type_double))return numberCheck(schema,data);
    return true;
}

bool apiSchemaValidate(J schema,J data){
    Validator validator={schema,1000000};
    return matches(&validator,schema,data,0)&&validator.budget>0;
}
