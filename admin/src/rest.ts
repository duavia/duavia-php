import type {Row} from './api'

export type Transform={
  op:'formula'|'concat'|'currency'|'if'|'date'|'join'|'split'|'mask'|'redact'
  field?:string,separator?:string,expr?:string,from?:string,to?:string,rate?:string,scale?:number
  equals?:string,yes?:string,no?:string,format?:string,keep?:number
}

export type Mapping={
  object_key:string
  direction:'inbound'|'outbound'
  operation:'create'|'update'|'delete'|'export'
  method:'POST'|'PUT'|'PATCH'|'DELETE'
  format:string
  root:string
  path:string
  fields:Record<string,string>
  profile?:Profile
  schema?:string
  transforms?:Record<string,Transform>
  connector?:string
}
export type Profile={label:string,media:string,fields:string[],required:string[],document?:boolean}
export type Connector={label:string,auth:string,fields:string[],operations:Record<string,Pick<Mapping,'method'|'path'>&{required:string[]}>}
export type Catalog={items:Mapping[],objects:{object_key:string,label:string,definition:Row}[],profiles:Record<string,Profile>,
  connectors:Record<string,Connector>}
export const formats:Record<string,string>={json:'JSON',xml:'XML',msgpack:'MessagePack'}
export const xmlName='[A-Za-z_][A-Za-z0-9_\\-]{0,95}'
export const endpoint=(m:Mapping)=>m.direction==='inbound'?'/api/mapped/'+m.object_key+'/'+m.operation:m.path
export function activeProfile(m:Mapping,catalog:Catalog,keys:string[]):Profile|undefined{
  if(m.connector){
    const c=catalog.connectors[m.connector]
    return {label:c.label,media:'application/json',fields:c.fields,required:c.operations[m.operation].required}
  }
  if(m.format==='ngds')return m.profile
  const profile=catalog.profiles[m.format]
  if(profile?.document){
    const inbound=m.direction==='inbound',remove=inbound&&m.operation==='delete'
    const fields=[...(remove?[]:['document']),...(inbound?['documentId']:[])]
    return {...profile,fields,required:fields.filter(k=>k!=='documentId'||m.operation!=='create')}
  }
  return m.format==='ixl'?{...profile,fields:keys}:profile
}

export function validPath(path:string){
  if(!path.startsWith('/')||path.length>1024||/[\\?#\s]/.test(path)||path.includes('//'))return false
  let markers=0
  return path.split('/').every(part=>{
    if(part==='{id}')return ++markers===1
    if(!/^[A-Za-z0-9._~!$&'()*+,=:@-]*$/.test(part.replace(/%[0-9a-f]{2}/gi,'a')))return false
    try{
      const text=decodeURIComponent(part)
      return text!=='.'&&text!=='..'&&!/[\\/{}?#%\x00-\x1f]/.test(text)
    }catch{return false}
  })
}

export function fieldKeys(definition:Row|undefined,m:Mapping,document=false){
  const operations=definition?.operations||{}
  const allowed=(key:string)=>!document||definition?.fields.some((f:Row)=>f.key===key&&f.type==='string'&&!f.mapping)
  if(m.direction==='inbound'){
    const op=operations[m.operation]
    const expected:string[]=m.format==='ixl'?op?.expected||[]:[]
    const required:string[]=[...(op?.required||[]),...expected]
    if(m.operation!=='create'||m.format==='ixl')required.push('id')
    const fields=m.operation==='delete'?[]:(op?.fields||[]).filter(allowed)
    return {keys:[...new Set<string>(['id',...fields,...expected])],required}
  }
  const fields:string[]=operations.read?.fields||[]
  const keys=m.operation==='export'?fields.filter(key=>operations.export?.fields?.includes(key)):fields
  return {keys:keys.filter(allowed),required:[] as string[]}
}

function validKey(name:string,xml:boolean){
  return /^[A-Za-z_][A-Za-z0-9_-]*$/.test(name)&&(!xml||name.length<=96)
}

export function checkFields(m:Mapping,keys:string[],required:string[],profile?:Profile){
  if(m.method==='DELETE')return true
  const paths=Object.values(m.fields)
  if(m.direction==='inbound'&&m.operation==='update'&&paths.length<2)return false
  if(!paths.length||required.some(k=>!Object.hasOwn(m.fields,k)))return false
  if(Object.keys(m.fields).some(k=>!keys.includes(k)))return false
  const all=new Set(paths)
  if(m.format==='ixl'&&m.fields.id!=='id')return false
  if(profile)return all.size===paths.length&&paths.every(path=>profile.fields.includes(path))
  return all.size===paths.length&&paths.every(path=>{
    const parts=path.split('.')
    return path.length<=512&&parts.length<=16&&parts.every((part,i)=>
      validKey(part,m.format==='xml')&&(!i||!all.has(parts.slice(0,i).join('.'))))
  })
}

export function extractFields(source:string,xml:boolean){
  const paths=new Set<string>()
  let root=''
  function visit(value:unknown,keys:string[]){
    const path=keys.join('.')
    if(keys.length>16||path.length>512)throw Error()
    let children:[string,unknown][]
    if(value instanceof Element){
      if(value.namespaceURI)throw Error()
      children=Array.from(value.children,child=>[child.tagName,child] as [string,Element])
      if(new Set(children.map(c=>c[0])).size!==children.length)throw Error()
    }else{
      if(Array.isArray(value)&&value.some(v=>v!==null&&typeof v==='object'))throw Error()
      children=value&&typeof value==='object'&&!Array.isArray(value)?Object.entries(value):[]
    }
    if(!children.length&&path)paths.add(path)
    for(const [key,child] of children){
      if(!validKey(key,xml))throw Error()
      visit(child,[...keys,key])
    }
  }
  if(xml){
    if(/<!DOCTYPE/i.test(source))throw Error()
    const node=new DOMParser().parseFromString(source,'application/xml').documentElement
    root=node.tagName
    if(!validKey(root,true))throw Error()
    visit(node,[])
  }else visit(JSON.parse(source),[])
  if(!paths.size)throw Error()
  return {root,paths:[...paths]}
}
