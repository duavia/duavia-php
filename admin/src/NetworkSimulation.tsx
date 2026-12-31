import {Fragment,useState} from 'react'
import {ArrowLeft,ArrowRight,LoaderCircle,Play} from 'lucide-react'
import {Row} from './api'
import {Dialog,Select,useAction} from './controls'
import {Values} from './SimulationValues'
import {useSimulationText} from './SimulationLabels'
import {Mapping,Peer,useNetwork} from './networkModel'

type Applied={object_key:string,operation:string,data:Row,expected?:Row}
type Props={peer:Peer,mappings:Mapping[],reference:Row,back:()=>void}

function Snapshot({title,values}:{title:string,values:Row}){
  const t=useSimulationText()
  return <section className="dn-contract">
    <h3>{title}</h3>
    <dl className="detail">{Object.entries(values).map(([key,value])=>
      <Fragment key={key}><dt>{key}</dt><dd>{typeof value==='boolean'?t(value?'yes':'no'):String(value??'NULL')}</dd></Fragment>
    )}</dl>
  </section>
}

export function NetworkSimulation({peer,mappings,reference,back}:Props){
  const t=useSimulationText()
  const request=useNetwork()
  const {busy,alert,execute,clear}=useAction()
  const [selected,choose]=useState(mappings[0].source),[op,select]=useState('')
  const [external,identify]=useState(''),[data,fill]=useState<Row>({}),[expected,compare]=useState<Row>({})
  const [result,display]=useState<Applied>()
  const route=mappings.find(m=>m.source===selected)!
  const source=peer.remote.objects.find(o=>o.key===selected)!
  const target=peer.local.objects.find(o=>o.key===route.target)!
  const operations=Object.keys(source.outbound||{}).filter(key=>source.outbound[key]?.includes('id')&&Object.hasOwn(target.inbound||{},key))
  const operation=op||operations[0]
  const mapped=(source.fields||[]).filter(f=>f.key!=='id'&&source.outbound[operation]?.includes(f.key)&&Object.hasOwn(route.fields,f.key))
  const fields=mapped.filter(f=>target.inbound[operation]?.includes(route.fields[f.key]))
  const readable=mapped.filter(f=>target.inbound.read?.includes(route.fields[f.key]))
  const update=operation==='update'&&!Object.keys(data).length
  const input={id:external,...data}
  function reset(){
    identify('');fill({});compare({});clear()
  }
  const run=()=>execute(async()=>{
    display(await request<Applied>('simulate',{...reference,mappings,source:selected,operation,data:input,
      ...(Object.keys(expected).length?{expected}:{})}))
  })
  if(result)return <Dialog doc="networkSimulation" wide key="result" title={t('dn.simulated')} close={()=>display(undefined)}>
    <div className="form dn">
      <strong className="pair">{selected}<ArrowRight size={16}/>{result.object_key} · {t(result.operation)}</strong>
      <div className="grid2">
        <Snapshot title={t('dn.remoteFields')} values={input}/>
        <Snapshot title={t('dn.localFields')} values={result.data}/>
      </div>
      {result.expected&&<div className="grid2">
        <Snapshot title={t('expected')} values={expected}/>
        <Snapshot title={t('expected')} values={result.expected}/>
      </div>}
      <div className="actions"><button type="button" onClick={()=>display(undefined)}>
        <ArrowLeft/>{t('back')}</button><button type="button" className="primary" onClick={back}>{t('dn.review')}</button>
      </div>
    </div>
  </Dialog>
  return <Dialog doc="networkSimulation" wide title={t('simulation')} close={()=>{if(!busy)back()}}>
    <form className="form dn" inert={busy} onSubmit={event=>{event.preventDefault();run()}}>
      <div className="grid2">
        <Select name={t('object')} value={selected} values={mappings.map(m=>[m.source,m.source+' → '+m.target])}
          change={key=>{reset();choose(key);select('')}}/>
        <Select name={t('operation')} value={operation} values={operations.map(key=>[key,t(key)])}
          change={key=>{reset();select(key)}}/>
      </div>
      <label>{t('external_id')}<input required maxLength={160} value={external} pattern=".*\S.*"
        onChange={event=>identify(event.target.value)}/></label>
      {operation!=='delete'&&<Values fields={fields} title={t('input')} value={data} change={fill}/>}
      {operation!=='create'&&<Values fields={readable} title={t('expected')} value={expected} change={compare}/>}
      {update&&!fields.length&&<p role="alert">{t('dn.needField')}</p>}
      {alert}
      <div className="actions">
        <button type="button" onClick={back}><ArrowLeft/>{t('back')}</button>
        <button className="primary" disabled={busy||!operation||update}>
          {busy?<LoaderCircle className="spin"/>:<Play/>}{t('simulate')}
        </button>
      </div>
    </form>
  </Dialog>
}
