import {Trash2} from 'lucide-react'
import {Row} from './api'
import {CheckBox,Select} from './controls'
import {RuleBuilder} from './Rules'
import {useSimulationText} from './SimulationLabels'

type Edit={fields:Row[],value:Row,change:(value:Row)=>void}
type Input={field:Row,value:any,change:(value:any)=>void}

function Value({field,value,change}:Input){
  const t=useSimulationText()
  const dateTime=field.type==='datetime'
  const type=dateTime?'datetime-local':field.type==='date'?'date':'text'
  const number=field.type==='integer'
  return <div className="form">
    {field.type==='boolean'?
      <Select name={field.key} values={['true','false'].map(k=>[k,t(k==='true'?'yes':'no')])}
        value={value===null||value===''?'':String(value)} change={v=>change(v==='true')} disabled={value===null}/>:
      <label>{field.key}{dateTime?' · UTC':''}
        <input required={field.type!=='string'} disabled={value===null} type={type}
          inputMode={number?'numeric':field.type==='decimal'?'decimal':undefined}
          pattern={number?'-?[0-9]+':undefined} step={dateTime?'0.001':undefined}
          value={dateTime&&value?value.slice(0,-1):value??''}
          onChange={e=>{
            const next=e.currentTarget.value
            change(dateTime&&next?new Date(next+'Z').toISOString():next)
          }}/>
      </label>}
    {field.nullable&&<CheckBox name="NULL" value={value===null} onChange={v=>change(v?null:'')}/>}
  </div>
}

export function Values({fields,value,change,title}:{title:string}&Edit){
  const t=useSimulationText()
  if(!fields.length)return null
  const remaining=fields.filter(f=>!Object.hasOwn(value,f.key))
  return <div className="schema form">
    <h3>{title}</h3>
    <div className="grid2">
      {fields.filter(f=>Object.hasOwn(value,f.key)).map(field=><div key={field.key}
        style={{display:'grid',gridTemplateColumns:'minmax(0,1fr) auto',alignItems:'center',gap:6}}>
        <Value field={field} value={value[field.key]} change={v=>change({...value,[field.key]:v})}/>
        <button type="button" className="plain icon" aria-label={t('remove')+' '+field.key}
          onClick={()=>{const copy={...value};delete copy[field.key];change(copy)}}><Trash2/></button>
      </div>)}
      {!!remaining.length&&<Select name={t('addField')} value="" optional values={remaining.map(f=>f.key)}
        change={k=>{if(k)change({...value,[k]:''})}}/>}
    </div>
  </div>
}

export function FieldList({fields,selected,change}:{fields:string[],selected:string[],change:(v:string[])=>void}){
  return <div className="checks">{fields.map(k=><CheckBox key={k} name={k} value={selected.includes(k)}
    onChange={v=>change(v?[...selected,k]:selected.filter(s=>s!==k))}/>)}</div>
}

export function Grant({value,fields,change,allowed}:{allowed:string[]}&Edit){
  const t=useSimulationText()
  return <div className="schema form">
    <h3>{t('permissions')} · {t(value.operation)}</h3>
    <FieldList fields={allowed} selected={value.fields} change={fields=>change({...value,fields})}/>
    <RuleBuilder fields={fields} rule={value.record_filter}
      change={record_filter=>change({...value,record_filter})}/>
  </div>
}
