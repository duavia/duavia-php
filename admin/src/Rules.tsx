import {Plus,Trash2} from "lucide-react"
import {useLocale} from "./language"
import {Select} from "./controls"
import {Row} from "./api"

type Props={rule:Row,change:(rule:Row|null)=>void,fields:Row[],depth?:number}

function inputType(type:string){
  return type==='date'?'date':type==='datetime'?'datetime-local':type==='integer'?'number':'text'
}

function FormValue({name,type,value,onChange}:{name:string,type:string,value:any,onChange:(v:any)=>void}){
  const {t}=useLocale()
  if(type==='boolean')return <Select name={name} values={[[ 'true',t('yes')],['false',t('no')]]}
    value={value===undefined?'':String(value)} change={v=>onChange(v==='true')}/>
  const text=type==='datetime'&&value?new Date(value).toISOString().slice(0,23):value??''
  return <label>{name}{type==='datetime'?' · UTC':''}
    <input required type={inputType(type)} value={text} step={type==='datetime'?0.001:undefined}
      onChange={event=>{
        const v=event.target.value
        onChange(!v?undefined:type==='integer'?Number(v):type==='datetime'?new Date(v+'Z').toISOString():v)
      }}/></label>
}

function Rule({rule,fields,change,depth=0}:Props){
  const {t}=useLocale()
  const group=rule.and?'and':rule.or?'or':''
  const field=fields.find(f=>f.key===rule.field)
  const ops=['eq','in','isNull',...(['integer','date','datetime','decimal'].includes(field?.type)?['lt','lte','gt','gte']:[])]
  const remove=<button type="button" className="icon plain" aria-label={t('remove')} onClick={()=>change(null)}><Trash2/></button>
  if(group){
    const rules:Row[]=rule[group]
    return <div className="rule">
      <div className="row"><Select name={t('group')} values={[['and',t('all')],['or',t('any')]]}
        value={group} change={k=>change({[k]:rules})}/>{remove}</div>
      {rules.map((item,i)=><Rule key={i} rule={item} fields={fields} depth={depth+1} change={v=>{
        const list=v?rules.map((r,j)=>i===j?v:r):rules.filter((_,j)=>i!==j)
        change(list.length?{[group]:list}:null)
      }}/>)}
      {rules.length<100&&<div className="actions">
        <button type="button" onClick={()=>change({[group]:[...rules,{op:'eq'}]})}><Plus/>{t('condition')}</button>
        {depth<8&&<button type="button" onClick={()=>change({[group]:[...rules,{or:[{op:'eq'}]}]})}><Plus/>{t('group')}</button>}
      </div>}
    </div>
  }
  const multiple=rule.op==='in'
  const values=multiple?rule.value:[rule.value]
  return <div className="form">
    <div className="row">
      <Select name={t('externalKey')} values={fields.map(f=>f.key)} value={rule.field} change={key=>change({field:key,op:'eq'})}/>
      <Select name={t('condition')} values={ops.map(op=>[op,t(op)])} value={rule.op}
        change={op=>change({field:rule.field,op,value:op==='in'?['']:op==='isNull'?true:undefined})}/>
      {remove}
    </div>
    {field&&values.map((v:any,i:number)=><div className="row" key={i}>
      <FormValue name={t('value')} value={v} type={rule.op==='isNull'?'boolean':field.type}
        onChange={val=>change({...rule,value:multiple?values.map((x:unknown,j:number)=>i===j?val:x):val})}/>
      {multiple&&values.length>1&&<button className="icon" aria-label={t('remove')} type="button" onClick={()=>
        change({...rule,value:values.filter((_:unknown,j:number)=>i!==j)})}><Trash2/></button>}
    </div>)}
    {multiple&&values.length<200&&<button type="button" onClick={()=>change({...rule,value:[...values,'']})}><Plus/>{t('value')}</button>}
  </div>
}

export function RuleBuilder({rule,fields,change}:{rule?:Row,fields:Row[],change:(v:Row|null)=>void}){
  const {t}=useLocale()
  const available=fields.filter(f=>!f.mapping)
  if(!available.length)return null
  return rule?<Rule rule={rule.and||rule.or?rule:{and:[rule]}} change={change} fields={available}/>:
    <div><button type="button" onClick={()=>change({and:[{op:'eq'}]})}><Plus/>{t('record_filter')}</button></div>
}
