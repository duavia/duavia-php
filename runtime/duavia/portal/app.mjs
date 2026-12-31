import {languages, t} from './labels.mjs'
import {button, deliveries, docs, guide, node, sandbox, sdk, tests} from './views.mjs'

const get = id => document.getElementById(id)
const login = get('login')
const token = get('token')
const workspace = get('workspace')
const view = get('view')
const nav = document.querySelector('nav')
const lang = get('lang')
const pages = ['docs', 'sandbox', 'tests', 'history', 'sdk']
const cases = []
let bearer = ''
let spec
let operations
let current = 'docs'
let session = new AbortController()
let busy = false

for (const [code, name] of Object.entries(languages)) lang.add(new Option(name, code))
const preferred = navigator.language.split('-')[0]
lang.value = Object.hasOwn(languages, preferred) ? preferred : 'en'

function language() {
  document.documentElement.lang = lang.value
  document.title = 'Duavia · ' + t('portal')
  lang.setAttribute('aria-label', t('language'))
  get('title').textContent = t('portal')
  get('access').textContent = t('token')
  get('enter').textContent = t('enter')
  get('logout').textContent = t('logout')
  if (!spec) get('guide').replaceChildren(guide('portal'))
  nav.replaceChildren(...pages.map(key => button(t(key), () => openPage(key))))
}

function reset() {
  session.abort()
  session = new AbortController()
  spec = operations = undefined
  bearer = token.value = ''
  cases.length = 0
  workspace.hidden = nav.hidden = get('logout').hidden = true
  get('guide').replaceChildren(guide('portal'))
  document.querySelector('dialog').replaceChildren()
  view.replaceChildren()
  login.hidden = false
  token.focus()
}

async function request(path, payload) {
  const headers = {Authorization:'Bearer ' + bearer}
  if (payload) headers['Content-Type'] = 'application/json'
  const response = await fetch('/api/' + path, {headers, method:payload ? 'POST' : 'GET',
    body:payload ? JSON.stringify(payload) : undefined, credentials:'omit', cache:'no-store',
    redirect:'error', signal:session.signal})
  if (response.status === 401) {
    reset()
    throw Error(t('credentials'))
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}))
    throw Error(t('error') + ' · ' + (problem.code || response.status))
  }
  return response
}

async function action(callback) {
  if (busy) return
  busy = true
  for (const alert of document.querySelectorAll('main [role=alert]')) alert.hidden = true
  const block = login.hidden ? workspace : login
  block.setAttribute('aria-busy', 'true')
  block.inert = nav.inert = lang.disabled = true
  try { await callback() }
  catch (error) {
    if (error.name === 'AbortError') return
    const alert = (login.hidden ? workspace : login).querySelector('[role=alert]')
    alert.textContent = error.message
    alert.hidden = false
    alert.scrollIntoView({block:'nearest'})
  } finally {
    block.removeAttribute('aria-busy')
    block.inert = nav.inert = lang.disabled = false
    busy = false
  }
}

function download(path) {
  return action(async () => {
    const response = await request(path)
    const file = node('a')
    const attachment = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)
    file.download = attachment?.[1] ?? 'openapi.json'
    file.href = URL.createObjectURL(await response.blob())
    file.click()
    setTimeout(() => URL.revokeObjectURL(file.href), 1000)
  })
}

async function history(stack) {
  const query = new URLSearchParams({limit: '25'})
  if (stack.length) query.set('cursor', stack.at(-1))
  const page = await (await request('portal/history?' + query)).json()
  view.replaceChildren()
  deliveries(view, page, stack.length ? () => action(() => history(stack.slice(0, -1))) : null,
    cursor => action(() => history([...stack, cursor])))
  window.scrollTo(0, 0)
}

function showTests(results = []) {
  view.replaceChildren()
  tests(view, operations, cases, results, () => showTests(), () => action(async () => {
    const data = await (await request('portal/tests', {cases})).json()
    showTests(data.results)
  }))
}

async function render(key) {
  current = key
  get('guide').replaceChildren(guide(key))
  window.scrollTo(0, 0)
  for (const [i, tab] of Array.from(nav.children).entries()) {
    if (pages[i] === key) tab.setAttribute('aria-current', 'page')
    else tab.removeAttribute('aria-current')
  }
  view.replaceChildren()
  if (key === 'docs') return docs(view, spec, download)
  if (key === 'sdk') return sdk(view, download)
  if (key === 'history') return history([])
  operations = await (await request('portal/operations')).json()
  if (!operations.length) return view.append(node('h1', t(key)), node('p', t('unavailable')))
  if (key === 'tests') return showTests()
  sandbox(view, operations, (input, finish) => action(async () => {
    finish(await (await request('portal/sandbox', input())).json())
  }))
}

function openPage(key) {
  return action(() => render(key))
}

lang.onchange = () => {
  language()
  if (spec) openPage(current)
}
get('logout').onclick = reset
login.onsubmit = event => {
  event.preventDefault()
  action(async () => {
    bearer = token.value.trim().replace(/^Bearer\s+/i, '')
    token.value = ''
    spec = await (await request('openapi.json')).json()
    login.hidden = true
    workspace.hidden = nav.hidden = get('logout').hidden = false
    await render('docs')
  })
}
language()
window.addEventListener('pagehide', reset)
