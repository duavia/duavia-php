import {useEffect,useRef} from 'react'
import {CheckCircle2,LoaderCircle} from 'lucide-react'
import {useAction,useWorkspace} from './controls'
import {useLocale} from './language'
import {formats,Mapping,Profile} from './rest'

type Props={
  m:Mapping
  profiles:Record<string,Profile>
  keys:string[]
  change:(update:Partial<Mapping>)=>void
}

export function RestFormat({m,profiles,keys,change}:Props){
  const {t}=useLocale()
  const {api}=useWorkspace()
  const {busy,alert,execute}=useAction()
  const active=useRef(false)
  useEffect(()=>{active.current=true;return ()=>{active.current=false}},[])
  const profile=m.format==='ngds'?m.profile:profiles[m.format]
  const groups=[
    {label:t('wholeDocument'),items:Object.entries(profiles).filter(([,p])=>p.document)},
    {label:t('industryProfiles'),items:Object.entries(profiles).filter(([id,p])=>!p.document&&!id.startsWith('ins'))},
    {label:'Duavia · Insurance',items:Object.entries(profiles).filter(([id])=>id.startsWith('ins'))
      .sort(([,a],[,b])=>a.label.localeCompare(b.label))}
  ]
  function compatible(p:Profile){
    const paths=new Set(p.fields)
    return Object.fromEntries(Object.entries(m.fields).filter(([k,v])=>keys.includes(k)&&paths.has(v)))
  }
  function selectFormat(format:string){
    const target=profiles[format]
    let fields=format==='ixl'?Object.fromEntries(keys.map(k=>[k,k])):target?compatible(target):m.fields
    if(target?.document){
      fields=m.direction==='inbound'&&m.operation!=='create'?{id:'documentId'}:{}
    }
    change({format,fields,root:'',profile:undefined,schema:undefined})
  }
  function readSchema(file:File){
    change({profile:undefined,schema:undefined})
    execute(async()=>{
      if(!/\.json$/i.test(file.name)||!file.size||file.size>512*1024)throw Error('invalid-ngds-schema')
      let schema:string
      try{
        schema=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())
        JSON.parse(schema)
      }catch{throw Error('invalid-ngds-schema')}
      if(!active.current)return
      const result=await api<Profile>('restProfile',{schema})
      if(active.current)change({profile:result,schema,root:'',fields:compatible(result)})
    })
  }
  return <>
    <label>{t('format')}
      <select required value={m.format} onChange={e=>selectFormat(e.target.value)}>
        {Object.entries(formats).map(([id,name])=><option key={id} value={id}>{t('genericFormat')} · {name}</option>)}
        {groups.map(({label,items})=><optgroup key={label} label={label}>
          {items.map(([id,p])=><option key={id} value={id}>{p.label}</option>)}
        </optgroup>)}
      </select>
      {profile&&<small className="muted">{profile.media}</small>}
    </label>
    {m.format==='ngds'&&<div className="restSchema">
      <label>{profile?t('replaceSchema'):t('selectSchema')} · .json · 512 KiB
        <input type="file" accept=".json,application/json" disabled={busy} onChange={e=>{
          const file=e.target.files?.[0]
          if(file){e.target.value='';readSchema(file)}
        }}/>
      </label>
      <div role="status">{busy?<span className="pair"><LoaderCircle className="spin"/>{t('waiting')}</span>:
        profile&&<span className="pair success"><CheckCircle2/>{profile.label} · {profile.fields.length} {t('fields')}</span>}</div>
      {alert}
    </div>}
  </>
}
