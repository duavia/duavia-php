import {useState,useEffect} from "react"
import {ArrowLeft,ArrowRight,Check,Database,RefreshCw,KeyRound,Network,Workflow,ListChecks,FileCode2,Sparkles} from "lucide-react"
import {Row} from "./api"
import {useLocale} from "./language"
import {CheckBox,Dialog,Save,Select,useAction,useLoad,useWorkspace} from "./controls"
import {Fields,Operations,Relations} from "./Mapping"
import {Board} from "./Drag"
import {AiAssistant} from "./AiAssistant"
import {identityField,keyIndexes} from "./objectFields"
import "./designer.css"

const stages=['source','identity','relations','fields','permissions','plan']
const icons=[Database,KeyRound,Network,Workflow,ListChecks,FileCode2]
export interface ObjectForm {d:Row,tables:Row[],references:Row[],set:(changes:Row)=>void}

export function Designer({selected,close}:{selected:Row,close:()=>void}){
  const {t}=useLocale()
  const {data,state}=useLoad('designer',{object_key:selected.object_key})
  return data?<Wizard data={data} creating={!selected.object_key} close={close}/>:<div className="form">
    <div><button onClick={close}><ArrowLeft/>{t('back')}</button></div>{state}
  </div>
}

function Wizard({data,creating,close}:{data:Row,creating:boolean,close:()=>void}){
  const {t}=useLocale()
  const {api,has}=useWorkspace()
  const {busy,alert,execute,clear}=useAction()
  const existing=data.entry.definition||data.entry.draft
  const [d,update]=useState<Row>(()=>existing?JSON.parse(data.entry.draft||existing):
    {key:'',label:'',root:'',identity:{localKey:[],mapping:'perConnection',publicField:'id'},fields:[],relations:[],operations:{}})
  const [step,go]=useState(0),[tables,setTables]=useState<Row[]>(data.catalog.tables)
  const [modal,show]=useState('')
  const [plan,preview]=useState<Row>()
  const [saved,mark]=useState(Boolean(data.entry.draft))
  const [fresh,creatingNow]=useState(creating&&!existing)
  const [proposed,fromAI]=useState(false)
  const canSuggest=has("Admin",true)&&fresh&&step===0
  const root=tables.find(table=>table.name===d.root)
  const set=(changes:Row)=>{update(current=>({...current,...changes}));mark(false);preview(undefined)}
  const form={d,tables,set,references:data.references}
  const tenant=d.identity.tenant?.column
  const identity=(keys:string[],scope:string)=>{
    const publicId=identityField(d.key,d.root,keys,scope)
    set({identity:{...d.identity,localKey:keys,tenant:scope?{column:scope,source:'connection'}:undefined},
      fields:[publicId,...d.fields.filter((f:Row)=>f.key!=='id')]})
  }
  useEffect(()=>{document.querySelector('.stage main')?.scrollTo(0,0)},[step])
  const persist=async()=>{
    const createOnly=fresh&&proposed
    if(createOnly&&data.references.some((r:Row)=>r.key===d.key))throw new Error('aiDuplicate')
    try{
      await api('draft',{object_key:d.key,definition:d,...(createOnly?{createOnly:true}:{})})
    }catch(error){
      if(createOnly&&error instanceof Error&&error.message==='conflict')throw new Error('aiDuplicate')
      throw error
    }
    creatingNow(false);mark(true)
  }
  const validDraft=!!d.label&&d.label.length<=160&&/^[a-z][a-z0-9_]{0,37}$/.test(d.key)
  const enabled=step===0?!!(d.key&&d.label&&root):step===1?d.identity.localKey.some((key:string)=>key!==tenant):true
  return <div className="form">
    <div className="row"><div className="pair"><button disabled={busy} className="icon" aria-label={t('back')} onClick={close}><ArrowLeft/></button>
      <h2>{t('objectDesigner')}</h2></div>
      <div className="pair">{saved&&<span className="pair success" role="status"><Check size={16}/>{t('saved')}</span>}
        <button disabled={busy||!validDraft||saved} onClick={()=>execute(persist)}>{t('save')}</button></div></div>
    <div className="steps">{stages.map((s,i)=>{const Icon=icons[i]
      return <button key={s} disabled={busy||i>step} aria-current={step===i?'step':undefined} onClick={()=>go(i)}>
        <Icon/>{t(s)}</button>})}</div>
    <form className="panel form" inert={busy} onSubmit={e=>{e.preventDefault();if(step<5&&enabled)go(step+1)}}>
      <div className="row"><h2>{t(stages[step])}</h2>
        {!step&&has("Admin",true)&&<div className="actions">
          {canSuggest&&<button type="button" className="aiLaunch" onClick={()=>show('ai')}><Sparkles/>{t('aiSuggest')}</button>}
          <button type="button" onClick={()=>show('refreshSchema')}><RefreshCw/>{t('refreshSchema')}</button>
        </div>}</div>
      {step===0&&<>
        {!data.entry.definition&&tables.length>0&&<Board choices={tables.map(r=>r.name)} zones={['@root']}
          from={t('database')} to={t('root')} label={v=>v==='@root'?d.root||t('table'):v}
          send={root=>{if(root!==d.root)set({root,relations:[],fields:[],identity:{mapping:'perConnection',publicField:'id',localKey:[]},
            operations:{},key:d.key||root.toLowerCase(),label:d.label||root})}}/>}
        <div className="grid2">
          <label>{t('object_key')}<input required maxLength={38} pattern="[a-z][a-z0-9_]*" value={d.key} disabled={!!existing||proposed&&!fresh}
            onChange={e=>set({key:e.target.value,fields:d.fields.map((f:Row)=>f.key==='id'?{...f,mapping:e.target.value}:f)})}/></label>
          <label>{t('label')}<input required maxLength={160} value={d.label} onChange={e=>set({label:e.target.value})}/></label>
        </div>
        {!tables.length&&<p className="muted">{t('empty')}</p>}
        {root&&<details className="schema">
          <summary>{root.name} · {root.engine}</summary>
          <div className="checks">{root.columns.map((c:Row)=><code key={c.name}>{c.name} <span>{c.sqlType}</span></code>)}</div>
        </details>}
      </>}
      {step===1&&<div className="grid2">
        <Select name={t('localKey')} value={d.identity.localKey.join(', ')}
          values={(root?keyIndexes(root):[]).map((i:Row)=>[i.columns.join(', '),i.name+' · '+i.columns.join(', ')])}
          change={v=>identity(v.split(', '),'')}/>
        <Select name={t('tenant')} values={d.identity.localKey.length>1?d.identity.localKey:[]}
          optional value={tenant} change={s=>identity(d.identity.localKey,s)}/></div>}
      {step===2&&<Relations {...form}/>}
      {step===3&&<Fields {...form}/>}
      {step===4&&<Operations {...form}/>}
      {step===5&&<>
        <details><summary>{t('contract')}</summary><pre>{JSON.stringify(d,null,2)}</pre></details>
        {plan&&<>
          <p>{t('dependencies')} · {plan.dependencies.join(', ')}</p>
          {plan.cost.map((item:Row)=><p key={item.source}>{t('cost')} · {item.source} × {item.fanout}</p>)}
          <pre tabIndex={0}>{plan.ddl.join(';\n\n')||t('empty')}</pre>
        </>}
      </>}
      {alert}
      <div className="actions">{step>0&&<button type="button" onClick={()=>go(step-1)}><ArrowLeft/>{t('back')}</button>}
        {step<5?<button type="submit" className="primary" disabled={!enabled}>{t('next')}<ArrowRight/></button>:
          has("Admin",true)&&<button type="button" className="primary" disabled={busy} onClick={()=>execute(async()=>{
            if(!saved)await persist()
            show(plan?'apply':'plan')
          })}>{t(plan?'apply':'plan')}</button>}
      </div>
    </form>
    {modal==='ai'?canSuggest&&<AiAssistant tables={tables} root={d.root} references={data.references} close={()=>show('')}
      accept={definition=>{
        clear();update(definition);mark(false);preview(undefined);fromAI(true);show('');go(3)
      }}/>:modal&&<Migration action={modal} object={d.key} plan={plan} close={()=>show('')} done={result=>{
      if(modal==='refreshSchema'){setTables(result.tables);preview(undefined)}
      if(modal==='plan')preview(result)
      if(modal==='apply')close()
      show('')
    }}/>}
  </div>
}

function Migration({action,object,plan,close,done}:{action:string,object:string,plan?:Row,close:()=>void,done:(value:Row)=>void}){
  const {api}=useWorkspace()
  const {t}=useLocale()
  const [confirmed,confirm]=useState(false)
  const {execute,busy,alert}=useAction()
  return <Dialog title={t(action)} close={()=>{if(!busy)close()}}>
    <form className="form" onSubmit={e=>{
      e.preventDefault()
      const credentials=Object.fromEntries(new FormData(e.currentTarget))
      execute(async()=>done(await api(action,{...credentials,object_key:object,plan,confirmed})))
    }}>
      <label>{t('install')} · {t('login')}<input name="user" required autoComplete="off"/></label>
      <label>{t('password')}<input name="password" required type="password" autoComplete="off"/></label>
      {action==='apply'&&<CheckBox name={t('approved')} value={confirmed} onChange={confirm}/>}
      {alert}<Save busy={busy||action==='apply'&&!confirmed} label={action}/>
    </form></Dialog>
}
