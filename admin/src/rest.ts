import type {Row} from './api'

export type Mapping={
  object_key:string
  direction:'inbound'|'outbound'
  operation:'create'|'update'|'delete'|'export'
  method:'POST'|'PUT'|'PATCH'|'DELETE'
  format:'json'|'xml'|'msgpack'
  root:string
  path:string
  fields:Record<string,string>
}
export type Catalog={items:Mapping[],objects:{object_key:string,label:string,definition:Row}[]}
export const formats={json:'JSON',xml:'XML',msgpack:'MessagePack'}
export const xmlName='[A-Za-z_][A-Za-z0-9_\\-]{0,95}'
export const endpoint=(m:Mapping)=>m.direction==='inbound'?'/api/mapped/'+m.object_key+'/'+m.operation:m.path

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

export function fieldKeys(definition:Row|undefined,m:Mapping){
  const operations=definition?.operations||{}
  if(m.direction==='inbound'){
    const op=operations[m.operation]
    const required:string[]=[...(op?.required||[])]
    if(m.operation!=='create')required.push('id')
    return {keys:[...new Set<string>(['id',...(m.operation==='delete'?[]:op?.fields||[])])],required}
  }
  const fields:string[]=operations.read?.fields||[]
  const keys=m.operation==='export'?fields.filter(key=>operations.export?.fields?.includes(key)):fields
  return {keys,required:[] as string[]}
}

function validKey(name:string,xml:boolean){
  return /^[A-Za-z_][A-Za-z0-9_-]*$/.test(name)&&(!xml||name.length<=96)
}

export function checkFields(m:Mapping,keys:string[],required:string[]){
  if(m.method==='DELETE')return true
  const paths=Object.values(m.fields)
  if(m.direction==='inbound'&&m.operation==='update'&&paths.length<2)return false
  if(!paths.length||required.some(k=>!Object.hasOwn(m.fields,k)))return false
  if(Object.keys(m.fields).some(k=>!keys.includes(k)))return false
  const all=new Set(paths)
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
      if(Array.isArray(value))throw Error()
      children=value&&typeof value==='object'?Object.entries(value):[]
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
