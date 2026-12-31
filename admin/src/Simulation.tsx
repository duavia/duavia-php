import {useState} from 'react'
import {CheckCircle2,CircleAlert,LoaderCircle,Play} from 'lucide-react'
import {Row} from './api'
import {CheckBox,Dialog,Header,Select,useLoad,useWorkspace} from './controls'
import {useLocale} from './language'
import {RuleBuilder} from './Rules'
import {FieldList,Grant,Values} from './SimulationValues'
import {useSimulationText} from './SimulationLabels'
import './designer.css'

type Config={model:Row,connection:string,direction:string,op:string}

function reason(code:string,t:(key:string)=>string){
  for(const prefix of ['expected-required','invalid','null']){
    if(code.startsWith(prefix+'-')&&t(code)===code)
      return t(prefix==='expected-required'?prefix:'invalid')+' · '+code.slice(prefix.length+1)
  }
  return t(code)
}

function Result({result}:{result:Row}){
  const t=useSimulationText()
  const ok=result.status==='allowed'
  return <div className="form" role="status">
    <div><span className="status" data-state={ok?'ok':'failed'}>{t(result.status)}</span></div>
    {!ok&&<p role="alert">{reason(result.code,t)}</p>}
    <div>{result.steps.map((step:string,i:number)=><div className="row line" key={i}>
      <span>{t(step)}</span>
      {ok||i<result.steps.length-1?<CheckCircle2 size={18} className="success"/>:<CircleAlert size={18}/>}
    </div>)}</div>
    {!!result.fields?.length&&<div className="schema">
      <h3>{t('fields')}</h3>
      <dl className="detail">{result.fields.map((k:string)=><div style={{display:'contents'}} key={k}>
        <dt>{k}</dt><dd>{Object.hasOwn(result.preview,k)?String(result.preview[k]??'NULL'):'·'}</dd>
      </div>)}</dl>
    </div>}
  </div>
}

function Scenario({model,connection,direction,op}:Config){
  const {api}=useWorkspace()
  const {error}=useLocale()
  const t=useSimulationText()
  const proposed=!connection,out=direction==='outbound',read=op==='read'
  const fields:Row[]=model.fields
  const operation=model.operations[out?'read':op]??{}
  const visible:string[]=operation.fields??[]
  const readable:string[]=model.operations.read?.fields??[]
  const expectedKeys=[...new Set<string>([...(operation.expected??[]),...(operation.expectedOnChange??[])])]
  const [grant,permit]=useState<Row>({operation:op,direction,fields:visible})
  const [access,allow]=useState<Row>({operation:'read',direction:'inbound',fields:readable})
  const [data,write]=useState<Row>({})
  const [current,fill]=useState<Row>({})
  const [expected,compare]=useState<Row>({})
  const [filters,filter]=useState<Row|null>(null)
  const [requested,request]=useState<string[]>([])
  const [external,byId]=useState(false),[id,setId]=useState('')
  const [busy,wait]=useState(false),[result,show]=useState<Row>(),[issue,warn]=useState('')
  async function run(){
    if(busy)return
    wait(true);warn('');show(undefined)
    const grants=proposed?[grant,...(out||expectedKeys.length?[access]:[])]:undefined
    try{
      show(await api('simulationRun',{object_key:model.object_key,version:model.version,
        connection_id:connection||undefined,direction,operation:op,grants,
        external_id:external?id:undefined,current:external?undefined:current,data,expected,filters,
        fields:requested.length?requested:undefined}))
    }catch(e){warn(error(e))}finally{wait(false)}
  }
  return <form className="form" onSubmit={event=>{event.preventDefault();run()}}>
    {proposed&&<>
      <Grant value={grant} fields={fields} allowed={visible} change={permit}/>
      {(out||!!expectedKeys.length)&&<Grant value={access} fields={fields} allowed={readable} change={allow}/>}
    </>}
    {!proposed&&model.version==='definition'&&<CheckBox name={!out&&op==='create'?t('external_id'):t('useId')}
      value={external} onChange={byId}/>}
    {external?<label>{t('external_id')}<input required maxLength={160} value={id}
      onChange={e=>setId(e.target.value)}/></label>:
      (op!=='create'||out)&&<Values title={t('current')} fields={fields} value={current} change={fill}/>}
    {!out&&!read&&op!=='delete'&&<Values title={t('input')} fields={fields.filter(f=>visible.includes(f.key))}
      value={data} change={write}/>}
    {!out&&!read&&!!expectedKeys.length&&<Values title={t('expected')}
      fields={fields.filter(f=>expectedKeys.includes(f.key))} value={expected} change={compare}/>}
    {read&&<details className="schema"><summary>{t('request')} · {t('filters')}</summary>
      <div className="form">
        <FieldList fields={visible} selected={requested} change={request}/>
        <RuleBuilder fields={fields.filter(f=>operation.filters?.includes(f.key))} rule={filters??undefined} change={filter}/>
      </div>
    </details>}
    <div className="actions"><button type="submit" className="primary" disabled={busy}>
      {busy?<LoaderCircle className="spin"/>:<Play/>}{t('simulate')}
    </button></div>
    {(busy||issue||result)&&<Dialog title={t('result')} close={()=>{if(!busy){show(undefined);warn('')}}}>
      {busy?<LoaderCircle className="spin"/>:issue?<p role="alert">{issue}</p>:result&&<Result result={result}/>}
    </Dialog>}
  </form>
}

function Configure({data,initial}:{data:Row,initial:Row}){
  const t=useSimulationText()
  const objects:Row[]=data.objects
  const connections:Row[]=data.connections
  const [index,select]=useState(()=>Math.max(0,objects.findIndex(o=>o.object_key===initial.object_key)))
  const [conn,choose]=useState(()=>connections.find(c=>c.connection_id===initial.connection_id)?.connection_id
    ??connections[0]?.connection_id??'')
  const [direction,setDirection]=useState('inbound')
  const [chosen,setOperation]=useState('')
  const model=objects[index]
  if(!model)return <div className="panel muted">{t('empty')}</div>
  const ops=direction==='outbound'?['create','update','delete']:
    ['read','create','update','delete'].filter(k=>model.operations[k])
  const op=ops.includes(chosen)?chosen:ops[0]
  return <section className="form panel">
    <div className="grid2">
      <Select name={t('object_key')} value={String(index)} change={v=>select(Number(v))}
        values={objects.map((o,i)=>[String(i),(o.label||o.object_key)+' · '+t(o.version==='draft'?'draft':o.status)])}/>
      <Select name={t('connection_key')} value={conn||'@proposal'}
        values={[[ '@proposal',t('proposal')],...connections.map(c=>[c.connection_id,c.connection_key])]}
        change={c=>choose(c==='@proposal'?'':c)}/>
      <Select name={t('direction')} value={direction} change={setDirection}
        values={['inbound','outbound'].map(k=>[k,t(k)])}/>
      <Select name={t('operation')} value={op} change={setOperation} values={ops.map(k=>[k,t(k)])}/>
    </div>
    {op?<Scenario key={JSON.stringify([index,conn,direction,op])} model={model}
      connection={conn} direction={direction} op={op}/>:<p className="muted">{t('empty')}</p>}
  </section>
}

export default function Simulation({initial={}}:{initial?:Row}){
  const {data,state}=useLoad('simulationOptions')
  const t=useSimulationText()
  return <div className="form"><Header title={t('simulation')}/>{state}
    {data&&<Configure data={data} initial={initial}/>}
  </div>
}
