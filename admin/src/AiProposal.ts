import type {Row} from './api'
import {proposalDefinition,type Ownership} from './proposal'
import {checkFields,validPath,type Mapping,type Transform} from './rest'

export type IntegrationObject={definition:Row,ownership:Ownership,routes:Mapping[],masks:Row,scenarios:Row[]}
export type Integration={partner:string,access:'own'|'all',objects:IntegrationObject[]}

function check(ok:unknown):asserts ok {
  if(!ok)throw Error('ai-response')
}

function transform(text:string){
  try{return JSON.parse(text)}
  catch{throw Error('invalid-transform')}
}

export function integrationObjects(objects:Row[],partner:string,access:string,tables:Row[],references:Row[],selected:string[]):IntegrationObject[]{
  const keys=new Set(references.map(item=>item.key))
  check(Array.isArray(objects)&&objects.length&&objects.length<=8)
  const allowed=selected.length?tables.filter(table=>selected.includes(table.name)):tables
  if(selected.length)check(objects[0].root===selected[0])
  return objects.map(object=>{
    const definition=proposalDefinition({...object,partner},allowed,[])
    const {ownership,read,scenarios}=object
    const {key,fields}=definition
    const masks=Object.fromEntries(object.masks.map((field:Row)=>[field.key,transform(field.transform)]))
    check(Object.keys(masks).length===object.masks.length)
    if(keys.has(key))throw Error('aiDuplicate')
    keys.add(key)
    if(ownership.mode!==access)throw Error('partner-owner')
    const available=fields.filter((f:Row)=>!f.internal).map((f:Row)=>f.key)
    check(read.every((k:string)=>available.includes(k))&&(!read.length||read.includes('id')))
    const operations:Row=read.length?{read:{fields:read}}:{}
    const pairs=new Set()
    const routes=object.routes.map((rule:Row)=>{
      const {direction,operation,method,path,required,expected}=rule
      const inbound=direction==='inbound'
      const pair=direction+'.'+operation
      check(!pairs.has(pair))
      pairs.add(pair)
      const paths=Object.fromEntries<string>(rule.fields.map((field:Row)=>[field.key,field.path]))
      const transforms=Object.fromEntries<Transform>(rule.fields.filter((field:Row)=>field.transform)
        .map((field:Row)=>[field.key,transform(field.transform)]))
      const mapping:Mapping={object_key:key,direction,operation,method,path,format:'json',root:'',fields:paths,transforms}
      const mapped=Object.keys(paths)
      check(mapped.length===rule.fields.length&&mapped.every(k=>available.includes(k)))
      if(inbound){
        const writes=mapped.filter(k=>k!=='id')
        check(method==='POST'&&!path&&(operation==='create'||mapped.includes('id')))
        check((operation!=='delete'||!writes.length)&&(operation!=='create'||access!=='own'))
        check(required.every((k:string)=>writes.includes(k))&&expected.every((k:string)=>read.includes(k)))
        for(const k of writes){
          const field=fields.find((f:Row)=>f.key===k)
          check(field.source.split('.')[0]===definition.root)
          field.target=field.source
          field.readOnly=false
        }
        operations[operation]={fields:writes,required,expected}
      }else{
        check(read.includes('id')&&mapped.every(k=>read.includes(k))&&validPath(path)&&!expected.length&&!required.length)
        check(method!=='DELETE'||operation==='delete'&&path.includes('{id}')&&!mapped.length)
      }
      check(checkFields(mapping,available,required))
      return mapping
    })
    check(Object.keys(operations).length&&scenarios.length&&scenarios.length<=32)
    definition.operations=operations
    definition.writesConfirmed=Object.keys(operations).some(op=>op!=='read')
    return {definition,ownership,routes,masks,scenarios}
  })
}
