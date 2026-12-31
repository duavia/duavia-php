import {useEffect,useState} from 'react'
import {ChevronRight,GitCompareArrows,LoaderCircle,Plus,RefreshCw} from 'lucide-react'
import {Row} from './api'
import {Dialog,Header,Select,display,useWorkspace} from './controls'
import {useReconciliationLabels} from './reconciliationLabels'
import ReconciliationDetails,{RunStatus} from './ReconciliationDetails'

type Snapshot={pairs:Row[],runs:Row[]}
const pending=(r:Row)=>r.status==='partner'||r.status==='local'

function Compare({pairs,runs,close,started}:Snapshot&{close:()=>void,started:(id:string)=>void}){
  const {api}=useWorkspace()
  const {label,problem}=useReconciliationLabels()
  const [selected,select]=useState(pairs.length===1?pairs[0].connection_id+'/'+pairs[0].object_key:'')
  const [issue,warn]=useState(''),[busy,wait]=useState(false)
  const pair=pairs.find(p=>p.connection_id+'/'+p.object_key===selected)
  const prior=runs.find(r=>r.connection_id===pair?.connection_id&&r.object_key===pair?.object_key)
  return <Dialog title={label('create')} close={()=>{if(!busy)close()}}>
    <form className="form" onSubmit={async e=>{
      e.preventDefault()
      if(!pair||busy)return
      const path=new FormData(e.currentTarget).get('path')
      wait(true);warn('')
      try{
        const result=await api('reconciliationStart',{connection_id:pair.connection_id,object_key:pair.object_key,path})
        started(result.run_id)
      }catch(e){warn(e instanceof Error?e.message:'error');wait(false)}
    }}>
      <Select name={label('connection_key')+' · '+label('object_key')} value={selected} disabled={busy}
        values={pairs.map(p=>[p.connection_id+'/'+p.object_key,p.connection_key+' · '+p.object_key])} change={i=>{select(i);warn('')}}/>
      {pair&&<label key={selected}>{label('collection')}<code>GET {pair.destination}</code>
        <input name="path" required maxLength={1024} pattern="/.*" disabled={busy}
          defaultValue={prior?.path??'/api/objects/'+pair.object_key} autoComplete="off" spellCheck={false}/></label>}
      {issue&&<p role="alert">{problem(issue)}</p>}
      <div className="actions"><button type="submit" className="primary" disabled={!pair||busy}>
        {busy?<LoaderCircle className="spin"/>:<GitCompareArrows/>}{label('compare')}</button></div>
    </form>
  </Dialog>
}

export default function Reconciliation(){
  const {api,scope,open}=useWorkspace()
  const {label,lang,problem}=useReconciliationLabels()
  const [data,set]=useState<Snapshot>(),[issue,warn]=useState(''),[revision,refresh]=useState(0)
  const [creating,create]=useState(false),[selected,select]=useState('')
  useEffect(()=>{
    let active=true,loading=false,queued=false,source:EventSource|undefined
    async function load(){
      if(loading){queued=true;return}
      loading=true
      do{
        queued=false
        try{
          const result=await api<Snapshot>('reconciliationOptions')
          if(!active)return
          set(result);warn('')
          if(!result.runs.some(pending)){
            source?.close();source=undefined
          }else if(!source){
            source=new EventSource('/admin/service/events?scope='+encodeURIComponent(scope))
            source.onopen=load
            source.onmessage=load
          }
        }catch(e){if(active)warn(e instanceof Error?e.message:'error')}
      }while(active&&queued)
      loading=false
    }
    load()
    return ()=>{active=false;source?.close()}
  },[api,scope,revision])
  const runs=data?.runs??[]
  const current=runs.find(r=>r.run_id===selected)
  const choices=(data?.pairs??[]).filter(pair=>!runs.some(r=>pending(r)&&r.connection_id===pair.connection_id&&r.object_key===pair.object_key))
  return <div className="form">
    <Header title={label('title')}>
      <button className="icon" aria-label={label('refresh')} onClick={()=>refresh(i=>i+1)}><RefreshCw/></button>
      {!!data?.pairs.length&&<button className="primary" disabled={!choices.length} onClick={()=>create(true)}>
        <Plus/>{label('create')}</button>}
    </Header>
    {issue&&<p role="alert">{problem(issue)}</p>}
    {!data&&!issue&&<LoaderCircle className="spin"/>}
    {data&&!data.pairs.length&&<section className="panel form">
      <p className="muted">{label('noPair')}</p>
      <div className="actions"><button onClick={()=>open('connections')}>{label('connections')}<ChevronRight/></button></div>
    </section>}
    {data&&(!!runs.length||!!data.pairs.length)&&<section className="panel">
      {!runs.length&&<p className="quiet">{label('empty')}</p>}
      {runs.map(run=><button key={run.run_id} className="row line" onClick={()=>select(run.run_id)}>
        <span><b>{run.connection_key}</b> · {run.object_key}<br/>
          <small className="muted">{display('updated_at',run.updated_at,lang,label)}</small></span>
        <span className="pair"><RunStatus run={run}/><ChevronRight/></span>
      </button>)}
    </section>}
    {creating&&<Compare pairs={choices} runs={runs} close={()=>create(false)}
      started={id=>{create(false);select(id);refresh(i=>i+1)}}/>}
    {current&&<ReconciliationDetails key={current.run_id} run={current} close={()=>select('')}/>}
  </div>
}
