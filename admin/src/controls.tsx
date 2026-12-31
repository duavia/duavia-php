import {ReactNode,useCallback,useEffect,useRef,useState,createContext,useContext} from "react"
import {X,LoaderCircle,ChevronDown,ChevronUp,Check} from "lucide-react"
import {Client,Row} from "./api"
import {useLocale} from "./language"
import {Ordered} from "./Drag"
import {Documentation,type DocKey} from './Documentation'

export interface Workspace {
  api: Client
  view: DocKey
  guide: (doc?:DocKey)=>void
  scope: string
  has: (role:string, global?:boolean)=>boolean
  prefs: Row
  prefer: (view:string,settings:Row)=>void
  open: (view:string,filter?:Row)=>void
  reload: ()=>void
}
export const Context=createContext<Workspace|null>(null)
export const useWorkspace=()=>useContext(Context)!

export function useLoad<T=Row>(method:string,input:Row={}){
  const {api}=useWorkspace()
  const {error}=useLocale()
  const [data,set]=useState<T>(),[issue,warn]=useState(''),[revision,change]=useState(0)
  const args=JSON.stringify(input)
  useEffect(()=>{
    let current=true
    warn('');set(undefined)
    api<T>(method,JSON.parse(args)).then(value=>{if(current)set(value)},e=>{if(current)warn(error(e))})
    return ()=>{current=false}
  },[method,args,api,revision])
  const refresh=useCallback(()=>change(i=>i+1),[])
  const state=issue?<p role="alert">{issue}</p>:!data?<LoaderCircle className="spin"/>:null
  return {data,state,refresh}
}

export function useAction(){
  const {error}=useLocale()
  const [busy,wait]=useState(false),[issue,warn]=useState('')
  const execute=async(task:()=>Promise<void>)=>{
    if(busy)return
    wait(true);warn('')
    try{await task()}catch(e){warn(error(e))}finally{wait(false)}
  }
  return {busy,execute,clear:()=>warn(''),alert:issue?<p role="alert">{issue}</p>:null}
}

export function Dialog({title,close,children,wide=false,doc}:{title:string,close:()=>void,children:ReactNode,wide?:boolean,doc?:DocKey}){
  const ref=useRef<HTMLDialogElement>(null)
  const {t}=useLocale()
  const {view}=useWorkspace()
  useEffect(()=>{const d=ref.current!;d.showModal();return ()=>d.close()},[])
  return <dialog ref={ref} aria-label={title} className={wide?'wide':''} onCancel={e=>{e.preventDefault();close()}}>
    <header className="row"><h2>{title}</h2><div className="pair dialogTools">
      <Documentation doc={doc??view}/><button className="icon plain" aria-label={t('close')} onClick={close}><X/></button>
    </div></header>
    <div className="dialogBody">{children}</div>
  </dialog>
}

export function Header({title,children}:{title:string,children?:ReactNode}){
  return <header className="row headline"><h1>{title}</h1><div className="actions">{children}</div></header>
}

export function CheckBox({name,value,onChange,disabled=false}:{name:string,value:boolean,onChange:(value:boolean)=>void,disabled?:boolean}){
  return <label className="check"><input type="checkbox" checked={!!value} disabled={disabled} onChange={e=>onChange(e.target.checked)}/>{name}</label>
}

export function Select({name,values,value,change,optional=false,disabled=false}:{
  name:string,values:(string|string[])[],value?:string,change:(name:string)=>void,optional?:boolean,disabled?:boolean
}){
  return <label>{name}<select required={!optional} disabled={disabled} value={value??''} onChange={e=>change(e.target.value)}>
    <option value="" disabled={!optional}>·</option>
    {values.map(item=>{const [key,label]=Array.isArray(item)?item:[item,item]
      return <option key={key} value={key}>{label}</option>})}
  </select></label>
}

export function Reorder({items,change,controls}:{items:string[],change:(list:string[])=>void,controls?:(key:string)=>ReactNode}){
  const {t}=useLocale()
  function move(i:number,by:number){
    const copy=[...items];copy.splice(i+by,0,...copy.splice(i,1));change(copy)
  }
  return <div>{items.map((key,i)=><Ordered key={key} index={i} count={items.length} move={(from,to)=>move(from,to-from)}>
    <div className="row orderLine">
    {controls?controls(key):<span>{t(key)}</span>}
    <div className="pair">
      <button className="icon" type="button" disabled={i===0} aria-label={t('up')+' '+t(key)} onClick={()=>move(i,-1)}><ChevronUp/></button>
      <button className="icon" type="button" disabled={i===items.length-1} aria-label={t('down')+' '+t(key)} onClick={()=>move(i,1)}><ChevronDown/></button>
    </div>
  </div></Ordered>)}</div>
}

export function Save({busy,label='save'}:{busy:boolean,label?:string}){
  const {t}=useLocale()
  return <div className="actions"><button type="submit" className="primary" disabled={busy}>
    {busy?<LoaderCircle className="spin"/>:<Check/>}{t(label)}</button></div>
}

export function Badge({status}:{status:string}){
  const {t}=useLocale()
  return <span className="status" data-state={status}>{t(status)}</span>
}

export function display(key:string,value:unknown,lang:string,t:(key:string)=>string,row?:Row):ReactNode {
  if(value==null)return '·'
  if(key==='operation'){
    const operation='audit.'+String(value)
    const label=t(operation)
    return label===operation?t(String(value)):label
  }
  if(key.endsWith('_id'))return String(value)
  if(key==='identity_key'&&typeof value==='string')return JSON.parse(value).join(' · ')
  if(key==='allowed_ips'&&Array.isArray(value))return value.length?value.map(ip=><div key={ip}><code>{ip}</code></div>):t('disabled')
  if(key==='destination'&&row?.channel==='network')return 'Duavia Network'
  if(key==='channel')return value==='https'?'HTTPS':value==='network'?'Duavia Network':value==='cloudflare'?t(value):row?.topic_arn?row.queue_url?'SNS → SQS':'Amazon SNS':'Amazon SQS'
  if(key==='status')return <Badge status={String(value)}/>
  if(['changes','relay'].includes(key)||typeof value==='boolean')return t(value?'yes':'no')
  if(typeof value==='number')return value.toLocaleString(lang)
  if(typeof value==='object')return JSON.stringify(value)
  if(key.endsWith('_at')||key==='valid_from'||key==='invite_until'){
    const time=String(value).replace(' ','T')
    return new Date(time.endsWith('Z')||/[+-]\d\d:\d\d$/.test(time)?time:time+'Z').toLocaleString(lang)
  }
  return ['direction','role','kind','result'].includes(key)?t(String(value)):String(value)
}
