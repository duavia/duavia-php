import {useRef,useState} from 'react'
import {CheckCircle2,ChevronLeft,ChevronRight,LoaderCircle} from 'lucide-react'
import {Row} from './api'
import {Dialog,useLoad} from './controls'
import {useReconciliationLabels} from './reconciliationLabels'

const fixes:Record<string,string>={partnerMissing:'fixPartner',localMissing:'fixLocal',different:'fixData'}
const total=(run:Row)=>run.local_count+run.partner_count-2*run.equal_count-run.changed_count

export function RunStatus({run}:{run:Row}){
  const {label,lang}=useReconciliationLabels()
  if(run.status==='failed')return <span className="status" data-state="failed">{label('failed')}</span>
  if(run.status!=='completed')return <span className="pair"><LoaderCircle className="spin" size={16}/>
    {label(run.status==='local'?'loadingLocal':'loadingPartner')}</span>
  return <span className="status" data-state={total(run)?'retry':'ok'}>
    {label('differences')} · {total(run).toLocaleString(lang)}</span>
}

function ProposedValues({id,alias}:{id:string,alias:string}){
  const {data,state}=useLoad('reconciliationResults',{run_id:id,external_id:alias})
  if(!data)return state
  return <dl className="detail">{Object.entries(data.proposal).map(([field,value])=>
    <div key={field} style={{display:'contents'}}><dt>{field}</dt><dd><code>{String(value)}</code></dd></div>)}</dl>
}

function Differences({id}:{id:string}){
  const {label}=useReconciliationLabels()
  const [offsets,set]=useState<string[]>([])
  const [detail,show]=useState('')
  const start=useRef<HTMLDivElement>(null)
  const {data,state}=useLoad('reconciliationResults',{run_id:id,after:offsets.at(-1)})
  const go=(next:string[])=>{
    show('')
    set(next)
    start.current?.closest('dialog')?.scrollTo(0,0)
  }
  return <div ref={start} className="form">
    {state}
    {data&&<>
      {data.rows.length===0&&<p className="success pair"><CheckCircle2 size={18}/>{label('same')}</p>}
      <div>{data.rows.map((item:Row)=><article key={item.external_id} className="row line">
        <div><small className="muted">{label('external_id')}</small> <code>{item.external_id}</code>
          <p><b>{label(item.reason)}</b>{item.changed_fields.length>0&&' · '+item.changed_fields.join(', ')}</p>
          <p className="muted">{label(fixes[item.reason])}</p>
          {item.reason!=='localMissing'&&<>
            <button type="button" className="plain" aria-expanded={detail===item.external_id}
              onClick={()=>show(detail===item.external_id?'':item.external_id)}>{label('proposal')}</button>
            {detail===item.external_id&&<ProposedValues id={id} alias={detail}/>}
          </>}
        </div>
      </article>)}</div>
      {(offsets.length>0||data.more)&&<div className="actions">
        <button className="icon" disabled={!offsets.length} aria-label={label('back')} onClick={()=>go(offsets.slice(0,-1))}>
          <ChevronLeft/></button>
        <span>{offsets.length+1}</span>
        <button className="icon" disabled={!data.more} aria-label={label('next')}
          onClick={()=>go([...offsets,data.rows.at(-1).external_id])}><ChevronRight/></button>
      </div>}
    </>}
  </div>
}

export default function ReconciliationDetails({run,close}:{run:Row,close:()=>void}){
  const {label,lang,problem}=useReconciliationLabels()
  const counts:[string,number][]=[['Duavia',run.local_count],[run.connection_key,run.partner_count],[label('equal'),run.equal_count]]
  return <Dialog wide title={run.connection_key+' · '+run.object_key} close={close}>
    <div className="form" style={{overflowWrap:'anywhere'}}>
      <div className="overview">
        <div className="service"><code>GET {run.path}</code><RunStatus run={run}/></div>
        <div className="grid3 panel" aria-live="polite">
          {counts.map(([name,value],i)=><div key={i}><p className="muted">{name}</p><h2>{value.toLocaleString(lang)}</h2></div>)}
        </div>
      </div>
      {run.status==='failed'&&<p role="alert">{problem(run.issue)}</p>}
      {run.status==='completed'&&<Differences id={run.run_id}/>}
    </div>
  </Dialog>
}
