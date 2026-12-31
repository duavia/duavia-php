import {ArrowRight,Check,TriangleAlert} from 'lucide-react'
import type {Row} from './api'
import type {Integration} from './AiProposal'
import {useLocale} from './language'
import {PlanDetails} from './MigrationDetails'
import {endpoint} from './rest'

type Props={proposal:Integration,plan?:Row,update:(value:Integration)=>void}

export function AiReview({proposal,plan,update}:Props){
  const {t}=useLocale()
  function edit(index:number,scenario:number,key:string,value:string){
    update({...proposal,objects:proposal.objects.map((object,i)=>i!==index?object:{
      ...object,scenarios:object.scenarios.map((item,j)=>j===scenario?{...item,[key]:value}:item)
    })})
  }
  return <section className="aiPreview form">
    <div className="partnerContext"><strong>{proposal.partner}</strong>
      <span>{t(proposal.access==='own'?'partnerOwn':'partnerAll')}</span>
      {plan?.destination&&<code>{plan.destination}</code>}
    </div>
    {proposal.objects.map(({definition:d,ownership,routes,masks,scenarios},i)=>{
      const report=plan?.objects[i]
      const read=d.operations.read?.fields
      return <div key={d.key} className="schema form">
        <div className="row"><h3>{d.label}</h3><code>{d.root} → {d.key}</code></div>
        {ownership.mode==='own'&&<div className="partnerContext"><code>{ownership.source}</code>
          <span>=</span><code>{report?.record_filter?.value??(ownership.lookup||proposal.partner)}</code></div>}
        <details><summary>{t('fields')} · {d.fields.filter((f:Row)=>!f.internal).length}</summary>
          {d.fields.filter((f:Row)=>!f.internal).map((field:Row)=><div key={field.key} className="row line">
            <code>{field.source}</code><ArrowRight/><code>{field.key} · {t('aiType.'+field.type)}</code>
            <span>{t(field.target?'writable':'aiReadOnly')}</span>
          </div>)}
          {d.relations.map((r:Row)=><div key={r.key}>{r.on.map(([a,b]:string[])=><code key={a}>{a} = {b}</code>)}</div>)}
        </details>
        <div><h3>{t('permissions')}</h3>
          {read&&<div className="row line"><strong>GET /api/objects/{d.key}</strong><code>{read.join(', ')}</code></div>}
          {Object.keys(masks).length>0&&<pre>{JSON.stringify(masks,null,2)}</pre>}
          {routes.map(route=>{
            const op=route.operation,rule=d.operations[op]
            const transforms=route.transforms
            return <div key={route.direction+op} className="form aiSelection">
              <div className="row line"><strong>{t(route.direction)} · {t(op)}</strong><code>{route.method} {endpoint(route)}</code></div>
              {Object.entries(route.fields).map(([field,path])=><div key={field}>
                <code>{route.direction==='inbound'?path+' → '+field:field+' → '+path}</code>
                {transforms?.[field]&&<pre>{JSON.stringify(transforms[field],null,2)}</pre>}
              </div>)}
              {route.direction==='inbound'&&['required','expected'].map(group=>rule[group]?.length?
                <span key={group}>{t(group)} · {rule[group].join(', ')}</span>:null)}
            </div>
          })}
        </div>
        <div><h3>{t('aiScenarios')}</h3>
          {scenarios.map((scenario,j)=>{
            const result=report?.results[j]
            const keys=['data',...(['update','delete'].includes(scenario.operation)&&scenario.direction==='inbound'?
              ['current','expected']:[])]
            return <details key={j} className="schema">
              <summary>{result&&(result.outcome===result.actual?<Check size={16}/>:<TriangleAlert size={16}/>)}
                {scenario.title} · {t('ai.'+scenario.outcome)}
                {result&&' → '+t('ai.'+result.actual)+' · '+result.code}</summary>
              <div className="form"><strong>{t(scenario.direction)} · {t(scenario.operation)}</strong>
                {keys.map(key=><label key={key}>{t('ai.'+key)}
                  <textarea rows={2} maxLength={16384} spellCheck={false} readOnly={!!report} value={scenario[key]}
                    onChange={e=>edit(i,j,key,e.target.value)}/>
                </label>)}
                {result?.preview&&<pre>{JSON.stringify(result.preview,null,2)}</pre>}
              </div>
            </details>
          })}
        </div>
        {report&&<details className="partnerDDL"><summary>{t('plan')} · {report.ddl.length}</summary>
          <PlanDetails plan={report}/></details>}
      </div>
    })}
  </section>
}
