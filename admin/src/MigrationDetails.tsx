import type {Row} from './api'
import {useLocale} from './language'

export function MigrationInputs(){
  const {t}=useLocale()
  return <>
    <label>{t('install')} · {t('login')}<input name="user" required autoComplete="off"/></label>
    <label>{t('password')}<input name="password" required type="password" autoComplete="off"/></label>
  </>
}

export function PlanDetails({plan}:{plan:Row}){
  const {t}=useLocale()
  return <>
    <p>{t('dependencies')} · {plan.dependencies.join(', ')}</p>
    {plan.cost.map((item:Row)=><p key={item.source}>{t('cost')} · {item.source} × {item.fanout}</p>)}
    <pre tabIndex={0}>{plan.ddl.join(';\n\n')||t('empty')}</pre>
  </>
}
