import {useState} from 'react'
import {ArrowLeft,ArrowRight,Check,ChevronRight,Clock3,FlaskConical,LoaderCircle,Sparkles} from 'lucide-react'
import {Dialog,useAction,useLoad} from './controls'
import {useLocale} from './language'
import {CompanyName,Routes} from './NetworkControls'
import {ContractView,FieldMapping,receives} from './NetworkContracts'
import {NetworkSimulation} from './NetworkSimulation'
import {useSimulationText} from './SimulationLabels'
import {Actions,Invitation,Mapping,Peer,Policy,useNetwork} from './networkModel'

type Props=Actions&{peer:Peer,invitation?:Invitation,connection:string,back:()=>void}

export function Review({peer,invitation,connection,close,saved,back}:Props){
  const {lang}=useLocale()
  const t=useSimulationText()
  const request=useNetwork()
  const {execute,busy,alert,clear}=useAction()
  const {data:ai}=useLoad<{connected:boolean,provider?:string}>('aiSettings')
  const [maps,set]=useState<Mapping[]>(peer.mappings||[])
  const [selected,edit]=useState('')
  const [simulating,simulate]=useState(false)
  const [policy,setPolicy]=useState<Policy>(peer.policy||'automatic')
  const remote=(peer.remote?.objects||[]).filter(o=>Object.keys(o.outbound||{}).length)
  const local=peer.local?.objects||[]
  const src=remote.find(o=>o.key===selected)
  const matches=(source:string)=>maps.find(m=>m.source===source)
  const reference=invitation?{connection,invitation}:{id:peer.id}
  const mappings=maps.map(m=>({...m,fields:{...m.fields,id:'id'}}))
  const submit=()=>execute(async()=>{
    const result=invitation?await request('accept',{...reference,policy,mappings}):
      await request('map',{...reference,mappings,review:peer.review})
    saved(result)
  })
  const suggest=()=>execute(async()=>{
    const result=await request<{mappings:Mapping[]}>('suggest',reference)
    if(!result.mappings?.length)throw Error('dn.noSuggestion')
    set(result.mappings)
  })
  if(simulating)return <NetworkSimulation peer={peer} mappings={mappings} reference={reference} back={()=>simulate(false)}/>
  if(src)return <FieldMapping source={src} targets={local.filter(obj=>receives(obj,src))}
    mapping={matches(selected)} close={()=>edit('')} save={choice=>{
      const next=maps.filter(m=>m.source!==selected)
      set(choice?[...next,choice]:next)
      edit('')
    }}/>
  return <Dialog doc="networkReview" wide title={t(invitation?'dn.preview':'dn.compare')} close={()=>{if(!busy)close()}}>
    <div className="form dn" inert={busy}>
      <div className="row">
        <CompanyName item={peer}/>
        {invitation&&<small className="pair muted"><Clock3 size={15}/>{t('expires_at')} {new Date(invitation.expires*1000).toLocaleString(lang)}</small>}
      </div>
      <code className="dn-id">{peer.id}</code>
      {invitation&&<div className="row dn-key"><code>{invitation.coordinator}</code>
        <span className="pair success"><Check size={16}/>v{invitation.version} · {t('dn.compatible')}</span></div>}
      <div className="grid2">
        <ContractView title={t('dn.remoteContract')} value={peer.remote}/>
        <ContractView title={t('dn.localContract')} value={peer.local}/>
      </div>
      {!!remote.length&&<div className="dn-list">
        <div className="row"><h3>{t('dn.mapping')} · {maps.length}/{remote.length}</h3>
          {ai?.connected&&(!ai.provider||ai.provider==='OpenAI')&&local.length>0&&<button type="button" onClick={suggest} disabled={busy}>
            <Sparkles/>{t('dn.suggest')}</button>}
        </div>
        {remote.map(item=>{
          const map=matches(item.key)
          const allowed=local.some(obj=>receives(obj,item))
          return <button key={item.key} className="dn-route" disabled={!allowed} type="button" onClick={()=>{clear();edit(item.key)}}>
            <span>{item.key}</span><ArrowRight/>
            <span>{map?.target||t(allowed?'dn.chooseTarget':'dn.noTarget')}</span>
            <small>{map&&Object.keys(map.fields).length+' '+t('fields')}</small>
            <ChevronRight/>
          </button>
        })}
      </div>}
      {invitation&&<Routes value={policy} set={setPolicy}/>}
      {alert}
      <div className="actions">
        <button type="button" onClick={back}><ArrowLeft/>{t('back')}</button>
        {!!mappings.length&&<button type="button" onClick={()=>simulate(true)}><FlaskConical/>{t('simulate')}</button>}
        <button type="button" className="primary" onClick={submit} disabled={busy}>
          {busy?<LoaderCircle className="spin"/>:<Check/>}{t(invitation?'dn.accept':'dn.approveMaps')}
        </button>
      </div>
    </div>
  </Dialog>
}
