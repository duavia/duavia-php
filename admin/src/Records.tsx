import {useLayoutEffect,useState,useRef} from "react"
import {ChevronLeft,ChevronRight,ArrowDown,ArrowUp,Plus,Columns3,Filter,RefreshCw,MoreHorizontal} from "lucide-react"
import {Header,CheckBox,Dialog,Reorder,Select,Save,useWorkspace,useLoad,useAction,display} from "./controls"
import {useLocale} from "./language"
import {Row} from "./api"
import {Detail,Editor} from "./Editor"
import {Designer} from "./Designer"
import "./records.css"

interface List {columns:string[],rows:Row[],more:boolean}
const filterable=['object_key','connection_id','connection_key','channel','status','operation','correlation_id','external_id','event_id',
  'request_id','delivery_id','credential_id','batch_id','login','actor','scope_key','kind','resource','plan_id','direction']
const editable=['objects','connections','credentials','permissions','access','identities','scopes']

type Pair={connection_id:string,connection_key:string,object_key:string}
function InitialExport({close,started}:{close:()=>void,started:(batch:string)=>void}){
  const {t}=useLocale()
  const {api}=useWorkspace()
  const {data,state,refresh}=useLoad<{items:Pair[]}>('initialOptions')
  const {execute,busy,alert}=useAction()
  const [index,choose]=useState('')
  const selected=index?data?.items[Number(index)]:undefined
  return <Dialog title={t('initialExport')} close={()=>{if(!busy)close()}}>
    <form className="form" onSubmit={e=>{
      e.preventDefault()
      if(!selected||busy)return
      execute(async()=>{
        const {connection_id,object_key}=selected
        try{
          const result=await api<{batch_id:string}>('initialExport',{connection_id,object_key})
          started(result.batch_id)
        }catch(error){
          choose('');refresh();throw error
        }
      })
    }}>
      {state}
      {alert}
      {data&&(!data.items.length?<p className="quiet">{t('noInitialExport')}</p>:<>
        <Select name={t('connection_key')+' · '+t('object_key')} value={index} change={choose} disabled={busy}
          values={data.items.map((item,i)=>[String(i),item.connection_key+' · '+item.object_key])}/>
        {selected&&<Save busy={busy} label="confirmInitialExport"/>}
      </>)}
    </form>
  </Dialog>
}

export function Records({view,initial}:{view:string,initial:Row}){
  const {prefs,prefer,has}=useWorkspace()
  const {t,lang}=useLocale()
  const [sort,order]=useState<Row>({}),[page,go]=useState(0),[filters,filter]=useState(initial)
  const {data,state,refresh}=useLoad<List>('list',{view,page,filters,...sort})
  const [popup,show]=useState('')
  const [batch,highlight]=useState('')
  const canStart=view==='exports'&&has('Admin')
  const [selection,select]=useState<Row>({})
  const pane=useRef<HTMLDivElement>(null)
  const scroll=useRef([0,0,0])
  const columns=data?.columns||[]
  const pref=prefs[view]||{}
  const arranged=[...new Set<string>([...(pref.order||[]),...columns])].filter(k=>columns.includes(k))
  const visible=arranged.filter((key,i)=>pref.visible?.[key]??i<6)
  const designer=popup==='editor'&&view==='objects'
  const edit=view==='objects'?has('Designer',true):view==='identities'?has('Designer'):has('Admin')
  const remember=()=>{
    if(pane.current) scroll.current=[pane.current.scrollTop,pane.current.scrollLeft,pane.current.closest('main')!.scrollTop]
  }
  const pageTo=(index:number)=>{
    scroll.current=[0,pane.current?.scrollLeft||0,0]
    go(index)
  }
  useLayoutEffect(()=>{
    const el=pane.current
    if(el){el.scrollTo(scroll.current[1],scroll.current[0]);el.closest('main')!.scrollTo(0,scroll.current[2])}
  },[designer,data])
  const close=()=>show('')
  const saved=()=>{close();refresh()}
  const open=(action:string,row:Row={})=>{remember();select(row);show(action)}
  const update=(patch:Row)=>prefer(view,{...pref,...patch})
  const keys=filterable.filter(k=>columns.includes(k))
  if(columns.includes('connection_id')&&!keys.includes('channel'))keys.push('channel')
  if(designer)return <Designer selected={selection} close={saved}/>
  return <div className="form">
    <Header title={t(view)}>
      <button className="icon" aria-label={t('refresh')} onClick={()=>{remember();refresh()}}><RefreshCw/></button>
      {canStart&&<button className="primary" onClick={()=>open('initial')}><Plus/>{t('initialExport')}</button>}
      {editable.includes(view)&&edit&&<button className="primary" onClick={()=>open('editor')}><Plus/>{t('new')}</button>}
    </Header>
    {state}
    {data&&<section className="panel records">
      <div className="row toolbar">
        <button onClick={()=>open('filter')}><Filter/>{t('filters')}{Object.keys(filters).length?' · '+Object.keys(filters).length:''}</button>
        <button onClick={()=>open('columns')}><Columns3/>{t('columns')}</button>
      </div>
      <div className="tablePane" tabIndex={0} ref={pane}>
        <table aria-label={t(view)}>
          <thead><tr>{visible.map(k=><th key={k} aria-sort={sort.sort!==k?'none':sort.asc?'ascending':'descending'}>
            <button disabled={k==='sessions'} style={{width:pref.width?.[k]||168}} onClick={()=>{order({sort:k,asc:k!==sort.sort||!sort.asc});pageTo(0)}}>
              {t(k)}{sort.sort===k&&(sort.asc?<ArrowUp/>:<ArrowDown/>)}</button></th>)}
            <th className="tailCell">{t('details')}</th></tr></thead>
          <tbody>{data.rows.map((r,i)=><tr key={i} data-started={!!batch&&batch===r.batch_id} onClick={()=>open('detail',r)}>
            {visible.map(k=><td key={k} style={{maxWidth:pref.width?.[k]||168}}>{display(k,r[k],lang,t,r)}</td>)}
            <td className="tailCell"><button className="icon plain" aria-label={t('details')+' '+(i+1)}><MoreHorizontal/></button></td>
          </tr>)}</tbody>
        </table>
      </div>
      {!data.rows.length&&<p className="quiet">{t('empty')}</p>}
      <div className="row toolbar"><span>{t('page')} {page+1}</span><div className="pair">
        <button className="icon" disabled={page===0} aria-label={t('back')} onClick={()=>pageTo(page-1)}><ChevronLeft/></button>
        <button className="icon" disabled={!data.more} aria-label={t('next')} onClick={()=>pageTo(page+1)}><ChevronRight/></button></div></div>
    </section>}
    {popup==='filter'&&<Dialog doc="listFilters" title={t('filters')} close={close} wide>
      <form className="form" onSubmit={e=>{
        e.preventDefault();const criteria:Row={}
        new FormData(e.currentTarget).forEach((value,k)=>{
          if(value)criteria[k]=['from','to'].includes(k)?new Date(String(value)).toISOString():value
        })
        filter(criteria);pageTo(0);close()
      }}>
        <div className="grid2">{keys.map(k=>{
          const choices=k==='channel'?['https','aws','cloudflare','network']:k==='status'&&view==='deliveries'?
            ['pending','queued','processing','retry','failed','blocked','abandoned','accepted','published']:null
          return <label key={k}>{t(k)}{choices?<select name={k} defaultValue={filters[k]}>
            <option value="">·</option>{choices.map(v=><option key={v} value={v}>{v==='https'?'HTTPS':t(v)}</option>)}
          </select>:<input name={k} defaultValue={filters[k]}/>}</label>
        })}
          {columns.includes('created_at')&&['from','to'].map(k=>{
            const d=filters[k]&&new Date(filters[k])
            return <label key={k}>{t(k)}<input type="datetime-local" name={k}
              defaultValue={d?new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16):''}/></label>
          })}</div>
        <div className="actions"><button type="button" onClick={()=>{filter({});pageTo(0);close()}}>{t('reset')}</button>
          <button className="primary">{t('filter')}</button></div>
      </form></Dialog>}
    {popup==='columns'&&<Dialog doc="columns" title={t('columns')} close={close}>
      <Reorder items={arranged} change={list=>update({order:list,visible:Object.fromEntries(columns.map(k=>[k,visible.includes(k)]))})}
        controls={key=><>
          <CheckBox name={t(key)} value={visible.includes(key)} disabled={visible.length===1&&visible.includes(key)}
            onChange={v=>update({visible:{...pref.visible,[key]:v}})}/>
          <input type="range" min={110} max={450} aria-label={t('width')+' '+t(key)} defaultValue={pref.width?.[key]||168}
            onPointerUp={e=>update({width:{...pref.width,[key]:+e.currentTarget.value}})}
            onKeyUp={e=>update({width:{...pref.width,[key]:+e.currentTarget.value}})}/>
        </>}/></Dialog>}
    {popup==='detail'&&<Detail view={view} row={selection} edit={edit} close={close} saved={saved} open={()=>open('editor',selection)}/>}
    {popup==='editor'&&<Editor view={view} row={selection} close={close} saved={saved}
      connection={['credentials','permissions'].includes(view)?filters.connection_id:undefined}/>}
    {canStart&&popup==='initial'&&<InitialExport close={close} started={id=>{
      scroll.current=[0,0,0];go(0);filter({});order({});highlight(id);saved()
    }}/>}
  </div>
}
