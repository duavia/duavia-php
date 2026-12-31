import {useEffect,useRef,useState} from 'react'
import type {Row} from './api'
import type {Ownership} from './proposal'
import {Dialog,useAction,useWorkspace} from './controls'
import {useLocale} from './language'
import {PartnerCredentials,PartnerPlan,PartnerSuccess} from './Partner'

interface FlowProps{
  partner:string
  ownership:Ownership
  definition:Row
  back:()=>void
  close:()=>void
  finish:()=>void
}

export function PartnerFlow({partner,ownership,definition,back,close,finish}:FlowProps){
  const {t}=useLocale()
  const {api}=useWorkspace()
  const {execute,busy,alert}=useAction()
  const [plan,review]=useState<Row>()
  const [result,done]=useState<Row>()
  const login=useRef<{user:string,password:string}|null>(null)
  const pending=useRef(false)
  const mounted=useRef(true)
  useEffect(()=>{
    mounted.current=true
    return ()=>{mounted.current=false;login.current=null}
  },[])
  const exit=(leave:()=>void)=>()=>{
    if(pending.current||busy)return
    login.current=null
    leave()
  }
  function perform(task:()=>Promise<void>){
    if(pending.current||busy)return
    pending.current=true
    void execute(task).finally(()=>{pending.current=false})
  }
  function prepare(user:string,password:string){
    perform(async()=>{
      const next=await api('partnerPlan',{partner,ownership,definition,user,password})
      if(!mounted.current)return
      const expected:string[]=definition.operations.read.fields
      if(!next?.ticket||next.partner!==partner||next.object_key!==definition.key||!Array.isArray(next.fields)||
        next.fields.length!==expected.length||!expected.every(field=>next.fields.includes(field))){
        throw Error('partner-changed')
      }
      const rule=next.ownership
      if(rule?.mode!==ownership.mode||rule.source!==ownership.source||rule.lookup!==ownership.lookup||
        (rule.mode==='own'?(typeof rule.value!=='string'||!rule.value.trim()||!rule.lookup&&rule.value!==partner):
          rule.mode!=='all'||rule.value!==undefined))throw Error('partner-owner')
      login.current={user,password}
      review(next)
    })
  }
  function approve(){
    perform(async()=>{
      if(!plan||!login.current)throw Error('partner-expired')
      const body={ticket:plan.ticket,object_key:plan.object_key,confirmed:true,...login.current}
      login.current=null
      try{
        done(await api('partnerApply',body))
      }finally{
        review(undefined)
      }
    })
  }
  const title=result?'partnerSuccess':plan?'partnerPlan':'partnerCredentials'
  const controls={busy,alert,onBack:exit(back)}
  return <Dialog doc={result?'inboundCredential':'partnerPlan'} key={title} title={t(title)} wide={!!(result||plan)} close={exit(result?finish:close)}>
    {result?<PartnerSuccess result={result} close={exit(finish)}/>:
      plan?<PartnerPlan {...controls} plan={plan} onApprove={approve}/>:
      <PartnerCredentials {...controls} partner={partner} definition={definition} onPrepare={prepare}/>}
  </Dialog>
}
