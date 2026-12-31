import {t} from './labels.mjs'

const slugs = {en:'partners', ro:'parteneri', de:'partnerportal', fr:'partenaires', es:'socios', it:'partner'}
const sections = {portal:'portal', docs:'openapi', sandbox:'sandbox', tests:'scenarios', history:'history', sdk:'sdk', mcp:'https'}

export function guide(key, sdk) {
  const lang = document.documentElement.lang
  const mcp = key === 'mcp'
  const link = node('a', mcp ? 'MCP' : t('guide'))
  const section = sdk ? 'sdk-' + sdk : sections[key]
  link.href = 'https://duavia.eu/' + lang + '/' + (mcp ? 'mcp' : slugs[lang]) + '/' + section + '/'
  link.target = '_blank'
  link.rel = 'noopener noreferrer'
  link.setAttribute('aria-label', t('guide') + ' · ' + (mcp ? 'MCP' : t(key)) + ' (' + t('newTab') + ')')
  return link
}

export function node(tag, ...children) {
  const element = document.createElement(tag)
  element.append(...children)
  return element
}

export function button(text, action, primary = false) {
  const element = node('button', text)
  element.type = 'button'
  if (primary) element.className = 'primary'
  element.onclick = action
  return element
}

function row(...children) {
  const element = node('div', ...children)
  element.className = 'row'
  return element
}

function table(titles, rows) {
  const heading = node('tr', ...titles.map(key => node('th', t(key))))
  const data = rows.map(values => node('tr', ...values.map(value => node('td', value))))
  const box = node('div', node('table', node('thead', heading), node('tbody', ...data)))
  box.className = 'table'
  return box
}

function select(label, options) {
  const input = node('select', ...options.map(([value, name]) => new Option(name, value)))
  input.setAttribute('aria-label', t(label))
  return input
}

const json = value => JSON.stringify(value, null, 2)

export function docs(view, spec, download) {
  view.append(row(node('h1', t('docs')), button(t('download') + ' OpenAPI', () => download('openapi.json'), true)))
  const endpoints = node('div', node('code', location.origin + '/api'), node('code', guide('mcp'), ' · ' + location.origin + '/api/mcp'))
  endpoints.className = 'endpoints'
  view.append(endpoints)
  const methods = []
  for (const [path, methodsByVerb] of Object.entries(spec.paths)) {
    for (const [verb, operation] of Object.entries(methodsByVerb)) {
      methods.push([verb.toUpperCase() + ' /api' + path, operation])
    }
  }
  for (const [name, hook] of Object.entries(spec.webhooks ?? {})) methods.push(['Webhook · ' + name, hook])
  const operation = select('operation', methods.map(([text], index) => [index, text]))
  const details = node('pre')
  const display = () => {
    const schemas = {}
    function inspect(item) {
      if (!item || typeof item !== 'object') return
      if (item.$ref?.startsWith('#/components/') && !Object.hasOwn(schemas, item.$ref)) {
        const [, , section, name] = item.$ref.split('/')
        schemas[item.$ref] = spec.components[section]?.[name]
        inspect(schemas[item.$ref])
      }
      Object.values(item).forEach(inspect)
    }
    const [, content] = methods[operation.selectedIndex]
    inspect(content)
    details.textContent = json({...content, references: schemas})
    details.scrollTop = 0
  }
  operation.onchange = display
  view.append(operation, details)
  display()
}

export function sdk(view, download) {
  const language = select('language', [['php','PHP'], ['python','Python'], ['js','JavaScript'], ['java','Java'], ['csharp','C#']])
  language.onchange = () => document.getElementById('guide').replaceChildren(guide('sdk', language.value))
  language.onchange()
  view.append(node('h1', t('sdk')), row(language, button(t('download'), () => download('portal/sdk/' + language.value), true)))
}

export function deliveries(view, page, previous, next) {
  const time = new Intl.DateTimeFormat(document.documentElement.lang, {dateStyle:'medium', timeStyle:'medium'})
  view.append(node('h1', t('history')))
  if (page.items.length) {
    const records = page.items.map(item => [
      time.format(new Date(item.updated_at)), item.object_key + '.' + item.operation,
      item.status, item.attempt_no, node('code', item.delivery_id)
    ])
    view.append(table(['updated', 'operation', 'status', 'attempts', 'delivery'], records))
  } else view.append(node('p', t('empty')))
  const controls = row()
  if (previous) controls.append(button(t('previous'), previous))
  if (page.next_cursor) controls.append(button(t('next'), () => next(page.next_cursor)))
  view.append(controls)
}

function editor(operations, entry) {
  const operation = select('operation', operations.map(op => [op.name, op.description]))
  const args = node('textarea')
  args.rows = 7
  args.spellcheck = false
  args.value = entry ? json(entry.arguments) : '{}'
  const schema = node('pre')
  const inspect = () => {
    schema.textContent = json(operations[operation.selectedIndex].inputSchema)
    schema.scrollTop = 0
  }
  if (entry) operation.value = entry.name
  operation.onchange = () => {
    args.value = '{}'
    inspect()
  }
  inspect()
  const fields = node('div', node('label', t('input'), args), node('label', t('schema'), schema))
  fields.className = 'split'
  function value() {
    let payload
    try { payload = JSON.parse(args.value) } catch { payload = null }
    if (!payload || Array.isArray(payload) || typeof payload !== 'object') {
      args.focus()
      throw Error(t('invalid'))
    }
    return {name:operation.value, arguments:payload}
  }
  return {operation, fields, value}
}

export function sandbox(view, operations, run) {
  const {operation, fields, value} = editor(operations)
  const outcome = node('div')
  outcome.setAttribute('role', 'status')
  const reset = () => outcome.replaceChildren()
  operation.addEventListener('change', reset)
  fields.addEventListener('input', reset)
  view.append(node('h1', t('sandbox')), row(operation, button(t('simulate'), () => {
    reset()
    run(value, result => {
      const state = result.allowed ? 'allowed' : result.conflict ? 'conflict' : 'denied'
      outcome.className = result.allowed ? 'pass' : 'fail'
      outcome.textContent = t(state) + ' · ' + (result.allowed ? result.fields.join(', ') : result.code)
    })
  }, true)), outcome, fields)
}

export function tests(view, operations, cases, results, refresh, submit) {
  const dialog = document.querySelector('dialog')
  function edit(index) {
    const entry = cases[index]
    const {operation, fields, value} = editor(operations, entry)
    const expected = select('expect', ['allowed', 'denied', 'conflict'].map(key => [key, t(key)]))
    expected.value = entry?.expect ?? 'allowed'
    const title = node('h2', t(entry ? 'edit' : 'add'))
    title.id = 'caseTitle'
    const invalid = node('div')
    invalid.setAttribute('role', 'alert')
    const save = button(t('save'), () => {
      try { cases[index] = {...value(), expect:expected.value} }
      catch (error) { invalid.textContent = error.message; return }
      dialog.close()
      refresh()
    }, true)
    const form = node('div', row(title, guide('tests'), button(t('close'), () => dialog.close())), operation,
      fields, row(node('label', t('expect'), expected), save), invalid)
    form.className = 'stack'
    dialog.replaceChildren(form)
    dialog.showModal()
  }
  const actions = row(node('h1', t('tests')))
  if (cases.length < 20) actions.append(button(t('add'), () => edit(cases.length), !cases.length))
  if (cases.length) actions.append(button(t('run'), submit, true))
  view.append(actions)
  if (!cases.length) return
  const rows = cases.map((entry, index) => {
    const result = results[index]
    const outcome = node('span')
    if (result) {
      outcome.className = result.passed ? 'pass' : 'fail'
      outcome.textContent = t(result.passed ? 'passed' : 'failed') + ' · ' + t(result.actual)
    }
    return [button(entry.name, () => edit(index)), t(entry.expect), outcome,
      button(t('remove'), () => { cases.splice(index, 1); refresh() })]
  })
  view.append(table(['operation','expect','actual',''], rows))
}
