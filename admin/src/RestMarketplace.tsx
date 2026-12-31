import {Select} from './controls'
import {useLocale} from './language'
import type {Catalog,Mapping} from './rest'

export function RestMarketplace({m,keys,catalog,change}:{
  m:Mapping,keys:string[],catalog:Catalog,change:(input:Partial<Mapping>)=>void
}){
  const {t}=useLocale()
  const available=Object.entries(catalog.connectors).filter(([,c])=>c.operations[m.operation])
  if(!available.length)return null
  function choose(id:string){
    const connector=catalog.connectors[id]
    const next:Partial<Mapping>={connector:id||undefined,fields:{},transforms:undefined,format:'json',
      root:'',path:'',method:'POST',schema:undefined,profile:undefined}
    if(connector){
      const {method,path}=connector.operations[m.operation]
      const normalized=(key:string)=>key.replace(/_/g,'').toLowerCase()
      const fields:Record<string,string>={}
      const mapped=new Set<string>()
      for(const field of keys){
        const path=connector.fields.find(p=>normalized(p.split('.').at(-1)!)===normalized(field))
        if(path&&!mapped.has(path)){fields[field]=path;mapped.add(path)}
      }
      Object.assign(next,{method,path,fields})
    }
    change(next)
  }
  return <Select name={t('marketplace')} optional value={m.connector}
    values={available.map(([key,spec])=>[key,spec.label])} change={choose}/>
}
