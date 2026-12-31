#pragma once
#include "service.h"

bool apiID(J value,int max);
J apiFields(J def);
J apiOps(J def,const char *op);
J apiDefinition(DB *db,const char *key);
J apiGrantRule(DB *db,const char *scope,const char *conn,const char *key,const char *direction,const char *op);
bool apiEvaluate(J rule,J data);
bool apiMatches(DB *db,const char *scope,const char *conn,const char *key,const char *direction,const char *op,J data);
bool apiOwner(J def,J rule);
J apiGrant(DB *db,const char *scope,const char *conn,const char *key,const char *op);
J apiApplyMasks(J masks,J data);
J apiMasks(DB *db,const char *scope,const char *conn,const char *key);
J apiMask(DB *db,const char *scope,const char *conn,const char *key,J data);
J apiIntersection(J a,J b);
bool apiSubset(J a,J b);
J apiKeys(J value);
J apiWords(const char *text);
J apiRecord(DB *db,const char *scope,const char *key,const char *local,bool lock);
const char *apiLocal(DB *db,const char *scope,const char *conn,const char *key,const char *id,bool lock);
const char *apiExternal(DB *db,const char *scope,const char *conn,const char *key,const char *local,const char *proposed,bool history);
J apiProject(DB *db,const char *scope,const char *conn,J def,const char *local,J data,J fields,bool history);
J apiRead(DB *db,const char *scope,const char *conn,const char *key,J def,J fields,const char *id);
J apiScan(DB *db,const char *scope,const char *conn,const char *key,J def,J fields,J filters,J sort,J cursor,int limit);
J apiFilter(DB *db,const char *scope,const char *conn,J fields,J allowed,J input,int depth);
void apiValidate(J field,J value);
J apiNormalized(J field,J value);
void apiWriteCheck(J def,const char *op,J data,J expected,J fields,J read);
void apiCheck(DB *db,const char *scope,const char *conn,const char *key,const char *op,J data,J expected);
J apiEvent(const char *scope,const char *conn,const char *idem,J event);
#define NETWORK_MARKER "duavia://network"
J networkJob(const char *command,J args);
J apiRequestStatus(const char *scope,const char *conn,const char *id);
J apiReceive(const char *scope,const char *conn,const char *idem,const char *key,const char *op,J external,J data,J expected,J event);
J apiMapping(DB *db,const char *scope,const char *conn,const char *key,const char *direction,const char *op);
J apiUnpack(J row);
J apiEncode(J mapping,J data);
J apiTransform(J mapping,J data,J definition);
J apiTree(J fields);
J apiExtract(J tree,J payload);
void apiValidateMapping(DB *db,J mapping);
J apiProfileCatalog(void);
J apiDescribe(J schema);
J apiMapped(const char *scope,const char *conn,J args);
J apiContract(const char *scope,const char *conn);
J apiMCP(const char *scope,const char *conn,J headers,const char *encoded);
J apiPortal(const char *scope,const char *conn,const char *action,J payload);

#define apiMap(x) json_object_is_type((x),json_type_object)
#define apiArray(x) json_object_is_type((x),json_type_array)
#define apiString(x) json_object_is_type((x),json_type_string)
#define apiInt(x) json_object_is_type((x),json_type_int)
#define apiBool(x) json_object_is_type((x),json_type_boolean)
#define apiEachObject(o,k,v) json_object_object_foreach(apiSafe(o),k,v)
static inline J apiSafe(J value){return apiMap(value)?value:obj();}
#define apiIs(o,k,s) eq(val((o),(k)),(s))
#define apiV(o,k) get((o),(k))

bool apiPattern(const char *pattern,const char *text);
bool apiIn(const char *value,const char *words);
bool apiDay(const char *value);
bool apiMoment(const char *value,int precision,char *out);
J apiDecoded(J value);
size_t apiChars(const char *s);
int apiCompareNumber(const char *a,const char *b);
J apiMerge(J a,J b);
J apiUnion(J a,J b);
J apiSelect(J data,const char *names);
J apiJSON(const void *raw,size_t size);
J apiParse(const char *text);
void apiPutPath(J data,const char *path,J value);
J apiGetPath(J data,const char *path);
J apiDecodeBody(J mapping,J def,const unsigned char *raw,size_t size,const char *media);
const char *apiMedia(const char *format);
J apiWriteBody(J mapping,J projected);
J apiPack(J body);
J apiUnpackBinary(const unsigned char *raw,size_t size);
J apiWriteXML(const char *name,J data);
J apiReadXML(J mapping,J def,const unsigned char *raw,size_t size);
J apiProfileRead(J mapping,const unsigned char *raw,size_t size);
J apiProfileWrite(J mapping,J data);
J apiProfileSchema(J mapping,J paths,J required);
J apiStandard(const char *format,J raw);
bool apiSchemaValidate(J schema,J data);
void apiTransformCheck(J mapping);
J apiSDK(J spec,const char *language);
J apiTools(J spec,bool sandbox);
J apiCursor(const char *scope,const char *conn,J context,J tokenValue);
J apiNext(const char *scope,const char *conn,J context,J value);
J apiObject(J props,J required);
J apiRoute(J spec,const char *verb,const char *path,const char *name,J schema,const char *params);
void apiObjectRoutes(J spec,J def,J grants,J mapped,J destination);
J apiShape(J fields,J names,J required);
J apiRef(const char *name);
J apiEventShape(const char *key,const char *op,J data,J expected);
J apiField(J f,bool nullable);
J apiContent(J schema);
J apiExpected(const char *name,bool needed);
J apiPage(J item);
J apiFilters(J fields,J allowed,const char *schema);
J apiParameter(const char *name);
J apiMappedPayload(J fields,J mapping,J paths,J need,J rule);
void apiMappedHook(J spec,const char *name,J fields,J mapping,J rule);
J apiArrayOf(J items,int max);
J apiDefinitionRef(J spec,const char *name,J schema);
J apiInvoice(const char *format,J values,J raw);
J apiRecordProfile(const char *format,J values,J raw);
const char *apiStandardXML(const char *format,J raw);
void adm_check_connector(J mapping);
const char *apiMath(const char *expr,J data,J keys,int scale);
const char *apiProduct(J value,J rate,int scale);
const char *apiFixed(const char *value,int scale);
J apiInsuranceData(J mapping,J data,bool inbound);
J apiColumns(J schema);
J apiRecordModels(void);
J apiPaymentModels(void);
J apiInsuranceModels(void);
J apiRecordShape(J model,J required);
J apiInvoiceShape(J model);
J apiSchemaRef(J schema,const char *ref);
J simulate(J actor,const char *action,J body);
J apiSimulate(const char *scope,J body);
void adm_valid_rule(J rule,J table,int depth);
struct _xmlDoc;
struct _xmlNode;
struct _xmlDoc *apiXMLDocument(const unsigned char *raw,size_t size);
struct _xmlDoc *apiNewXML(void);
const char *apiXMLString(struct _xmlNode *node,const char *attr);
J apiXMLDump(struct _xmlDoc *doc);
void apiPaymentCheck(J model,J data);
J provider(const char *action,J body);
