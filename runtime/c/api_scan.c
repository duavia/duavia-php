#include "api.h"

J apiFilter(DB *db,const char *scope,const char *conn,J fieldsByKey,J allowed,J input,int depth){
    require(depth<=8&&apiMap(input),"filter-invalid");
    if(has(input,"and")||has(input,"or")){
        const char *group=has(input,"and")?"and":"or";
        J children=get(input,group),sub=arr();
        require(len(input)==1&&apiArray(children)&&len(children)>=1&&len(children)<=32,"filter-invalid");
        each(children,i)push(sub,apiFilter(db,scope,conn,fieldsByKey,allowed,at(children,i),depth+1));
        return O(group,sub);
    }
    const char *name=val(input,"field"),*op=val(input,"op");
    J field=get(fieldsByKey,name),value=get(input,"value");
    if(!field||!contains(allowed,name)||!apiSubset(apiKeys(input),apiWords("field op value")))fail(403,"filter-denied");
    if(eq(op,"isNull")){
        require(!has(input,"value")||apiBool(value),"null-filter");
        return input;
    }
    if(apiIn(op,"lt lte gt gte"))require(apiIn(val(field,"type"),"integer decimal date datetime"),"invalid-comparison");
    else require(apiIn(op,"eq in"),"invalid-comparison");
    bool many=eq(op,"in");
    if(!many&&!value)fail(422,"missing-filter-value");
    J list=many?value:A(value),items=arr();
    require(apiArray(list)&&len(list)>0&&len(list)<=200,"invalid-membership");
    each(list,i){
        J item=at(list,i);
        require(item!=NULL,"missing-filter-value");
        apiValidate(field,item);
        if(get(field,"mapping"))item=txt(apiLocal(db,scope,conn,val(field,"mapping"),str(item),false));
        else item=apiNormalized(field,item);
        push(items,item);
    }
    return O("field",txt(name),"op",txt(op),"value",many?items:at(items,0));
}

static int orderCompare(J order,J a,J b){
    each(order,i){
        J term=at(order,i),left=at(a,i),right=at(b,i);
        int diff=0;
        if(!left||!right)diff=left?1:right?-1:0;
        else if(yes(get(term,"numeric")))diff=apiCompareNumber(str(left),str(right));
        else diff=strcmp(str(left),str(right));
        if(diff)return yes(get(term,"desc"))?-diff:diff;
    }
    return 0;
}

static void orderedInsert(J page,J item,J order,size_t max){
    size_t left=0,right=len(page);
    while(left<right){
        size_t mid=(left+right)/2;
        if(orderCompare(order,get(at(page,mid),"sort"),get(item,"sort"))<0)left=mid+1;
        else right=mid;
    }
    if(left>=max)return;
    size_t n=len(page);
    if(n==max)n--;
    for(size_t i=n;i>left;i--)json_object_array_put_idx(page,i,json_object_get(at(page,i-1)));
    json_object_array_put_idx(page,left,json_object_get(item));
}

static J windowRows(DB *db,const char *scope,const char *key,J order,J query,J rule,J cursor,size_t max){
    if(!valid_key(key))fail(404,"not-found");
    bool external=get(config,"source")!=NULL;
    const char *column=external?"local_key":"_key";
    const char *select=external?"SELECT local_key AS _key,data AS _data FROM ixl_source_rows WHERE scope_id=? AND object_key=?":
        fmt("SELECT _key,_data FROM %s WHERE _scope=?",quote(db,fmt("ixl_src_%s",key)));
    const char *first=fmt("%s ORDER BY %s LIMIT 256",select,column);
    const char *next=fmt("%s AND %s>? ORDER BY %s LIMIT 256",select,column,column);
    J page=arr(),marker=arr();
    if(cursor&&len(order)==1)push(marker,at(cursor,0));
    for(;;){
        void *point=mark();
        J args=A(txt(scope));
        if(external)push(args,txt(key));
        if(len(marker))push(args,at(marker,0));
        J batch=query_args(db,len(marker)?next:first,args);
        each(batch,i){
            J row=at(batch,i),data=apiDecoded(get(row,"_data")),local=get(row,"_key");
            if(!apiMap(data)||!eq(val(data,"id"),str(local)))fail(503,"invalid-record");
            if((rule&&!apiEvaluate(rule,data))||(query&&!apiEvaluate(query,data)))continue;
            J values=arr();
            each(order,j)push(values,j+1==len(order)?local:get(data,val(at(order,j),"field")));
            if(cursor&&orderCompare(order,values,cursor)<=0)continue;
            J item=O("data",data,"local",local,"sort",values);
            if(len(order)==1){push(page,item);if(len(page)>=max)break;}
            else orderedInsert(page,item,order,max);
        }
        bool done=len(batch)<256||(len(order)==1&&len(page)>=max);
        if(!done)json_object_array_put_idx(marker,0,json_object_get(get(at(batch,len(batch)-1),"_key")));
        release(point);
        if(done)break;
    }
    return page;
}

J apiScan(DB *db,const char *scope,const char *conn,const char *key,J def,J allowed,J filters,J sort,J cursor,int limit){
    require(limit>0&&limit<=200,"invalid-limit");
    J columns=apiFields(def),read=apiOps(def,"read"),grant=apiGrantRule(db,scope,conn,key,"inbound","read");
    J masks=get(grant,"masks"),rule=get(grant,"record_filter");
    if(!grant||!apiOwner(def,rule))fail(403,"denied");
    J usable=arr();
    each(allowed,i)if(!has(masks,str(at(allowed,i))))push(usable,at(allowed,i));
    J query=filters?apiFilter(db,scope,conn,columns,apiIntersection(usable,get(read,"filters")),filters,0):NULL;
    if(sort)require(apiArray(sort)&&len(sort)>0&&len(sort)<=8,"invalid-sort");
    J order=arr(),sortable=apiIntersection(usable,get(read,"sort"));
    each(sort,i){
        J term=at(sort,i),keyName=get(term,"field");
        if(!contains(sortable,str(keyName))||!apiSubset(apiKeys(term),apiWords("field desc")))fail(403,"sort-denied");
        if(has(term,"desc"))require(apiBool(get(term,"desc")),"invalid-sort");
        bool numeric=apiIn(val(get(columns,str(keyName)),"type"),"integer decimal");
        push(order,O("field",keyName,"desc",get(term,"desc"),"numeric",boolean(numeric)));
    }
    push(order,O("field",txt("id")));
    require(!cursor||(apiArray(cursor)&&len(cursor)==len(order)),"invalid-cursor");
    J page=windowRows(db,scope,key,order,query,rule,cursor,(size_t)limit+1),items=arr();
    each(page,i){
        if(i>=(size_t)limit)break;
        J row=at(page,i);
        push(items,apiProject(db,scope,conn,def,val(row,"local"),get(row,"data"),allowed,false));
    }
    return O("items",items,"next",len(page)>(size_t)limit?get(at(page,limit-1),"sort"):NULL);
}
