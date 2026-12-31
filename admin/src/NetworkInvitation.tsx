import {useEffect,useState} from 'react'
import {Clock3,Download,FileUp,MailPlus,SlidersHorizontal} from 'lucide-react'
import {Dialog,Save,useAction,useLoad} from './controls'
import {useLocale} from './language'
import {Actions,Company,Contract,Invitation,Peer,Policy,Status,reserved,useNetwork} from './networkModel'
import {CompanyName,ConnectionChoice,Routes,useConnection} from './NetworkControls'
import {ContractView} from './NetworkContracts'
import {Review} from './NetworkReview'

type Props=Actions&{status:Status,recipient?:Company,importing:boolean}

function GrantPreview({id,policy,choose,grant,importing,disabled}:{
  id:string,policy:Policy,choose:(key:Policy)=>void,grant:()=>void,importing:boolean,disabled:boolean
}){
  const {t}=useLocale()
  const {state,data}=useLoad<Contract>('network',{op:'contract',connection:id})
  return <>
    {state}
    {data&&<ContractView value={data} title={t('dn.localContract')}/>}
    <button className="dn-permissions" type="button" onClick={grant}>
      <SlidersHorizontal/>{t('dn.addPermission')}
    </button>
    {data&&(importing?<Save busy={disabled} label="dn.preview"/>:<>
      <Routes value={policy} set={choose}/>
      <div className="actions">
        <span className="pair muted"><Clock3 size={15}/>{t('dn.valid')}</span>
        <button type="submit" className="primary"><MailPlus/>{t('dn.generate')}</button>
      </div>
    </>)}
  </>
}

function DownloadFile({invitation,close}:{invitation:Invitation,close:()=>void}){
  const {t,lang}=useLocale()
  const [url,set]=useState('')
  useEffect(()=>{
    const file=new Blob([JSON.stringify(invitation)],{type:'application/json'})
    const ref=URL.createObjectURL(file)
    set(ref)
    return ()=>URL.revokeObjectURL(ref)
  },[invitation])
  return <Dialog doc="invitation" title={t('dn.ready')} close={close}>
    <div className="form dn">
      <div className="dn-finish">
        <MailPlus/>
        <h3>{invitation.name}</h3>
        <span>{t('invite_until')} · {new Date(invitation.expires*1000).toLocaleString(lang)}</span>
      </div>
      {url&&<a className="primary" href={url} download="invitation.duavia"><Download/>{t('dn.download')}</a>}
    </div>
  </Dialog>
}

async function parseFile(file:File){
  if(!file.name.toLowerCase().endsWith('.duavia')||!file.size||file.size>512*1024)throw Error('dn.fileError')
  try{
    const value=JSON.parse(await file.text())
    if(!value?.id||!value.code||!value.signature||!value.contract)throw Error()
    return value as Invitation
  }catch{throw Error('dn.fileError')}
}

export function Invite({status,recipient,importing,close,saved}:Props){
  const request=useNetwork()
  const {t}=useLocale()
  const {execute,alert,busy,clear}=useAction()
  const [sent,ready]=useState<Invitation>()
  const {id:connection,select,editor,add,grant}=useConnection()
  const [policy,set]=useState<Policy>('automatic')
  const [file,read]=useState<File>()
  const [preview,review]=useState<{peer:Peer,invitation:Invitation}>()
  const unavailable=reserved(status)
  if(editor)return editor
  if(sent)return <DownloadFile invitation={sent} close={()=>saved()}/>
  if(preview)return <Review {...preview} connection={connection} close={close} saved={saved} back={()=>review(undefined)}/>
  return <Dialog doc="invitation" wide title={t(importing?'dn.import':'dn.invite')} close={()=>{if(!busy)close()}}>
    <form className="form dn" inert={busy} onChange={clear} onSubmit={event=>{
      event.preventDefault()
      if(!connection||busy||unavailable.includes(connection))return
      execute(async()=>{
        if(importing){
          if(!file)throw Error('dn.fileError')
          const invitation=await parseFile(file)
          const peer=await request<Peer>('preview',{invitation,connection})
          review({invitation,peer})
        }else ready(await request<Invitation>('invite',{connection,policy,to:recipient?.id}))
      })
    }}>
      {recipient&&<CompanyName item={recipient}/>}
      {importing&&<label className="dn-upload">
        <FileUp/><span>{file?.name||t('dn.file')}</span>
        <input type="file" accept=".duavia" aria-label={t('dn.file')} onChange={e=>read(e.target.files?.[0])}/>
      </label>}
      <ConnectionChoice id={connection} select={select} add={add} unavailable={unavailable}/>
      {alert}
      {connection&&<GrantPreview key={connection} id={connection} policy={policy} choose={set}
        grant={grant} importing={importing} disabled={busy||!file}/>}
    </form>
  </Dialog>
}
