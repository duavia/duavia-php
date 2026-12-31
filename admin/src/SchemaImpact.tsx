import {useState} from 'react'
import {ArrowRight,LoaderCircle,Network} from 'lucide-react'
import {Row} from './api'
import {CheckBox,Dialog,Header,Select,useLoad,useWorkspace} from './controls'
import {useLocale} from './language'
import {useImpactText} from './SchemaImpactLabels'
import './designer.css'

function Severity({status}:{status:string}){
  const t=useImpactText()
  const tone=status==='affected'?'failed':status==='review'?'pending':'active'
  return <span className="status" data-state={tone}>{t(status)}</span>
}

function Details({entry}:{entry:Row}){
  const t=useImpactText()
  return <details className="schema" open={entry.status!=='compatible'}>
    <summary><span style={{overflowWrap:'anywhere'}}>{entry.object_key}</span> <Severity status={entry.status}/></summary>
    <div className="form">
      <div>
        <p>{t(entry.dependency)} · {entry.operations.map((op:string)=>t(op)).join(', ')}</p>
        {entry.required&&<p>{t('requiredValue')}</p>}
        {Object.keys(entry.fields).map(key=><div key={key} className="row line">
          <span>{key}</span><Severity status={entry.fields[key]}/>
        </div>)}
      </div>
      {!!entry.connections.length&&<div>
        <h3>{t('connections')} · {entry.connections.length}</h3>
        {entry.connections.map((item:Row,i:number)=><div className="row line" key={i}>
          <div>
            <strong>{item.connection}</strong> · {item.scope_id}
            <p>{[t(item.direction),t(item.operation),item.format?.toUpperCase(),item.filter?t('record_filter'):'']
              .filter(Boolean).join(' · ')}</p>
            <span className="muted">{item.fields.join(', ')}</span>
          </div>
          <Severity status={item.status}/>
        </div>)}
      </div>}
    </div>
  </details>
}

function Results({result,table,column,change}:{result:Row,table:string,column?:Row,change:string}){
  const t=useImpactText()
  const objects:Row[]=result.objects
  const states=['affected','review','compatible']
  return <div className="form" role="status">
    <strong style={{overflowWrap:'anywhere'}}>{table}{column&&'.'+column.name}</strong>
    {change==='type'?<div className="pair" style={{flexWrap:'wrap'}}>
      {column?.sqlType}<ArrowRight size={17}/>{result.proposed}
    </div>:<p>{t(change)}</p>}
    {!objects.length?<p className="muted">{t('none')}</p>:<>
      <div className="checks">{states.map(status=><span className="pair" key={status}>
        <Severity status={status}/>{objects.filter(o=>o.status===status).length}
      </span>)}</div>
      {states.flatMap(status=>objects.filter(o=>o.status===status)).map(entry=>
        <Details key={entry.object_key} entry={entry}/>)}
    </>}
  </div>
}

function NextType({types,value,change}:{types:string[],value:Row,change:(v:Row)=>void}){
  const t=useImpactText()
  const kind=value.type
  const options=kind==='decimal'?['precision','scale']:['varchar','char'].includes(kind)?['length']:
    ['datetime','timestamp'].includes(kind)?['fraction']:[]
  const number=['tinyint','smallint','mediumint','int','bigint'].includes(kind)
  return <div className="schema grid3">
    <Select name={t('type')} values={types.map(k=>[k,k==='bit'?'BIT(1)':k.toUpperCase()])}
      value={kind} change={type=>change({type,fraction:0,scale:0})}/>
    {options.map(k=><label key={k}>{t(k)}
      <input type="number" step={1} required min={k==='scale'||k==='fraction'?0:1}
        max={k==='fraction'?6:k==='precision'?1000:k==='scale'?value.precision:4294967295}
        value={value[k]??''} onChange={e=>change({...value,[k]:e.target.value===''?undefined:+e.target.value})}/>
    </label>)}
    {number&&<CheckBox name={t('unsigned')} value={!!value.unsigned} onChange={unsigned=>change({...value,unsigned})}/>}
  </div>
}

function Configure({tables,types,initial}:{tables:Row[],types:string[],initial:Row}){
  const {api}=useWorkspace()
  const {error}=useLocale()
  const t=useImpactText()
  const [name,choose]=useState(initial.table??tables[0]?.name)
  const [field,select]=useState(initial.column??'')
  const [kind,pick]=useState('type')
  const [next,change]=useState<Row>({})
  const [issue,warn]=useState(''),[busy,wait]=useState(false),[result,show]=useState<Row>()
  const table=tables.find(v=>v.name===name)??tables[0]
  if(!table)return <div className="panel muted">{t('empty')}</div>
  const columns:Row[]=table.columns
  const column=kind.endsWith('Table')?undefined:columns.find(c=>c.name===field)??columns[0]
  const action=kind==='changeNull'?column?.nullable?'requireValue':'allowNull':kind
  const options=['type','changeNull','renameColumn','dropColumn','renameTable','dropTable']
  const changes=options.map(k=>[k,t(k==='type'?'typeChange':k)])
  async function submit(){
    wait(true);warn('');show(undefined)
    try{
      show(await api('impactRun',{table:table.name,column:column?.name,change:action,
        next:kind==='type'?next:undefined}))
    }catch(e){warn(error(e))}finally{wait(false)}
  }
  return <form className="panel form" onSubmit={e=>{e.preventDefault();submit()}}>
    <div className="grid3">
      <Select name={t('table')} values={tables.map(row=>row.name)} value={table.name}
        change={k=>{choose(k);select('');change({})}}/>
      <Select name={t('change')} values={changes} value={kind} change={pick}/>
      {!kind.endsWith('Table')&&<Select name={t('column')} value={column?.name}
        values={columns.map(c=>[c.name,c.name+' · '+c.sqlType])} change={k=>{select(k);change({})}}/>}
    </div>
    {kind==='changeNull'&&<div className="schema">{t(action)}</div>}
    {kind==='type'&&<NextType types={types} value={next} change={change}/>}
    <div className="actions"><button type="submit" className="primary" disabled={busy}>
      {busy?<LoaderCircle className="spin"/>:<Network/>}{t('inspect')}
    </button></div>
    {(busy||issue||result)&&<Dialog title={t('impact')} wide close={()=>{if(!busy){show(undefined);warn('')}}}>
      {busy?<LoaderCircle className="spin"/>:issue?<p role="alert">{issue}</p>:
        result&&<Results result={result} table={table.name} column={column} change={action}/>}
    </Dialog>}
  </form>
}

export default function SchemaImpact({initial={}}:{initial?:Row}){
  const t=useImpactText()
  const {data,state}=useLoad('impactOptions')
  return <div className="form"><Header title={t('impact')}/>{state}
    {data&&<Configure tables={data.tables} types={data.types} initial={initial}/>}
  </div>
}
