import {useState} from 'react'
import {ArrowDownLeft,ArrowUpRight,ArrowRight,Check,Plus,Trash2} from 'lucide-react'
import {Dialog,Select} from './controls'
import {Board} from './Drag'
import {useLocale} from './language'
import {Contract,Entity,Field,Mapping} from './networkModel'

export function ContractView({value,title}:{value:Contract,title?:string}){
  const {t}=useLocale()
  const objects=value?.objects||[]
  return <section className="dn-contract">
    <h3>{title||value?.name||t('dn.contract')} · {objects.length}</h3>
    {!objects.length&&<p className="muted">{t('dn.emptyContract')}</p>}
    {objects.map(item=><details key={item.key}>
      <summary>{item.key} · {item.fields?.length||0} {t('fields')}</summary>
      {(['inbound','outbound'] as const).map(direction=>{
        const grants=Object.entries(item[direction]||{})
        const Icon=direction==='inbound'?ArrowDownLeft:ArrowUpRight
        if(!grants.length)return null
        return <div key={direction}>
          <b className="pair"><Icon size={16}/>{t(direction)}</b>
          {grants.map(([operation,fields])=><div key={operation} className="dn-grant">
            <span>{t(operation)}</span>
            <span>{fields?.map(key=>{
              const field=item.fields?.find(f=>f.key===key)
              return <code key={key}>{key}{field&&<small> {t(field.type)}</small>}</code>
            })}</span>
          </div>)}
        </div>
      })}
    </details>)}
  </section>
}

export function receives(entity:Entity,source:Entity){
  return Object.entries(source.outbound||{}).some(([key,fields])=>fields?.includes('id')&&Object.hasOwn(entity.inbound||{},key))
}

type Props={
  source:Entity,targets:Entity[],mapping?:Mapping,save:(map?:Mapping)=>void,close:()=>void
}

export function FieldMapping({source,targets,mapping,close,save}:Props){
  const {t}=useLocale()
  const match=targets.find(t=>t.key===source.key)
  const [key,set]=useState(mapping?.target??match?.key??(targets.length===1?targets[0].key:''))
  const target=targets.find(t=>t.key===key)
  const [pairs,update]=useState<Record<string,string>>(mapping?.fields||{})
  const ops=Object.keys(source.outbound||{}).filter(op=>target&&Object.hasOwn(target.inbound,op))
  const pool=(source.fields||[]).filter(f=>f.key!=='id'&&ops.some(op=>source.outbound[op]?.includes(f.key)))
  const fields=(target?.fields||[]).filter(f=>f.key!=='id'&&ops.some(op=>target?.inbound[op]?.includes(f.key)))
  const entries=Object.entries(pairs).filter(([from,to])=>from!=='id'&&to!=='id')
  const assigned=Object.fromEntries(entries.map(([from,to])=>[to,from]))
  const options=(field:Field)=>pool.filter(src=>src.type===field.type&&ops.some(op=>
    source.outbound[op]?.includes(src.key)&&target?.inbound[op]?.includes(field.key)))
  function assign(from:string,to:string){
    const field=fields.find(f=>f.key===to)
    if(from&&(!field||!options(field).some(f=>f.key===from)))return
    const next=Object.fromEntries(entries.filter(([k,v])=>k!==from&&v!==to))
    update(from?{...next,[from]:to}:next)
  }
  return <Dialog doc="networkReview" wide title={t('dn.mapping')+' · '+source.key} close={close}>
    <form className="form dn" onSubmit={event=>{
      event.preventDefault()
      if(target)save({source:source.key,target:key,fields:{...Object.fromEntries(entries),id:'id'}})
    }}>
      <div className="dn-path"><strong>{source.key}</strong><ArrowRight/>
        <Select name={t('dn.localObject')} value={key} values={targets.map(c=>c.key)} change={v=>{set(v);update({})}}/>
      </div>
      {target&&<div className="dn-key"><Check size={16}/> <code>id → id</code></div>}
      {target&&!!fields.length&&<Board key={key} from={t('dn.remoteFields')} to={t('dn.localFields')}
        choices={pool.filter(f=>!entries.some(([k])=>f.key===k)).map(f=>f.key)}
        zones={fields.map(f=>f.key)} send={assign}
        label={k=>k+' · '+t(pool.find(f=>f.key===k)!.type)}
        targetField={(zone,drop,picked)=>{
          const field=fields.find(f=>f.key===zone)!
          const value=Object.hasOwn(assigned,zone)?assigned[zone]:''
          const choices=options(field)
          const title=zone+' · '+t(field.type)
          if(picked)return <button type="button" className="drop" disabled={!choices.some(f=>f.key===picked)}
            onClick={drop}><Plus/>{title}</button>
          return <label>{title}<select value={value} onChange={e=>assign(e.target.value,zone)}>
            <option value="">·</option>
            {choices.map(f=><option key={f.key}>{f.key}</option>)}
          </select></label>
        }}/>}
      <div className="actions">
        {mapping&&<button type="button" onClick={()=>save()}><Trash2/>{t('remove')}</button>}
        <button className="primary" disabled={!target}><Check/>{t('confirm')}</button>
      </div>
    </form>
  </Dialog>
}
