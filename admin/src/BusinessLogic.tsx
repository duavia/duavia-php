import {Fragment,useState} from 'react'
import {Check,ChevronLeft,ChevronRight,ClipboardCheck,Pencil,RefreshCw,X} from 'lucide-react'
import {Dialog,Header,Save,Select,display,useAction,useLoad,useWorkspace} from './controls'
import {languages,useLocale} from './language'
import {businessLabels} from './businessLabels'
import type {Row} from './api'
import type {DocKey} from './Documentation'
import './records.css'

type Route={object_key:string,operation:string,mode:string,target?:string,route_id?:string}
type Options={routes:Route[],count:number,plugins:string[],procedures:boolean}
type Review={object_key:string,operation:string,request_id:string,external_id?:string,connection_key:string,created_at:string}
type Finish={close:()=>void,saved:()=>void}
const modeDocs:Record<string,DocKey>={sql:'sql',procedure:'procedure',rest:'internalRest',plugin:'plugin',manual:'review'}

function useBusinessLocale(){
  const locale=useLocale()
  const index=Object.keys(languages).indexOf(locale.lang)
  return {...locale,t:(key:string)=>businessLabels[key]?.[index]??locale.t(key)}
}

function Routing({row,options,close,saved}:Finish & {row:Route,options:Options}){
  const {t}=useBusinessLocale()
  const {api}=useWorkspace()
  const {busy,alert,execute}=useAction()
  const [mode,choose]=useState(row.mode)
  const [target,set]=useState(row.target??'')
  const [token,secret]=useState('')
  const modes=Object.keys(modeDocs).filter(m=>m!=='procedure'||options.procedures)
  const keep=mode==='rest'&&row.mode==='rest'&&row.target===target
  return <Dialog doc={modeDocs[mode]} title={row.object_key+' · '+t(row.operation)} close={()=>{if(!busy)close()}}>
    <form className="form" onSubmit={e=>{
      e.preventDefault()
      execute(async()=>{
        await api('businessSave',{...row,mode,target,token})
        saved()
      })
    }}>
      {alert}
      <Select name={t('businessWrite')} values={modes.map(m=>[m,t('business.'+m)])} value={mode} disabled={busy}
        change={next=>{choose(next);set(next===row.mode?row.target??'':'');secret('')}}/>
      {mode==='plugin'&&(options.plugins.length>0?
        <Select name={t('business.plugin')} values={options.plugins} value={target} change={set} disabled={busy}/>:
        <p className="quiet">{t('businessNoPlugins')}</p>)}
      {mode==='procedure'&&<label>{t('business.procedure')}<input required maxLength={129} value={target} disabled={busy}
        onChange={e=>set(e.target.value)}/></label>}
      {mode==='rest'&&<>
        <label>HTTPS<input required type="url" pattern="https://.+" maxLength={2048} value={target}
          onChange={e=>set(e.target.value)} disabled={busy}/></label>
        <label>{t(keep?'businessReplace':'businessToken')}<input required={!keep} autoComplete="new-password" type="password"
          value={token} maxLength={2048} onChange={e=>secret(e.target.value)} disabled={busy}/></label>
      </>}
      {(mode!=='plugin'||options.plugins.includes(target))&&<Save busy={busy}/>}
    </form>
  </Dialog>
}

function Decision({row,saved,close}:Finish & {row:Review}){
  const {t,lang}=useBusinessLocale()
  const {api}=useWorkspace()
  const {busy,alert,execute}=useAction()
  const {data,state}=useLoad<Record<string,Row>>('businessList',{request_id:row.request_id})
  const decide=(action:string)=>execute(async()=>{
    await api(action,{request_id:row.request_id})
    saved()
  })
  const sections=[['current','businessCurrent'],['data','businessProposed'],['expected','expected']]
  return <Dialog doc="review" title={row.object_key+' · '+t(row.operation)} close={()=>{if(!busy)close()}}>
    <div className="form">
      {alert}{state}
      <dl className="detail">{(['connection_key','external_id','request_id','created_at'] as const).map(key=>
        <Fragment key={key}><dt>{t(key)}</dt><dd>{display(key,row[key],lang,t)}</dd></Fragment>)}</dl>
      {data&&sections.map(([key,label])=>Object.keys(data[key]).length>0&&<div key={key}>
        <h3>{t(label)}</h3>
        <dl className="detail">{Object.entries(data[key]).map(([field,value])=>
          <Fragment key={field}><dt>{field}</dt><dd>{value===null?'NULL':String(value)}</dd></Fragment>)}</dl>
      </div>)}
      {data&&<div className="actions">
        <button disabled={busy} onClick={()=>decide('businessReject')}><X/>{t('businessReject')}</button>
        <button className="primary" disabled={busy} onClick={()=>decide('businessApprove')}><Check/>{t('businessApprove')}</button>
      </div>}
    </div>
  </Dialog>
}

export default function BusinessLogic(){
  const {t,lang}=useBusinessLocale()
  const [reviews,toggle]=useState(false)
  const [page,go]=useState(0)
  const [route,edit]=useState<Route>()
  const [request,review]=useState<Review>()
  const {data:result,state,refresh}=useLoad<Options & {reviews:Review[]}>('businessList',{reviews,page})
  const data=result&&(reviews?result.reviews:result.routes)?result:undefined
  const close=()=>{edit(undefined);review(undefined)}
  const saved=()=>{
    if(reviews&&page&&data?.reviews.length===1)go(page-1)
    else refresh()
    close()
  }
  const columns=reviews?['object_key','operation','connection_key','created_at']:['object_key','operation','businessWrite']
  return <div className="form">
    <Header title={t('businessLogic')}>
      <button className="icon" aria-label={t('refresh')} onClick={refresh}><RefreshCw/></button>
      <button onClick={()=>{toggle(!reviews);go(0)}}><ClipboardCheck/>
        {reviews?t('businessRules'):t('businessReviews')+(data?' · '+data.count:'')}</button>
    </Header>
    {state}
    {data&&<section className="panel records">
      <div className="tablePane" tabIndex={0}><table aria-label={t(reviews?'businessReviews':'businessRules')}>
        <thead><tr>{columns.map(k=><th key={k} className="toolbar">{t(k)}</th>)}
          <th className="tailCell">{t(reviews?'details':'edit')}</th></tr></thead>
        <tbody>{reviews?data.reviews.map(r=><tr key={r.request_id} onClick={()=>review(r)}>
          <td>{r.object_key}</td><td>{t(r.operation)}</td><td>{r.connection_key}</td>
          <td>{display('created_at',r.created_at,lang,t)}</td>
          <td className="tailCell"><button className="icon plain" aria-label={t('details')+' '+r.request_id}><ChevronRight/></button></td>
        </tr>):data.routes.map(r=><tr key={r.object_key+'.'+r.operation} onClick={()=>edit(r)}>
          <td>{r.object_key}</td><td>{t(r.operation)}</td><td>{t('business.'+r.mode)}</td>
          <td className="tailCell"><button className="icon plain" aria-label={t('edit')+' '+r.object_key+' '+t(r.operation)}><Pencil/></button></td>
        </tr>)}</tbody>
      </table></div>
      {(reviews?data.reviews:data.routes).length===0&&<p className="quiet">{t('empty')}</p>}
      {reviews&&(page>0||data.count>25)&&<div className="row toolbar"><span>{t('page')} {page+1}</span><div className="pair">
        <button className="icon" disabled={!page} aria-label={t('back')} onClick={()=>go(page-1)}><ChevronLeft/></button>
        <button className="icon" disabled={(page+1)*25>=data.count} aria-label={t('next')} onClick={()=>go(page+1)}><ChevronRight/></button>
      </div></div>}
    </section>}
    {data&&route&&<Routing row={route} options={data} close={close} saved={saved}/>}
    {request&&<Decision row={request} close={close} saved={saved}/>}
  </div>
}
