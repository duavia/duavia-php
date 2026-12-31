import {useEffect,useState} from 'react'
import {Database,RefreshCw,SlidersHorizontal} from 'lucide-react'
import {Badge,CheckBox,Dialog,Header,Save,useAction,useWorkspace} from './controls'
import {useLocale} from './language'
import {Row} from './api'
import {cdcLabel} from './nativeCdcLabels'
import {sourceDoc} from './Documentation'

const sources:Record<string,string>={
  postgresql:'PostgreSQL · pgoutput',sqlserver:'SQL Server · CDC',oracle:'Oracle · Flashback Versions'
}

function Setup({data,close,saved}:{data:Row,close:()=>void,saved:()=>void}){
  const {lang}=useLocale()
  const {api}=useWorkspace()
  const {alert,busy,execute}=useAction()
  const [enabled,toggle]=useState(Boolean(data.enabled))
  const [slot,setSlot]=useState<string>(data.slot??'')
  const [publication,setPublication]=useState<string>(data.publication??'')
  const postgres=data.driver==='postgresql'
  return <Dialog doc={sourceDoc(data.driver)} title={cdcLabel(lang,'setup')} close={()=>{if(!busy)close()}}>
    <form className="form" onSubmit={event=>{
      event.preventDefault()
      execute(async()=>{
        await api('nativeCdcSave',{enabled,configuration_id:data.configuration_id,slot,publication})
        saved()
      })
    }}>
      <div className="pair"><Database/>{sources[data.driver]}</div>
      <CheckBox name={cdcLabel(lang,'enabled')} value={enabled} onChange={toggle} disabled={busy}/>
      {enabled&&postgres&&<>
        <label>{cdcLabel(lang,'slot')}<input required maxLength={63} pattern="[a-z_][a-z0-9_]*"
          value={slot} onChange={e=>setSlot(e.target.value)}/></label>
        <label>{cdcLabel(lang,'publication')}<input required maxLength={63} pattern="[a-z_][a-z0-9_]*"
          value={publication} onChange={e=>setPublication(e.target.value)}/></label>
      </>}
      {enabled&&!postgres&&<span className="muted">{cdcLabel(lang,data.driver==='oracle'?'flashback':'sql')}</span>}
      {postgres&&data.enabled&&(!enabled||slot!==data.slot)&&<p role="alert">{cdcLabel(lang,'retained')}</p>}
      {alert}<Save busy={busy||(enabled===data.enabled&&!data.problem&&(!postgres||
        slot===(data.slot??'')&&publication===(data.publication??'')))}/>
    </form>
  </Dialog>
}

export default function NativeCdc(){
  const {t,lang,error}=useLocale()
  const {scope,api}=useWorkspace()
  const [edit,show]=useState<Row>()
  const [current,update]=useState<Row>()
  const [issue,warn]=useState('')
  const [revision,reload]=useState(0)
  const refresh=()=>reload(i=>i+1)
  useEffect(()=>{
    let active=true
    api('nativeCdcStatus').then(value=>{if(active){update(value);warn('')}},
      e=>{if(active)warn(error(e))})
    return ()=>{active=false}
  },[api,revision,lang])
  useEffect(()=>{
    if(!current?.supported||edit)return
    const events=new EventSource('/admin/service/events?scope='+encodeURIComponent(scope))
    events.onmessage=refresh
    return ()=>events.close()
  },[current?.supported,scope,edit])
  const header=<Header title={t('nativeCdc')}>
    <button className="icon" aria-label={t('refresh')} onClick={refresh}><RefreshCw/></button>
    {current?.supported&&<button className="primary" onClick={()=>show(current)}>
      <SlidersHorizontal/>{cdcLabel(lang,'setup')}</button>}
  </Header>
  if(issue)return <>{header}<p role="alert">{issue}</p></>
  if(!current)return <>{header}<RefreshCw className="spin"/></>
  if(!current.supported)return <>{header}<p className="quiet">{cdcLabel(lang,'required')}</p></>
  return <div className="form">{header}
    <section className="panel form">
      <div className="row"><strong className="pair"><Database/>{sources[current.driver]}</strong>
        <Badge status={current.problem?'error':current.enabled?'active':'disabled'}/></div>
      {current.problem&&<p role="alert">{current.problem==='cdc-retention'?cdcLabel(lang,'gap'):t(current.problem)}</p>}
      {current.enabled&&<>
        <div className="row line"><span>{cdcLabel(lang,'position')}</span><code>{current.position}</code></div>
        {current.slot&&<div className="row line"><span>{current.publication}</span><code>{current.slot}</code></div>}
        <div className="row line"><span>{t('objects')}</span><strong>{current.tracked.length}</strong></div>
        {current.tracked.map((key:string)=><code key={key}>{key}</code>)}
      </>}
    </section>
    {edit&&<Setup data={edit} close={()=>show(undefined)} saved={()=>{show(undefined);refresh()}}/>}
  </div>
}
