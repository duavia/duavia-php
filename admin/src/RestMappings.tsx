import {useState} from 'react'
import {ArrowDownLeft,ArrowUpRight,ArrowLeft,ArrowRight,ChevronRight,KeyRound,Plus,Trash2} from 'lucide-react'
import {Row} from './api'
import {Dialog,Save,Select,useAction,useLoad,useWorkspace} from './controls'
import {useLocale} from './language'
import {Catalog,Mapping,activeProfile,checkFields,endpoint,fieldKeys,formats,validPath} from './rest'
import {RestFields} from './RestFields'
import {RestFormat} from './RestFormat'
import {RestMarketplace} from './RestMarketplace'
import {connectorDoc} from './Documentation'
import {RestTransforms} from './RestTransforms'
import './rest.css'

type Props={connection:Row,close:()=>void}
const empty:Mapping={object_key:'',direction:'inbound',operation:'create',method:'POST',path:'',format:'json',root:'',fields:{}}

export function RestMappings({connection,close}:Props){
  const {t}=useLocale()
  const {open}=useWorkspace()
  const connection_id=connection.connection_id
  const {data,state,refresh}=useLoad<Catalog>('restMappings',{connection_id})
  const [selected,edit]=useState<Mapping|null>()
  if(data&&selected!==undefined)return <RestEditor connection={connection} catalog={data} original={selected}
    close={()=>edit(undefined)} saved={()=>{edit(undefined);refresh()}}/>
  return <Dialog doc="rest" wide title={'REST API · '+connection.connection_key} close={close}>
    {state||data&&<div className="form">
      {data.items.map((item,i)=>{
        const Action=item.direction==='inbound'?ArrowDownLeft:ArrowUpRight
        return <button className="restRule" key={i} onClick={()=>edit(item)}>
          <Action/><span>{item.object_key} · {t(item.operation)}
            <small>{t(item.direction)}{item.method!=='DELETE'&&' · '+(item.connector?data.connectors[item.connector].label:
              item.profile?.label||data.profiles[item.format]?.label||formats[item.format])}</small>
          </span><code>{item.method} {endpoint(item)}</code><ChevronRight/>
        </button>
      })}
      {!data.items.length&&<p className="quiet">{t(data.objects.length?'noMapping':'noObject')}</p>}
      <div className="actions">
        <button onClick={()=>open('credentials',{connection_id})}><KeyRound/>{t('credentials')}</button>
        {!!data.objects.length&&<button className="primary" onClick={()=>edit(null)}><Plus/>{t('addMapping')}</button>}
      </div>
    </div>}
  </Dialog>
}

type EditProps=Props&{catalog:Catalog,original:Mapping|null,saved:()=>void}
function RestEditor({connection,catalog,original,close,saved}:EditProps){
  const {t}=useLocale()
  const {api}=useWorkspace()
  const {busy,alert,execute}=useAction()
  const [page,go]=useState('route')
  const [m,change]=useState<Mapping>(original||empty)
  const [sources,load]=useState<string[]>([])
  const [submitted,mark]=useState(false)
  const patch=(update:Partial<Mapping>)=>change(prev=>{
    const next={...prev,...update}
    if(next.format!=='json'||next.method==='DELETE')delete next.transforms
    else if(next.transforms)next.transforms=Object.fromEntries(Object.entries(next.transforms).filter(([k])=>Object.hasOwn(next.fields,k)))
    return next
  })
  const dest=connection.destination
  const available=!!dest&&dest.startsWith('https://')&&!/[?#]/.test(dest)
    &&(connection.channel==='https'||['aws','cloudflare'].includes(connection.channel)&&!!connection.queue_url)
  const inbound=m.direction==='inbound',noBody=m.method==='DELETE'
  const directions=available||!inbound?['inbound','outbound']:['inbound']
  const fields=page==='fields'
  const current=catalog.objects.find(o=>o.object_key===m.object_key)
  const ops=current?.definition.operations
  const {keys,required}=fieldKeys(current?.definition,m,catalog.profiles[m.format]?.document)
  const profile=activeProfile(m,catalog,keys)
  const mandatory=profile&&(!inbound||m.format==='ixl'||profile.document)&&!noBody?profile.required:[]
  const assigned=new Set(keys.map(key=>m.fields[key]))
  const missing=mandatory.filter(name=>!assigned.has(name))
  const choices=(object:string,direction:string)=>{
    const op=catalog.objects.find(o=>o.object_key===object)?.definition.operations
    return ['create','update','delete','export'].filter(k=>{
      if(direction==='inbound'&&(k==='export'||!op?.[k]))return false
      if(direction==='outbound'&&(!op?.read||k==='export'&&!op.export))return false
      return !!original||!catalog.items.some(i=>i.object_key===object&&i.direction===direction&&i.operation===k)
    })
  }
  const options=choices(m.object_key,m.direction)
  const objects=catalog.objects.filter(o=>choices(o.object_key,m.direction).length>0)
  const select=(object_key:string,direction:Mapping['direction'],operation?:Mapping['operation'])=>{
    const candidates=choices(object_key,direction)
    const next=operation||((candidates[0]||'create') as Mapping['operation'])
    change({...empty,object_key,direction,operation:next})
    load([])
  }
  const routeValid=!!ops&&options.includes(m.operation)&&(inbound||available&&validPath(m.path)
    &&dest.replace(/\/$/,'').length+m.path.length<=2048&&(!noBody||m.path.split('/').includes('{id}')))
  const valid=routeValid&&(noBody||m.format!=='ngds'||!!(m.schema&&profile))
  const save=(remove=false)=>execute(async()=>{
    if(!remove&&missing.length){mark(true);return}
    if(!remove&&(!valid||!checkFields(m,keys,required,profile)))throw Error('invalid-fields')
    const {object_key,direction,operation,method,path,format,root,fields,schema,connector,transforms}=remove?original!:m
    await api('restMapping',{connection_id:connection.connection_id,object_key,direction,operation,method,
      path:direction==='inbound'?'':path,format:method==='DELETE'?'json':format,
      ...(format==='ngds'&&method!=='DELETE'&&!remove?{schema}:{}),
      ...(!remove&&connector?{connector}:{}),...(!remove&&transforms&&Object.keys(transforms).length?{transforms}:{}),
      root:method!=='DELETE'&&format==='xml'?root:'',fields:method==='DELETE'?{}:fields,...(remove?{remove:true}:{})})
    saved()
  })
  const cancel=()=>{if(!busy)close()}
  if(page==='transforms')return <RestTransforms m={m} close={()=>go('fields')}
    save={transforms=>{patch({transforms});go('fields')}}/>
  if(page==='remove'&&original)return <Dialog doc="rest" title={t('removeMapping')} close={()=>go('route')}>
    <form className="form" onSubmit={e=>{e.preventDefault();save(true)}}>
      <strong>{original.object_key} · {t(original.direction)} · {t(original.operation)}</strong>
      <code className="restUrl">{original.method} {endpoint(original)}</code>
      {alert}<Save busy={busy} label="confirm"/>
    </form>
  </Dialog>
  const doc=m.connector?connectorDoc(m.connector):!noBody&&!formats[m.format]?'restProfiles':
    !fields?'rest':inbound?'restInbound':'restOutbound'
  return <Dialog doc={doc}
    key={page} wide title={'REST API · '+(fields?t('fields'):connection.connection_key)} close={cancel}>
    <form className="form" onSubmit={e=>{
      e.preventDefault()
      if(!valid||busy)return
      if(fields||noBody)save()
      else {mark(false);go('fields')}
    }}>
      {!fields?<><div className="grid3">
        <Select name={t('direction')} value={m.direction} disabled={!!original} values={directions.map(d=>[d,t(d)])}
          change={v=>select('',v as Mapping['direction'])}/>
        <Select name={t('object_key')} value={m.object_key} disabled={!!original}
          values={objects.map(o=>[o.object_key,o.label||o.object_key])}
          change={v=>select(v,m.direction)}/>
        <Select name={t('operation')} value={m.operation} values={options.map(k=>[k,t(k)])} disabled={!!original||!current}
          change={v=>select(m.object_key,m.direction,v as Mapping['operation'])}/>
      </div>
      {!inbound&&!available?<p role="alert">{t('invalid-endpoint')}</p>:!objects.length&&<p className="quiet">{t('noOperation')}</p>}
      {current&&(inbound||available)&&<>
        {!inbound&&<RestMarketplace m={m} keys={keys} catalog={catalog} change={update=>{patch(update);load([])}}/>}
        {!inbound&&!m.connector&&<div className="restPath">
          <Select name={t('method')} value={m.method} values={m.operation==='delete'?['POST','DELETE']:['POST','PUT','PATCH']}
            change={v=>patch({method:v as Mapping['method']})}/>
          <label>{t('restPath')}<input required maxLength={1024} autoComplete="off" spellCheck={false} value={m.path}
            onChange={e=>patch({path:e.target.value})}/></label>
          <button type="button" disabled={m.path.includes('{id}')} onClick={()=>patch({path:m.path.replace(/\/$/,'')+'/{id}'})}>
            <Plus/>{'{id}'}</button>
        </div>}
        <div className="restEndpoint">
          <code>{m.method} {inbound?endpoint(m):dest.replace(/\/$/,'')+m.path}</code>
          <small>{m.connector?catalog.connectors[m.connector].auth:'Bearer'}{inbound&&' · Idempotency-Key'}{inbound&&m.format!=='ixl'&&' · IXL-Expected ('+t('optional')+')'}</small>
        </div>
        {!inbound&&m.path&&!routeValid&&<p role="alert">{t(noBody?'deletePath':'invalid-path')}</p>}
        {!noBody&&!m.connector&&<RestFormat key={[m.object_key,m.direction,m.operation,m.format].join('.')}
          m={m} profiles={catalog.profiles} definition={current.definition}
          change={update=>{patch(update);load([])}}/>}
      </>}
      </>:<RestFields m={m} patch={patch} keys={keys} required={required} sources={sources} load={load}
        profile={profile} mandatory={mandatory} assigned={assigned} transform={()=>go('transforms')}/>}
      {alert}
      <div className="actions">
        {fields&&submitted&&missing.length>0&&<p className="missingProfile" role="alert">
          <strong>{t('missingProfile')}</strong> · {missing.join(', ')}
        </p>}
        {!fields&&original&&<button className="plain" type="button" disabled={busy} onClick={()=>go('remove')}><Trash2/>{t('remove')}</button>}
        <button type="button" disabled={busy} onClick={()=>fields?go('route'):cancel()}><ArrowLeft/>{t('back')}</button>
        <button className="primary" disabled={!valid||busy}>{t(busy?'waiting':fields||noBody?'save':'next')}<ArrowRight/></button>
      </div>
    </form>
  </Dialog>
}
