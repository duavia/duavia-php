#include "api.h"

J apiRef(const char *name){return O("$ref",txt(fmt("#/components/schemas/%s",name)));}
J apiParameter(const char *name){return O("$ref",txt(fmt("#/components/parameters/%s",name)));}
J apiDefinitionRef(J spec,const char *name,J schema){
    put(get(get(spec,"components"),"schemas"),name,schema);
    return apiRef(name);
}

J apiObject(J props,J required){
    J result=O("type",txt("object"),"properties",props,"additionalProperties",boolean(false));
    if(len(required))put(result,"required",apiUnion(NULL,required));
    return result;
}

J apiArrayOf(J items,int max){
    J result=O("type",txt("array"),"items",items);
    if(max>0){put(result,"minItems",integer(1));put(result,"maxItems",integer(max));}
    return result;
}

J apiPage(J item){
    return apiObject(O("items",apiArrayOf(item,0),"next_cursor",O("type",apiWords("string null"))),apiWords("items next_cursor"));
}

J apiField(J f,bool nullable){
    const char *type=val(f,"type");
    J base=txt(apiIn(type,"integer boolean")?type:"string");
    J result=O("type",nullable&&yes(get(f,"nullable"))?A(base,txt("null")):base);
    if(get(f,"mapping")){
        put(result,"minLength",integer(1));put(result,"maxLength",integer(160));
    }else if(eq(type,"string")&&get(f,"length"))put(result,"maxLength",get(f,"length"));
    else if(apiIn(type,"date datetime"))put(result,"format",txt(eq(type,"date")?"date":"date-time"));
    else if(eq(type,"decimal")){
        int precision=has(f,"precision")?(int)num(get(f,"precision")):65;
        int scale=(int)num(get(f,"scale"));
        const char *suffix="(\\.[0-9]+)?";
        if(has(f,"scale")){
            put(result,"x-scale",integer(scale));
            suffix=scale?fmt("\\.[0-9]{%d}",scale):"";
        }
        put(result,"x-precision",integer(precision));
        put(result,"pattern",txt(fmt("^-?[0-9]{1,%d}%s$",precision>scale?precision-scale:1,suffix)));
    }
    return result;
}

J apiShape(J columns,J names,J required){
    J props=obj();
    each(names,i){
        const char *key=str(at(names,i));
        put(props,key,apiField(get(columns,key),true));
    }
    return apiObject(props,required);
}

J apiEventShape(const char *key,const char *op,J data,J expected){
    J props=O("object_key",O("const",txt(key)),"operation",O("const",txt(op)),"data",data);
    J ids=apiWords("event_id root_event_id correlation_id delivery_id");
    each(ids,i)put(props,str(at(ids,i)),apiRef("Identifier"));
    if(eq(op,"export"))put(props,"batch_id",apiRef("Identifier"));
    J required=apiKeys(props);
    if(expected){
        put(props,"expected",expected);
        if(get(expected,"required"))push(required,txt("expected"));
    }
    return apiObject(props,required);
}

J apiFilters(J columns,J allowed,const char *schema){
    J branches=arr(),groups=apiWords("and or");
    each(groups,g){
        J group=at(groups,g);
        push(branches,apiObject(O(str(group),apiArrayOf(apiRef(schema),32)),A(group)));
    }
    each(allowed,i){
        J name=at(allowed,i),f=get(columns,str(name));
        J ops=apiWords(apiIn(val(f,"type"),"integer decimal date datetime")?"eq lt lte gt gte":"eq");
        J operand=apiField(f,false);
        J operators=A(O("enum",ops),O("const",txt("in")),O("const",txt("isNull")));
        J values=A(operand,apiArrayOf(operand,200),O("type",txt("boolean")));
        each(operators,j){
            J rule=O("field",O("const",name),"op",at(operators,j),"value",at(values,j));
            push(branches,apiObject(rule,apiWords(j==2?"field op":"field op value")));
        }
    }
    return O("oneOf",branches);
}

J apiContent(J schema){return O("application/json",O("schema",schema));}
J apiExpected(const char *name,bool needed){
    J schema=O("type",txt("string"),"contentEncoding",txt("base64url"),"contentMediaType",txt("application/json"),
        "contentSchema",apiRef(fmt("%s.Expected",name)));
    return O("name",txt("IXL-Expected"),"in",txt("header"),"required",boolean(needed),"schema",schema);
}
