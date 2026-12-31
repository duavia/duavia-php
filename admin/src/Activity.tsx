import {ArrowDownLeft,ArrowUpRight,AudioLines,Clock3,Route} from "lucide-react"
import {useState} from "react"
import {Row} from "./api"
import {useWorkspace,Badge} from "./controls"
import {useLocale} from "./language"
import "./activity.css"

const series=['inbox','outbox'] as const
const labels={inbox:'inbound',outbox:'outbound'}
const width=720,height=213
const x=(i:number)=>i*width/59
const clock=(time:string,lang:string,seconds=false)=>new Date(time).toLocaleTimeString(lang,{
  hour:'2-digit',minute:'2-digit',second:seconds?'2-digit':undefined,hourCycle:'h23'
})

export function ActivityChart({history}:{history:Row[]}){
  const {lang,t}=useLocale()
  const {open}=useWorkspace()
  const [selected,point]=useState<number>()
  const max=Math.max(1,...history.flatMap(r=>series.map(key=>r[key])))
  const step=Math.ceil(max/4),scale=step*4
  const y=(value:number)=>height-height*value/scale
  const sample=selected===undefined?undefined:history[selected]
  const totals=series.map(k=>history.reduce((sum,r)=>sum+r[k],0))
  return <section className="panel graph">
    <div className="row"><h2 className="pair"><AudioLines size={20}/>{t('exchanges')}</h2>
      <span className="muted pair"><Clock3 size={15}/>60 min</span></div>
    <div className="series">
      {series.map((key,i)=><button key={key} className={key} onClick={()=>open(key)}>
        <span className="pair">{i?<ArrowUpRight/>:<ArrowDownLeft/>}{t(labels[key])}</span>
        <strong>{totals[i].toLocaleString(lang)}</strong></button>)}
    </div>
    <div className="chart" role="slider" aria-label={t('exchanges')} aria-valuemin={0} aria-valuemax={59}
      aria-valuenow={selected??59} aria-valuetext={series.map(k=>t(labels[k])+' '+history[selected??59][k]).join(', ')}
      tabIndex={0} onKeyDown={e=>{
        if(e.key==='ArrowRight'||e.key==='ArrowLeft'){
          e.preventDefault();point(Math.max(0,Math.min(59,(selected??59)+(e.key==='ArrowLeft'?-1:1))))
        }
      }} onBlur={()=>point(undefined)} onPointerLeave={()=>point(undefined)}
      onPointerMove={e=>{const box=e.currentTarget.getBoundingClientRect()
        point(Math.max(0,Math.min(59,Math.round((e.clientX-box.left)*59/box.width))))
      }}>
      {[0,1,2,3,4].map(i=><span className="yTick" key={i} style={{bottom:i*25+'%'}}>{(i*step).toLocaleString(lang)}</span>)}
      {[0,15,30,45,59].map(i=><span className="xTick" key={i} style={{left:x(i)/width*100+'%'}}>{clock(history[i].time,lang)}</span>)}
      <svg viewBox={'0 0 '+width+' '+height} preserveAspectRatio="none" aria-hidden>
        <defs>{series.map(k=><linearGradient key={k} id={k} x2="0%" y2="100%" className={k}>
          <stop stopColor="currentColor" stopOpacity=".23"/><stop offset="1" stopColor="currentColor" stopOpacity=".01"/>
        </linearGradient>)}</defs>
        {series.map(k=>{
          const path=history.map((r,i)=>(i?'L':'M')+x(i)+' '+y(r[k])).join(' ')
          return <g key={k} className={k}><path d={path+' V'+height+' H0 Z'} fill={'url(#'+k+')'}/>
            <path d={path} fill="none" stroke="currentColor" vectorEffect="non-scaling-stroke" strokeWidth="2.4" strokeLinejoin="round"/>
            {sample&&selected!==undefined&&<circle cx={x(selected)} cy={y(sample[k])} r={5} fill="currentColor" stroke="#fff" strokeWidth={2}/>}
          </g>
        })}
      </svg>
      {sample&&selected!==undefined&&<div className="pointer" style={{left:selected/59*100+'%'}}>
        <div className="marker" style={selected>30?{right:10}:{left:10}}>{clock(sample.time,lang)}
          {series.map(k=><div key={k}>{t(labels[k])} · {sample[k].toLocaleString(lang)}</div>)}</div></div>}
    </div>
  </section>
}

export function EventStream({events}:{events:Row[]}){
  const {open}=useWorkspace()
  const {t,lang}=useLocale()
  return <section className="panel stream">
    <h2 className="pair"><Route size={20}/>{t('stream')}</h2>
    <div className="feed">
      {!events.length&&<p className="quiet">{t('empty')}</p>}
      {events.map((event,i)=><button key={event.correlation_id+event.created_at+i} className={'event '+event.view}
        onClick={()=>open(event.view,{correlation_id:event.correlation_id})}>
        <span className="eventIcon">{event.view==='inbox'?<ArrowDownLeft/>:<ArrowUpRight/>}</span>
        <span className="eventName">{event.object_key}<small>{t(event.operation)} · {clock(event.created_at,lang,true)}</small></span>
        <Badge status={event.status}/>
      </button>)}
    </div>
  </section>
}
