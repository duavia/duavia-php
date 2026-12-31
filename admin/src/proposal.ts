import type {Row} from './api'
import {columnType,describeField,identityField,keyIndexes} from './objectFields'

export const maxTables=8
export type Ownership={mode:'none'|'own'|'all',source:string,lookup:string}
const identifier=(s:unknown):s is string=>typeof s==='string'&&/^[a-zA-Z][a-zA-Z0-9_]{0,63}$/.test(s)
const validTable=(s:unknown):s is string=>identifier(s)&&!s.toLowerCase().startsWith('ixl_')
const same=(a:string[],b:string[])=>a.length===b.length&&a.every((v,i)=>v===b[i])
const column=(table:Row,name:string)=>table.columns.find((c:Row)=>c.name===name)
function ensure(ok:unknown,code='ai-response'):asserts ok{
  if(!ok)throw new Error(code)
}

export function rootChoices(tables:Row[]):string[]{
  return tables.filter(t=>validTable(t.name)&&keyIndexes(t).some((i:Row)=>i.columns.every(identifier))).map(t=>t.name)
}

function joins(parent:Row,target:Row,fk:Row):boolean{
  return Boolean(fk.localSchema)&&fk.target===target.name&&fk.columns.length>0&&
    fk.columns.length===fk.references.length&&target.indexes.some((i:Row)=>i.unique&&!i.partial&&same(i.columns,fk.references))&&
    fk.columns.every((name:string,i:number)=>{
      if(!identifier(name)||!identifier(fk.references[i]))return false
      const left=column(parent,name),right=column(target,fk.references[i])
      return left&&right&&left.sqlType===right.sqlType&&left.collationName===right.collationName
    })
}

export function relatedTables(tables:Row[],selected:string[]){
  const targets=new Set<string>()
  for(const parent of tables.filter(t=>selected.includes(t.name))){
    for(const fk of parent.foreignKeys){
      if(!validTable(fk.target)||selected.includes(fk.target))continue
      const target=tables.find(t=>t.name===fk.target)
      if(target&&joins(parent,target,fk))targets.add(target.name)
    }
  }
  return [...targets]
}

export function removeTable(tables:Row[],selected:string[],drop:string){
  const linked=[selected[0]]
  const remaining=selected.slice(1).filter(name=>name!==drop)
  for(;;){
    const choices=relatedTables(tables,linked)
    const next=remaining.find(name=>choices.includes(name))
    if(!next)return linked
    linked.push(next)
  }
}

function relationPlan(tables:Row[],root:string,links:Row[],hidden:Set<string>){
  const relations:Row[]=[]
  const pending=[...links]
  const used=new Set([root])
  while(pending.length){
    const i=pending.findIndex(link=>used.has(link?.parent))
    ensure(i!==-1)
    const [link]=pending.splice(i,1)
    const parent=tables.find(t=>t.name===link.parent)
    ensure(parent&&typeof link.foreignKey==='string'&&link.foreignKey)
    const matches=parent.foreignKeys.filter((f:Row)=>f.name===link.foreignKey)
    ensure(matches.length===1)
    const fk=matches[0]
    const table=fk.target
    const target=tables.find(t=>t.name===table)
    ensure(target&&validTable(table)&&!used.has(table)&&joins(parent,target,fk))
    used.add(table)
    const on=fk.columns.map((name:string,j:number)=>{
      const source=parent.name+'.'+name,reference=table+'.'+fk.references[j]
      hidden.add(source);hidden.add(reference)
      return [source,reference]
    })
    relations.push({key:table,table,on,join:'left',optional:true,cardinality:'manyToOne'})
  }
  return {used,relations}
}

function ownerField(proposal:Row,tables:Row[],used:Set<string>){
  const {ownership,partner}=proposal
  const error='partner-owner'
  ensure(typeof partner==='string'&&partner===partner.trim(),'ai-response')
  ensure(ownership&&Object.keys(ownership).length===3&&typeof ownership.source==='string'&&typeof ownership.lookup==='string',error)
  const {mode,source,lookup}=ownership
  if(!partner||mode==='all'){
    ensure(mode===(partner?'all':'none')&&!source&&!lookup,error)
    return
  }
  const parts=source.split('.')
  ensure(mode==='own'&&parts.length===2&&parts.every(identifier)&&used.has(parts[0]),error)
  const table=tables.find(t=>t.name===parts[0])!
  const col=column(table,parts[1])
  const type=col&&columnType(col)
  ensure(type==='integer'||type==='string',error)
  if(lookup){
    const ref=lookup.split('.')
    ensure(ref.length===2&&validTable(ref[0])&&identifier(ref[1]),error)
    const target=tables.find(t=>t.name===ref[0])
    ensure(target&&column(target,ref[1])&&table.foreignKeys.filter((fk:Row)=>
      same(fk.columns,[parts[1]])&&joins(table,target,fk)).length===1,error)
  }
  return {key:'duaviaOwner',source,type,nullable:true,readOnly:true,internal:true}
}

export function proposalDefinition(proposal:Row,tables:Row[],selected:string[]):Row{
  ensure(proposal&&typeof proposal==='object'&&validTable(proposal.root))
  const allowed=selected.length?tables.filter(t=>selected.includes(t.name)):tables
  const root=allowed.find(t=>t.name===proposal.root)
  ensure(root&&(!selected.length||selected[0]===root.name&&selected.length<=maxTables&&
    selected.length===allowed.length&&selected.every(validTable)),'ai-selection')
  const {key,label,identity,fields:input}=proposal
  ensure(typeof key==='string'&&/^[a-z][a-z0-9_]{0,37}$/.test(key))
  ensure(typeof label==='string'&&label.trim()&&label.length<=160&&!/[\x00-\x1f\x7f]/.test(label))
  ensure(Array.isArray(identity)&&identity.every(identifier)&&new Set(identity).size===identity.length&&
    keyIndexes(root).some((i:Row)=>same(i.columns,identity)))
  ensure(Array.isArray(proposal.relations)&&proposal.relations.length<Math.min(allowed.length,maxTables)&&
    Array.isArray(input)&&input.length>0)
  const hidden=new Set<string>(identity.map(name=>root.name+'.'+name))
  const {used,relations}=relationPlan(allowed,root.name,proposal.relations,hidden)
  const owner=ownerField(proposal,allowed,used)
  const names=new Set(['id'])
  const fields:Row[]=[identityField(key,root.name,identity)]
  for(const field of input){
    ensure(identifier(field?.key)&&!names.has(field.key.toLowerCase())&&typeof field.source==='string')
    ensure(!owner||field.key.toLowerCase()!==owner.key.toLowerCase()&&field.source!==owner.source,'partner-owner')
    const parts=field.source.split('.')
    ensure(parts.length===2&&parts.every(identifier)&&used.has(parts[0])&&!hidden.has(field.source))
    const table=allowed.find(t=>t.name===parts[0])!
    const col=column(table,parts[1])
    ensure(col&&columnType(col))
    names.add(field.key.toLowerCase());hidden.add(field.source)
    fields.push({...describeField(col,field.source,field.key,table!==root),readOnly:true})
  }
  const operations={read:{fields:fields.map(f=>f.key)}}
  if(owner)fields.push(owner)
  return {key,label,root:root.name,identity:{localKey:[...identity],mapping:'perConnection',publicField:'id'},
    relations,fields,operations}
}
