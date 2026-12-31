import {useCallback,useEffect,useRef,useState} from 'react'
import {Row} from './api'
import {useWorkspace} from './controls'
import {useLocale} from './language'

export type Policy='direct'|'automatic'|'relay'
export type Company={id:string,name:string,domain:string,verified:boolean}
export type Field={key:string,type:string}
type Grants=Record<string,string[]>
export type Entity={key:string,fields:Field[],inbound:Grants,outbound:Grants}
export type Contract={name:string,objects:Entity[]}
export type Mapping={source:string,target:string,fields:Record<string,string>}
export type Peer=Company&{
  review?:string
  connection:string,policy:Policy,approved:boolean,error?:string
  state:'pending'|'waiting'|'connecting'|'direct'|'relay'|'offline'|'review'|'rejected'
  local:Contract,remote:Contract,mappings:Mapping[]
}
export type Ticket={code:string,connection:string,expires:number,policy:Policy,to?:string}
export type Invitation=Omit<Ticket,'connection'>&Omit<Company,'verified'>&{
  coordinator:string,signature:string,contract:Contract,version:number
}
export type Status=Company&{
  listed:boolean,coordinator:string,online:boolean,tokenSet:boolean
  peers:Peer[],invites:Ticket[],directory:Company[]
}
export type Actions={close:()=>void,saved:(data?:Status)=>void}
export type NetworkConnection={connection_id:string,connection_key:string}

export function reserved(status:Status,except=''){
  return [...(status.peers||[]).filter(p=>p.id!==except).map(p=>p.connection),
    ...(status.invites||[]).filter(i=>i.expires*1000>Date.now()).map(i=>i.connection)]
}

export function useNetwork(){
  const {api}=useWorkspace()
  return useCallback(<T=Status>(op:string,args:Row={})=>api<T>('network',{...args,op}),[api])
}

export function useStatus(){
  const request=useNetwork()
  const {scope}=useWorkspace()
  const {error,lang}=useLocale()
  const [data,set]=useState<Status>(),[issue,warn]=useState('')
  const [live,connected]=useState(false),[busy,loading]=useState(false)
  const reload=useRef<(directory?:boolean)=>void>(()=>{})
  const latest=useRef(0)
  function changed(next?:Status){
    latest.current++
    if(next){set(next);warn('')}
    else reload.current()
  }
  useEffect(()=>{
    let active=true,running=false,queued=false,search=false
    async function refresh(directory=false){
      search=search||directory
      if(running){queued=true;return}
      running=true;loading(true)
      do{
        queued=false
        const revision=latest.current,op=search?'directory':'status'
        search=false
        try{
          const next=await request(op)
          if(active&&latest.current===revision){set(next);warn('')}
        }catch(e){if(active&&latest.current===revision)warn(error(e))}
      }while(active&&queued)
      running=false
      if(active)loading(false)
    }
    reload.current=refresh
    refresh()
    const stream=new EventSource('/admin/service/events?scope='+encodeURIComponent(scope))
    const update=()=>refresh()
    stream.onopen=()=>{connected(true);update()}
    stream.onerror=()=>connected(false)
    stream.onmessage=update
    stream.addEventListener('changed',update)
    return ()=>{active=false;stream.close()}
  },[request,scope,lang])
  return {data,issue,changed,busy,live,refresh:(directory=false)=>reload.current(directory)}
}
