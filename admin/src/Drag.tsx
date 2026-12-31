import {ReactNode,useRef,useState,PointerEvent} from "react"
import {ArrowRight,GripVertical,Plus,Move,Trash2} from "lucide-react"
import {useLocale} from "./language"
import "./drag.css"

interface BoardProps{
  choices:string[]
  zones:string[]
  send:(from:string,to:string)=>void
  label:(value:string)=>string
  from:string
  to:string
  selected?:string[]
  remove?:(item:string)=>void
  targetField?:(zone:string,assign:()=>void,picked:string)=>ReactNode
}

type Gesture={x:number,y:number,id:number,from:string}
export function Board({choices,zones,send,label,from,to,selected=[],remove,targetField}:BoardProps){
  const [picked,choose]=useState(''),[over,hover]=useState('')
  const [query,filter]=useState('')
  const gesture=useRef<Gesture|null>(null),moved=useRef(false),board=useRef<HTMLDivElement>(null)
  const {t}=useLocale()
  const available=choices.filter(v=>!selected.includes(v))
  const visible=available.filter(k=>label(k).toLocaleLowerCase().includes(query.toLocaleLowerCase()))
  function drop(key:string,zone:string){
    if(key&&zone&&available.includes(key)&&zones.includes(zone)){
      send(key,zone);choose('');hover('')
    }
  }
  function start(e:PointerEvent<HTMLButtonElement>,item:string){
    if(!e.isPrimary||e.button!==0)return
    moved.current=false
    gesture.current={x:e.clientX,y:e.clientY,id:e.pointerId,from:item}
    e.currentTarget.setPointerCapture(e.pointerId)
  }
  function target(e:PointerEvent){
    const hit=document.elementFromPoint(e.clientX,e.clientY)?.closest<HTMLElement>('[data-drop]')
    return hit&&board.current?.contains(hit)?hit.dataset.drop||'':''
  }
  function drag(e:PointerEvent<HTMLButtonElement>){
    const g=gesture.current
    if(!g||e.pointerId!==g.id)return
    const dx=e.clientX-g.x,dy=e.clientY-g.y
    if(!moved.current&&Math.hypot(dx,dy)<6)return
    moved.current=true
    e.currentTarget.style.transform='translate('+dx+'px,'+dy+'px)'
    e.currentTarget.classList.add('floating')
    hover(target(e))
  }
  function reset(e:PointerEvent<HTMLButtonElement>){
    e.currentTarget.classList.remove('floating')
    e.currentTarget.style.transform=''
    gesture.current=null
    hover('')
  }
  function end(e:PointerEvent<HTMLButtonElement>){
    const g=gesture.current
    if(!g||e.pointerId!==g.id)return
    const zone=target(e)
    reset(e)
    if(moved.current)drop(g.from,zone)
  }
  return <div className="board" ref={board}>
    <div className="palette">
      <h3 className="pair"><Move size={16}/>{from}</h3>
      {(choices.length>7||query)&&<input type="search" aria-label={t('filter')} placeholder={t('filter')} value={query} onChange={e=>filter(e.target.value)}/>}
      <div className="chips">
        {visible.map(k=><button type="button" className="chip" key={k} aria-pressed={picked===k}
          onPointerDown={e=>start(e,k)} onPointerMove={drag} onPointerUp={end} onPointerCancel={reset}
          onClick={e=>{
            if(moved.current&&e.detail){moved.current=false;return}
            if(zones.length===1&&!targetField)drop(k,zones[0])
            else choose(k===picked?'':k)
          }}><GripVertical/><span>{label(k)}</span></button>)}
        {!visible.length&&<span className="muted">{t('empty')}</span>}
      </div>
    </div>
    <ArrowRight className="transfer"/>
    <div className="dropArea"><h3>{to}</h3>
      {zones.map(zone=>targetField?<div key={zone} data-drop={zone} data-over={over===zone}>
        {targetField(zone,()=>drop(picked,zone),picked)}
      </div>:<button className="drop" type="button" key={zone} data-drop={zone}
        data-over={over===zone||!!picked} onClick={()=>drop(picked,zone)}>
        <Plus/>{label(zone)}
      </button>)}
      {!!selected.length&&<div className="chips">
        {selected.map(k=><button type="button" className="assigned" disabled={!remove} key={k} onClick={()=>remove?.(k)}>
          {label(k)}{remove&&<Trash2/>}</button>)}
      </div>}
    </div>
  </div>
}

export function Ordered({index,count,move,children}:{index:number,count:number,move:(from:number,to:number)=>void,children:ReactNode}){
  const {t}=useLocale()
  const [over,set]=useState<number>()
  const origin=useRef(0)
  function target(e:PointerEvent<HTMLButtonElement>){
    const pane=e.currentTarget.parentElement?.parentElement
    const rank=document.elementFromPoint(e.clientX,e.clientY)?.closest<HTMLElement>('[data-rank]')
    return rank&&rank.parentElement===pane?Number(rank.dataset.rank):undefined
  }
  function reset(button:HTMLButtonElement){
    button.style.transform=''
    button.style.pointerEvents=''
    set(undefined)
  }
  return <div data-rank={index} className="ordered">
    <button type="button" className="grip icon" aria-label={t('order')+' '+(index+1)}
      onKeyDown={e=>{
        if(!['ArrowDown','ArrowUp'].includes(e.key))return
        e.preventDefault()
        const next=index+(e.key==='ArrowDown'?1:-1)
        if(next>=0&&next<count){
          const list=e.currentTarget.parentElement?.parentElement
          move(index,next)
          list?.querySelector<HTMLButtonElement>('[data-rank="'+next+'"]>.grip')?.focus()
        }
      }}
      onPointerDown={e=>{origin.current=e.clientY;e.currentTarget.setPointerCapture(e.pointerId)}}
      onPointerMove={e=>{
        if(!e.currentTarget.hasPointerCapture(e.pointerId))return
        e.currentTarget.style.pointerEvents='none'
        set(target(e))
        e.currentTarget.style.transform='translateY('+(e.clientY-origin.current)+'px)'
      }}
      onLostPointerCapture={e=>reset(e.currentTarget)}
      onPointerUp={e=>{
        const to=target(e)
        reset(e.currentTarget)
        if(to!==undefined&&to!==index)move(index,to)
      }}><GripVertical/>{over!==undefined&&<span>{over+1}</span>}</button>
    <div>{children}</div>
  </div>
}
