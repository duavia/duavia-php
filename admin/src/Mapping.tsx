import {useRef} from "react"
import {Plus,Trash2,ArrowRight,Link2,FunctionSquare} from "lucide-react"
import {useLocale} from "./language"
import {Select,CheckBox} from "./controls"
import {Row} from "./api"
import {ObjectForm} from "./Designer"
import {Board,Ordered} from "./Drag"
import {describeField} from "./objectFields"

function replace(items:Row[],i:number,patch:Row){
  return items.map((item,k)=>k===i?{...item,...patch}:item)
}

export function Relations({d,set,tables,references}:ObjectForm){
  const {t}=useLocale()
  const items:Row[]=d.relations
  const cols=(name:string)=>tables.find(x=>x.name===name)?.columns.map((c:Row)=>name+'.'+c.name)||[]
  const linked=[d.root,...items.map(r=>r.table)]
  return <>
    <Board choices={tables.filter(r=>!linked.includes(r.name)).map(r=>r.name)} zones={linked} label={s=>s}
      from={t('table')} to={t('relations')} send={(table,parent)=>{
        const keys=tables.find(x=>x.name===parent)?.foreignKeys.filter((f:Row)=>f.target===table&&f.localSchema)
        const fk=keys?.length===1?keys[0]:null
        const on=fk?fk.columns.map((c:string,i:number)=>[parent+'.'+c,table+'.'+fk.references[i]]):[['','']]
        const refs=references.filter(r=>r.table===table)
        const object=refs.length===1?refs[0].key:undefined
        set({relations:[...items,{key:object||table,table,object,cardinality:'manyToOne',optional:true,join:'left',on}]})
      }}/>
    {items.map((link,i)=>{
      const update=(patch:Row)=>set({relations:replace(items,i,patch)})
      const used=[d.root,...items.slice(0,i).map(r=>r.table)]
      const table=tables.find(x=>x.name===link.table)
      const foreign=tables.filter(x=>used.includes(x.name)).flatMap(x=>
        x.foreignKeys.filter((f:Row)=>f.target===link.table&&f.localSchema).map((f:Row)=>({key:f.name,
          on:f.columns.map((c:string,j:number)=>[x.name+'.'+c,f.target+'.'+f.references[j]])})))
      return <section className="schema form" key={i}>
        <div className="row"><h3 className="pair"><Link2 size={18}/>{link.key||t('table')}</h3>
          <button type="button" className="icon" aria-label={t('remove')} onClick={()=>set({relations:items.filter(x=>x!==link)})}><Trash2/></button></div>
        <div className="grid3">
          <Select name={t('table')} values={tables.filter(x=>x.name===link.table||!linked.includes(x.name)).map(x=>x.name)} value={link.table}
            change={table=>update({table,key:table,object:undefined,on:[['','']]})}/>
          <label>{t('label')}<input value={link.key} required onChange={e=>update({key:e.target.value})}/></label>
          <Select name={t('mapping')} values={references.filter(r=>r.table===link.table).map(r=>r.key)} optional value={link.object}
            change={object=>update({object:object||undefined})}/>
          <Select name={t('cardinality')} values={[['manyToOne','N : 1'],['oneToOne','1 : 1']]} value={link.cardinality}
            change={cardinality=>update({cardinality,owned:false})}/>
          <CheckBox name={t('optional')} value={link.optional} disabled={link.owned} onChange={v=>update({optional:v,join:v?'left':'inner'})}/>
          <CheckBox name={t('owned')} value={link.owned} disabled={link.cardinality!=='oneToOne'}
            onChange={owned=>update({owned,optional:true,join:'left'})}/>
        </div>
        {foreign.length>0&&<div className="checks">{foreign.map(f=><button type="button" key={f.key} onClick={()=>update({on:f.on})}>{f.key}</button>)}</div>}
        {table&&link.on.map((pair:string[],j:number)=><div className="join" key={j}>
          {[0,1].map(side=><div key={side} className="pair">{side===1&&<ArrowRight/>}
            <Select name={t(side?'mapping':'source')} values={side?cols(link.table):used.flatMap(cols)}
              value={pair[side]} change={value=>update({on:link.on.map((p:string[],k:number)=>k!==j?p:
                p.map((c,q)=>q===side?value:c))})}/></div>)}
          <button type="button" className="icon" disabled={link.on.length===1} aria-label={t('remove')}
            onClick={()=>update({on:link.on.filter((_:unknown,k:number)=>j!==k)})}><Trash2/></button></div>)}
        {table&&<div><button type="button" onClick={()=>update({on:[...link.on,['','']]})}><Plus/>{t('mapping')}</button></div>}
      </section>
    })}
  </>
}

export function Fields({d,set:save,tables}:ObjectForm){
  const {t}=useLocale()
  const internal:Row[]=d.fields.filter((f:Row)=>f.internal)
  const rows:Row[]=d.fields.filter((f:Row)=>!f.internal)
  const set=(changes:Row)=>save({...changes,fields:[...changes.fields,...internal]})
  const aliases=useRef(rows.map(f=>f.key))
  const sources=tables.filter(tb=>tb.name===d.root||d.relations.some((r:Row)=>r.table===tb.name)).flatMap(tb=>
    tb.columns.map((c:Row)=>({...c,source:tb.name+'.'+c.name,table:tb.name})))
  const col=sources.filter(c=>{
    if(c.table===d.root&&d.identity.localKey.includes(c.name)||internal.some(f=>f.source===c.source))return false
    return !d.relations.some((r:Row)=>r.on.some(([left,right]:string[])=>
      c.source===right||c.source===left&&(r.owned||!r.object)))
  }).map(c=>c.source)
  function changeField(index:number,patch?:Row){
    const key=aliases.current[index]
    const fields=patch?replace(rows,index,patch):rows.filter((_,i)=>i!==index)
    const lostTarget=patch&&rows[index].target&&!fields[index].target
    if(!patch)aliases.current.splice(index,1)
    else if(patch.key&&!aliases.current.includes(patch.key))aliases.current[index]=patch.key
    else if(!lostTarget)return set({fields})
    if(!key||!lostTarget&&aliases.current.includes(key))return set({fields})
    const operations:Row={}
    for(const op of Object.keys(d.operations)){
      const rule={...d.operations[op]}
      for(const group of ['fields','required','filters','sort','expected','expectedOnChange']){
        const remove=!patch||lostTarget&&['create','update'].includes(op)&&group!=='expected'
        if(rule[group])rule[group]=rule[group].flatMap((v:string)=>v!==key?[v]:remove?[]:[aliases.current[index]])
      }
      operations[op]=rule
    }
    set({fields,operations,writesConfirmed:false})
  }
  const describe=(source:string,key?:string)=>{
    const column=sources.find(x=>x.source===source)
    const link=d.relations.find((r:Row)=>r.object&&r.on.some((p:string[])=>p[0]===source))
    return describeField(column,source,key||column.name,!!d.relations.find((r:Row)=>r.table===column.table)?.optional,link?.object)
  }
  const move=(from:number,to:number)=>{
    aliases.current.splice(to+1,0,...aliases.current.splice(from+1,1))
    const fields=[...rows];fields.splice(to+1,0,...fields.splice(from+1,1));set({fields})
  }
  const append=(field:Row)=>{
    aliases.current.push('')
    set({fields:[...rows,field]})
  }
  return <>
    <Board choices={col.filter(v=>!rows.some(r=>r.source===v))} zones={['@fields']}
      from={t('source')} to={t('fields')} label={v=>v==='@fields'?d.key:v} send={v=>append(describe(v))}/>
    {rows.map((f,i)=>{
      if(!i)return <div className="pair" key={i}><code>{f.source}</code><ArrowRight size={17}/><code>id</code></div>
      const update=(patch:Row)=>changeField(i,patch)
      const c=f.calc
      const column=sources.find(item=>item.source===f.source)
      const relation=d.relations.find((r:Row)=>r.table===f.source?.split('.')[0])
      const reference=d.relations.find((r:Row)=>r.object&&r.on.some((p:string[])=>p[0]===f.source))
      return <Ordered key={i} index={i-1} count={rows.length-1} move={move}><details className="schema" open={!!c}>
        <summary>{c?c.op:f.source} → {f.key||t('externalKey')}</summary><div className="form">
        <div className="join">
          {c?<Select name={t('calculation')} values={['concat','add','subtract','multiply'].map(k=>[k,t(k)])} value={c.op}
            change={op=>update({calc:{...c,op,nulls:'propagate'},type:op==='concat'?'string':'decimal'})}/>:
            <Select name={t('source')} values={col} value={f.source} change={v=>update(describe(v,f.key))}/>}
          <div className="pair"><ArrowRight/><label>{t('externalKey')}<input required pattern="[a-zA-Z][a-zA-Z0-9_]{0,63}"
            value={f.key} onChange={e=>update({key:e.target.value})}/></label></div>
          <button type="button" className="icon" aria-label={t('remove')} onClick={()=>changeField(i)}><Trash2/></button>
        </div>
        {c&&<div className="grid3">{c.args.map((v:string,k:number)=><Select key={k} name={t('source')+' '+(k+1)} values={col} value={v}
            change={name=>update({calc:{...c,args:c.args.map((a:string,q:number)=>q===k?name:a)}})}/>)}
          <Select name={t('nulls')} values={['propagate',c.op==='concat'?'empty':'zero'].map(k=>[k,t(k==='empty'?'emptyValue':k)])} value={c.nulls} change={nulls=>update({calc:{...c,nulls}})}/>
        </div>}
        <div className="grid3">
          <Select name={t('type')} values={['string','integer','decimal','boolean','date','datetime']} disabled={!!(c||f.mapping)}
            value={f.type} change={type=>update({type})}/>
          {(f.type==='decimal'?['precision','scale']:f.type==='string'&&!f.mapping?['length']:[]).map(k=><label key={k}>{t(k)}
            <input type="number" min={k==='scale'?0:1} value={f[k]??''} onChange={e=>update({[k]:e.target.value?+e.target.value:undefined})}/></label>)}
          {reference&&<CheckBox name={t('mapping')+' · '+reference.object} value={!!f.mapping}
            onChange={mapped=>update({mapping:mapped?reference.object:undefined,type:'string'})}/>}
          <CheckBox name={t('nullable')} value={f.nullable} onChange={nullable=>update({nullable})}/>
          {!c&&<CheckBox name={t('writable')} disabled={!f.target&&(!column||column.generated||column.autoIncrement||relation&&!relation.owned)} value={!!f.target}
            onChange={v=>update({target:v?f.source:undefined,readOnly:!v})}/>}
        </div>
      </div></details></Ordered>
    })}
    <div><button type="button" onClick={()=>append({key:'',type:'string',nullable:true,
      calc:{op:'concat',args:['',''],nulls:'propagate'}})}><FunctionSquare/>{t('calculation')}</button></div>
  </>
}

export function Operations({d,set}:ObjectForm){
  const {t}=useLocale()
  const ops=d.operations
  const change=(op:string,fields:Row|undefined)=>{
    const next={...ops,[op]:fields};if(!fields)delete next[op]
    set({operations:next,writesConfirmed:false})
  }
  return <>
    {['read','export','create','update','delete'].map(op=>{
      const rules=ops[op]
      const fields:Row[]=d.fields.filter((f:Row)=>!f.internal&&(!['create','update'].includes(op)||f.target))
      const groups=['read','export'].includes(op)?['fields','filters','sort']:op==='create'?['fields','required']:
        op==='update'?['fields','expectedOnChange']:['expected']
      return <div className="schema" key={op}>
        <CheckBox name={t(op)} value={!!rules} onChange={v=>change(op,v?{fields:[]}:undefined)}/>
        {rules&&op!=='delete'&&<Board choices={fields.map(f=>f.key)}
          zones={['@fields']} label={name=>name==='@fields'?t(op):name} from={t('fields')} to={t(op)}
          selected={rules.fields} send={key=>change(op,{...rules,fields:[...rules.fields,key]})}
          remove={key=>change(op,Object.fromEntries(groups.map(k=>[k,(rules[k]||[]).filter((v:string)=>v!==key)])))}/>}
        {rules&&<details><summary>{t(op==='delete'?'expected':'settings')}</summary>
          <div className="grid2">{groups.filter(g=>g!=='fields').map(group=><div key={group}><h3>{t(group)}</h3>
          {fields.map(f=>{
            const values=rules[group]||[]
            return <CheckBox key={f.key} name={f.key} value={values.includes(f.key)}
              disabled={group!=='fields'&&group!=='expected'&&!rules.fields.includes(f.key)}
              onChange={active=>{
                const next={...rules,[group]:active?[...values,f.key]:values.filter((x:string)=>x!==f.key)}
                if(!active&&group==='fields')for(const k of groups.slice(1))next[k]=(next[k]||[]).filter((x:string)=>x!==f.key)
                change(op,next)
              }}/>
          })}</div>)}</div></details>}
      </div>
    })}
    {(ops.create||ops.update||ops.delete)&&<CheckBox name={t('confirmed')} value={d.writesConfirmed}
      onChange={writesConfirmed=>set({writesConfirmed})}/>}
  </>
}
