import {useEffect,useState,useRef} from "react"
import {ArrowUpRight,RefreshCw,Radio,Inbox,Webhook,Send,Timer,History,CheckCircle2,Database,Layers,Cable,ShieldCheck} from "lucide-react"
import {Badge,Dialog,Header,Save,useAction,useLoad,useWorkspace,display} from "./controls"
import {useLocale} from "./language"
import {Row} from "./api"
import {ActivityChart,EventStream} from "./Activity"

export function Dashboard({cdc,initialData}:{cdc:boolean,initialData?:Row}){
  const {t,lang,error}=useLocale()
  const {api,has,open,scope}=useWorkspace()
  const [data,set]=useState<Row|undefined>(initialData),[issue,warn]=useState('')
  const [loading,wait]=useState(false),[stream,live]=useState(false)
  const fetchMetrics=useRef<()=>void>(()=>{})
  const refresh=()=>fetchMetrics.current()
  const [action,choose]=useState('')
  const {busy,alert,execute,clear}=useAction()
  useEffect(()=>{
    let active=true,running=false,pending=false
    async function load(){
      if(running){pending=true;return}
      running=true;wait(true)
      do{
        pending=false
        try{
          const value=await api('dashboard')
          if(active){set(value);warn('')}
        }catch(e){if(active)warn(error(e))}
      }while(active&&pending)
      running=false
      if(active)wait(false)
    }
    fetchMetrics.current=load
    load()
    const source=new EventSource('/admin/service/events?scope='+encodeURIComponent(scope))
    source.onopen=()=>live(true)
    source.onerror=()=>live(false)
    source.onmessage=load
    return ()=>{active=false;source.close()}
  },[scope,api])
  const reload=<button className="icon" aria-label={t('refresh')} disabled={loading} onClick={refresh}>
    <RefreshCw className={loading?'spin':''}/></button>
  if(!data)return issue?<><Header title={t(cdc?'CDC':'dashboard')}>{reload}</Header><p role="alert">{issue}</p></>:<RefreshCw className="spin"/>
  const m=data.metrics
  const groups=[['connections',Cable],['inbox',Inbox],['deliveries',Webhook],['exports',Layers]] as const
  const figures=[
    ['lag',m.lag.toLocaleString(lang)+' ms',Timer,'CDC'],['waitingEvents',m.outbox.total,Send,'outbox'],
    ['oldest',m.outbox.oldest===null?'·':m.outbox.oldest.toLocaleString(lang)+' s',History,'outbox'],
    ['expired',m.expired,Webhook,'deliveries']
  ] as const
  const toggle=m.paused?'resume':'pause'
  return <div className="form">
    <Header title={t(cdc?'CDC':'dashboard')}>
      {stream&&<span className="live">{t('live')}</span>}
      {reload}
      {has('Operator',true)&&<button disabled={!m.exclusive} onClick={()=>choose(toggle)}>{t(toggle)}</button>}
      {has('Operator',true)&&cdc&&m.paused&&<button className="primary" disabled={!m.exclusive} onClick={()=>choose('reconcile')}>{t('reconcile')}</button>}
    </Header>
    {issue&&<p role="alert">{issue}</p>}
    <div className="overview">
      <div className="service"><div className="pair"><Database/>Duavia IXL</div>
        <Badge status={m.runtime?'running':m.paused?'paused':'stopped'}/>
        <div className="pair"><Radio/>CDC</div><Badge status={m.cdc}/></div>
      <div className="figures">{figures.map(([key,value,Icon,view])=><button key={key} onClick={()=>open(view)}>
        <span className="pair"><Icon/>{t(key)}</span><strong>{typeof value==='number'?value.toLocaleString(lang):value}</strong>
      </button>)}</div>
    </div>
    {!cdc&&<div className="analytics"><ActivityChart history={m.history}/><EventStream events={m.stream}/></div>}
    {cdc?<section className="panel form"><h2>{t('position')}</h2>
      {m.position.length?<><p>{display('planned_at',m.position[0].planned_at,lang,t)}</p>
        <pre>{m.position[0].cdc_position}</pre></>:<p className="muted">{t('empty')}</p>}</section>:
      <div className="grid2">{groups.map(([name,Icon])=><section className="panel" key={name}>
        <button className="row link" onClick={()=>open(name)}><span className="pair"><Icon/>{t(name)}</span><ArrowUpRight/></button>
        {!m[name].length&&<p className="quiet">{t('empty')}</p>}
        {m[name].map((item:Row)=><button className="row line" key={item.status} onClick={()=>open(name,{status:item.status})}>
          <Badge status={item.status}/><strong>{item.total.toLocaleString(lang)}</strong></button>)}</section>)}</div>}
    {Object.keys(data.queues).length>0&&<section className="panel form"><h2>{t('queues')}</h2>
      {Object.keys(data.queues).map(id=><div key={id}><code>{id}</code>
        {Object.keys(data.queues[id]).map(k=><div key={k} className="row line"><span>{t(k)}</span>
          <b>{data.queues[id][k].toLocaleString(lang)}</b></div>)}</div>)}</section>}
    <section className="panel"><button className="row link" onClick={()=>open('audit')}>
      <span className="pair"><ShieldCheck/>{t('latest')}</span><ArrowUpRight/></button>
      {!m.activity.length&&<p className="quiet">{t('empty')}</p>}
      {m.activity.map((item:Row,i:number)=><button className="row line" key={i} onClick={()=>open('audit',{correlation_id:item.correlation_id})}>
        <span className="pair"><Badge status={item.result}/>{item.actor} · {display('operation',item.operation,lang,t)} · {item.resource}</span>
        <span className="muted">{display('created_at',item.created_at,lang,t)}</span></button>)}</section>
    {action&&<Dialog doc={action==='reconcile'?'reconcileCdc':'pause'} title={t(action)+' · Duavia IXL'} close={()=>{if(!busy){clear();choose('')}}}>
      <div className="form">{alert}<button className="primary" disabled={busy} onClick={()=>execute(async()=>{
        await api(action,{confirmed:true});choose('');refresh()
      })}><CheckCircle2/>{t('confirm')}</button></div></Dialog>}
  </div>
}

export function Settings(){
  const {data,state,refresh}=useLoad('settings')
  const {api,has}=useWorkspace()
  const {t}=useLocale()
  const {execute,busy,alert}=useAction()
  const [saved,mark]=useState(false)
  const edit=has("Admin",true)
  if(!data)return <><Header title={t('settings')}><button className="icon" aria-label={t('refresh')} onClick={refresh}><RefreshCw/></button></Header>{state}</>
  return <div className="form"><Header title={t('settings')}/>
    <p className="muted">{t('adminIntranet')}</p>
    <form className="panel form" onChange={()=>mark(false)} onSubmit={e=>{
      e.preventDefault()
      const values=Object.fromEntries(Array.from(new FormData(e.currentTarget)).map(([k,v])=>[k,Number(v)]))
      execute(async()=>{await api('saveSettings',values);mark(true)})
    }}>
      <div className="grid3">{Object.entries(data).map(([k,v])=>{
        const limit=k==='api_requests_per_ip'
        return <label key={k}>{t(k)}{limit&&' (0 = '+t('disabled')+')'}
          <input type="number" min={limit?0:1} max={limit?2147483647:undefined} required name={k}
            defaultValue={v} disabled={!edit||busy}/></label>
      })}</div>
      {alert}{saved&&<p className="success" role="status">{t('saved')}</p>}{edit&&<Save busy={busy}/>}
    </form></div>
}
