import {useState} from 'react'
import {ArrowRight,Check} from 'lucide-react'
import {Dialog,Select} from './controls'
import {useLocale} from './language'
import type {Mapping,Transform} from './rest'

type Rules=Record<string,Transform>
type Action={close:()=>void,save:(rules:Rules)=>void}

function initial(op:Transform['op'],field:string):Transform{
  switch(op){
    case 'currency':return {op,from:'',to:'',rate:'',scale:2}
    case 'concat':return {op,field:'',separator:' '}
    case 'join':case 'split':return {op,separator:','}
    case 'if':return {op,equals:'',yes:'',no:''}
    case 'mask':return {op,keep:4}
    case 'formula':return {op,expr:field}
    case 'date':return {op,format:'YYYY-MM-DD'}
    default:return {op}
  }
}

function Parameters({spec,change,keys}:{
  spec:Transform,change:(value:Transform)=>void,keys:string[]
}){
  const {t}=useLocale()
  function input(key:keyof Transform,required=true){
    const currency=key==='from'||key==='to'
    const numeric=key==='scale'||key==='keep'
    const pattern=currency?'[A-Z]{3}':key==='rate'?'[0-9]+([.][0-9]+)?':undefined
    return <label>{t('transform.'+key)}
      <input value={spec[key]??''} required={required} autoComplete="off" spellCheck={false}
        type={numeric?'number':'text'} pattern={pattern} min={key==='keep'?1:0} max={key==='keep'?16:12}
        maxLength={currency?3:key==='separator'?16:256}
        onChange={e=>{
          const v=e.target.value
          change({...spec,[key]:currency?v.toUpperCase():numeric&&v?Number(v):v})
        }}/>
    </label>
  }
  switch(spec.op){
    case 'formula':return <>
      {input('expr')}
      <div className="formulaParts">{[...keys,'+','-','*','/','(',')'].map(k=>
        <button type="button" key={k} onClick={()=>change({...spec,expr:((spec.expr||'')+' '+k).slice(0,256)})}>{k}</button>)}</div>
    </>
    case 'concat':return <div className="grid2">
      {input('separator',false)}<Select name={t('externalKey')} values={keys} value={spec.field} change={field=>change({...spec,field})}/>
    </div>
    case 'currency':return <div className="grid2">{input('from')}{input('to')}{input('rate')}{input('scale')}</div>
    case 'if':return <div className="grid3">{input('equals',false)}{input('yes',false)}{input('no',false)}</div>
    case 'date':return <Select name={t('format')} values={['YYYY-MM-DD','DD.MM.YYYY','DD/MM/YYYY','YYYYMMDD']}
      value={spec.format} change={format=>change({...spec,format})}/>
    case 'join':case 'split':return input('separator')
    case 'mask':return input('keep')
    default:return null
  }
}

function RuleEditor({keys,fields,inbound,options,rules,save,close,title}:Action&{
  keys:string[],fields?:Mapping['fields'],inbound?:boolean,options:string[],rules?:Rules,title:string
}){
  const {t}=useLocale()
  const [values,set]=useState<Rules>(()=>Object.fromEntries(Object.entries(rules||{}).filter(([k])=>keys.includes(k))))
  function assign(key:string,spec?:Transform){
    const copy={...values}
    if(spec)copy[key]=spec
    else delete copy[key]
    set(copy)
  }
  return <Dialog doc={fields?'transforms':'masking'} wide title={title} close={close}>
    <form className="form" onSubmit={e=>{e.preventDefault();save(values)}}>
      {keys.map(key=>{
        const spec=Object.hasOwn(values,key)?values[key]:undefined
        return <section className="form transformation" key={key}>
          <div className="grid2">
            <strong className="pair">{fields&&inbound?fields[key]:key}
              {fields&&<><ArrowRight/>{inbound?key:fields[key]}</>}</strong>
            <Select name={title} optional values={options.map(k=>[k,t('transform.'+k)])}
              value={spec?.op} change={v=>assign(key,v?initial(v as Transform['op'],key):undefined)}/>
          </div>
          {spec&&<Parameters spec={spec} keys={keys} change={s=>assign(key,s)}/>}
        </section>
      })}
      <div className="actions"><button type="button" onClick={close}>{t('back')}</button>
        <button className="primary"><Check/>{t('confirm')}</button></div>
    </form>
  </Dialog>
}

export function RestTransforms({m,...actions}:Action&{m:Mapping}){
  const {t}=useLocale()
  const options=['formula','concat','currency','if','date',...(m.direction==='outbound'?['split','mask','redact']:['join'])]
  return <RuleEditor {...actions} keys={Object.keys(m.fields).filter(k=>k!=='id')} fields={m.fields} inbound={m.direction==='inbound'}
    rules={m.transforms} options={options} title={t('transforms')}/>
}

export function Masks({fields,masks,...actions}:Action&{fields:string[],masks:Rules}){
  const {t}=useLocale()
  return <RuleEditor {...actions} keys={fields.filter(k=>k!=='id')} rules={masks}
    options={['mask','redact']} title={t('masks')}/>
}
