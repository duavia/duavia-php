import {useState} from 'react'
import {ArrowLeft,Check,ChevronRight,GitCompareArrows,ShieldOff,SlidersHorizontal} from 'lucide-react'
import {Dialog,Save,useAction,useLoad,useWorkspace} from './controls'
import {useLocale} from './language'
import {Actions,Contract,Peer,Policy,Status,Ticket,reserved,useNetwork} from './networkModel'
import {CompanyName,ConnectionChoice,Routes,State,useConnection} from './NetworkControls'
import {ContractView} from './NetworkContracts'
import {Review} from './NetworkReview'

function Offer({id}:{id:string}){
  const {data,state}=useLoad<Contract>('network',{op:'contract',connection:id})
  const {t}=useLocale()
  return state||<ContractView value={data!} title={t('dn.localContract')}/>
}

export function Partner({peer,status,close,saved}:Actions&{peer:Peer,status:Status}){
  const {t,error}=useLocale()
  const {open}=useWorkspace()
  const request=useNetwork()
  const {busy,alert,execute,clear}=useAction()
  const [view,set]=useState('details')
  const [policy,choose]=useState<Policy>(peer.policy||'automatic')
  const {id:connection,select,editor,add,grant}=useConnection(peer.connection)
  const pending=peer.state==='pending'
  const edit=(value:string)=>{clear();set(value)}
  const back=()=>edit('details')
  const canMap=!!peer.local?.name&&!!peer.remote?.name&&peer.state!=='waiting'&&peer.state!=='rejected'
  const id=peer.id
  const unavailable=reserved(status,id)
  const approve=()=>execute(async()=>saved(await request('approve',{id,connection,policy})))
  if(editor)return editor
  if(view==='review'&&canMap)return <Review key={peer.review}
    peer={peer} connection={peer.connection} back={back} close={close} saved={saved}/>
  if(view==='revoke')return <Dialog doc="networkRevoke" title={t('dn.revoke')} close={()=>{if(!busy)back()}}>
    <form className="form dn" onSubmit={event=>{
      event.preventDefault()
      execute(async()=>saved(await request('revoke',{id})))
    }}>
      <CompanyName item={peer}/>
      <p>{t('dn.confirmRevoke')}</p>
      {alert}<Save busy={busy} label="dn.revoke"/>
    </form>
  </Dialog>
  if(view==='policy')return <Dialog doc="routes" title={t('dn.route')} close={()=>{if(!busy)back()}}>
    <form className="form dn" inert={busy} onSubmit={event=>{
      event.preventDefault()
      execute(async()=>saved(await request('policy',{id,policy})))
    }}>
      <CompanyName item={peer}/>
      <Routes value={policy} set={choose}/>
      {alert}<Save busy={busy||policy===peer.policy}/>
    </form>
  </Dialog>
  return <Dialog doc={pending?'invitation':'networkDelivery'} wide title={t(pending?'dn.request':'dn.partner')} close={()=>{if(!busy)close()}}>
    <div className="form dn" inert={busy}>
      <div className="row"><CompanyName item={peer}/><State value={peer.state}/></div>
      <code className="dn-id">{peer.id}</code>
      {peer.error&&<p role="alert">{error(new Error(peer.error))}</p>}
      {pending?<div className="form">
        <ConnectionChoice id={connection} select={select} add={add} unavailable={unavailable}/>
        {connection&&<Offer key={connection} id={connection}/>}
        {connection&&<button type="button" className="dn-permissions" onClick={grant}><SlidersHorizontal/>{t('dn.addPermission')}</button>}
        <Routes value={policy} set={choose}/>
      </div>:<>
        <div className="dn-list">
          {peer.connection&&<button className="dn-link" onClick={()=>open('permissions',{connection_id:peer.connection})}>
            <SlidersHorizontal/><span>{t('permissions')}</span><strong>{peer.local?.name||peer.connection}</strong><ChevronRight/>
          </button>}
          {peer.state!=='rejected'&&<button className="dn-link" onClick={()=>{choose(peer.policy);edit('policy')}}>
            <GitCompareArrows/><span>{t('dn.route')}</span><strong>{t('dn.policy.'+peer.policy)}</strong><ChevronRight/>
          </button>}
        </div>
        {canMap&&<div className="grid2">
          <ContractView title={t('dn.remoteContract')} value={peer.remote}/>
          <ContractView title={t('dn.localContract')} value={peer.local}/>
        </div>}
      </>}
      {alert}
      <div className="actions">
        <button type="button" className="dn-danger" onClick={()=>edit('revoke')}><ShieldOff/>{t('dn.revoke')}</button>
        {pending?<button className="primary" disabled={!connection||busy} onClick={approve}><Check/>{t('dn.approve')}</button>:
          canMap&&<button className="primary" onClick={()=>edit('review')}>
            <GitCompareArrows/>{t(peer.state==='review'?'dn.review':'dn.compare')}
          </button>}
      </div>
    </div>
  </Dialog>
}

export function CancelInvite({ticket,close,saved}:Actions&{ticket:Ticket}){
  const {t,lang}=useLocale()
  const request=useNetwork()
  const {execute,busy,alert}=useAction()
  return <Dialog doc="invitation" title={t('dn.cancel')} close={()=>{if(!busy)close()}}>
    <form className="form dn" inert={busy} onSubmit={event=>{
      event.preventDefault()
      execute(async()=>saved(await request('cancel',{code:ticket.code})))
    }}>
      <strong>{ticket.connection}</strong>
      <span>{t('expires_at')} · {new Date(ticket.expires*1000).toLocaleString(lang)}</span>
      {alert}
      <div className="actions">
        <button type="button" onClick={close}><ArrowLeft/>{t('back')}</button>
        <button type="submit" className="primary">{t('dn.cancel')}</button>
      </div>
    </form>
  </Dialog>
}
