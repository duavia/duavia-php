import type {Row} from './api'

export function keyIndexes(table:Row){
  return table.indexes.filter((index:Row)=>index.unique&&!index.partial&&index.columns.length&&
    index.columns.every((key:string)=>table.columns.some((column:Row)=>column.name===key&&!column.nullable)))
}

export function identityField(key:string,root:string,columns:string[],tenant=''){
  return {key:'id',type:'string',mapping:key,readOnly:true,nullable:false,source:root+'.'+columns.find(k=>k!==tenant)}
}

export function columnType(column:Row){
  if(column.sqlType==='bit(1)')return 'boolean'
  if(['int','bigint','smallint','mediumint','tinyint'].includes(column.type))return 'integer'
  if(column.type==='timestamp')return 'datetime'
  if(['decimal','date','datetime'].includes(column.type))return column.type
  if(['char','varchar','tinytext','text','mediumtext','longtext'].includes(column.type))return 'string'
}

export function describeField(column:Row,source:string,key:string,optional:boolean,mapping?:string){
  const type=mapping?'string':columnType(column)??'string'
  return {source,type,key:key||column.name,nullable:column.nullable||optional,target:undefined,mapping,
    length:column.length||undefined,precision:column.precision||undefined,scale:column.scale??undefined}
}
