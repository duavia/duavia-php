'use strict'

const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const {stripTypeScriptTypes} = require('node:module')
const {runInNewContext} = require('node:vm')

const {roots, pages, valid} = JSON.parse(readFileSync(0, 'utf8'))
const verified = new Set(valid)
const guides = new Map(pages.map(page => [page.path, page]))
const languages = ['en', 'ro', 'de', 'fr', 'es', 'it']

function resolve(read, catalog, checks) {
  const paths = read('locales/admin/documentation.ts')
  const helper = read('locales/admin/installationHelp.ts')
    .replace("import {documentationPaths} from './documentation'", () => paths)
    .replace("import installationErrors from './installationErrors.json'",
      () => 'const installationErrors = ' + JSON.stringify(catalog))
    .replace('export {installationErrors}', '')
  const source = stripTypeScriptTypes(helper).replace(/^export /gm, '')
  const script = source + `
    JSON.stringify(${JSON.stringify(checks)}.map(({lang, code}) => {
      const id = installationIssue(code.endsWith('-') ? code + 'dvcheck' : code)
      return [id, installationHelpPath(lang, id)]
    }))`
  return JSON.parse(runInNewContext(script, Object.create(null), {
    timeout: 2000, contextCodeGeneration: {strings: false, wasm: false}
  }))
}

function branch(script, variable, lang) {
  const branches = script.split('case "$' + variable + '" in')[1]?.split('esac')[0]
  const pattern = lang === 'en' ? '*' : [...lang].map(c => '[' + c.toUpperCase() + c + ']').join('') + '*'
  const label = pattern + ')'
  const line = branches?.split('\n').map(s => s.trim()).find(s => s.startsWith(label))
  return line?.slice(label.length).trim()
}

function routes(read, launcher, edition) {
  const shell = read('deploy/native/help.sh')
  const messages = read('deploy/cli/messages.py')
  const cli = read('deploy/cli/troubleshooting.py')
  const names = JSON.parse('[' + messages.match(/^LANGUAGES\s*=\s*\(([^)]*)\)/m)[1] + ']')
  const paths = JSON.parse('[' + messages.match(/"troubleshooting":\s*\(([^)]*)\)/)[1] + ']')
  const issue = edition === 'php' ? 'installer-archive' : 'js-java-core'
  const templates = shell.includes("https://duavia.eu/%s/%s/\\n' \"$guide_path\" \"$1\"")
    && cli.includes("https://duavia.eu/{msg('troubleshooting')}/{issue}/")
    && launcher.includes("https://duavia.eu/%s/" + issue + "/\\n' \"$path\"")
  const routes = new Map()
  for (const lang of languages) {
    const path = paths[names.indexOf(lang)]
    if (templates && path && branch(shell, 'language', lang) === 'language=' + lang + '; guide_path=' + path + ' ;;'
        && branch(launcher, 'lang', lang) === 'path=' + path + ' ;;') {
      routes.set(lang, '/' + path + '/')
    }
  }
  return routes
}

function verify(edition) {
  const root = roots[edition]
  const core = edition === 'php' ? root : join(root, 'core')
  const read = path => readFileSync(join(core, path), 'utf8')
  const catalog = JSON.parse(read('locales/admin/installationErrors.json'))
  const paths = routes(read, readFileSync(join(root, 'duavia'), 'utf8'), edition)
  const checks = []
  for (const [id, codes] of Object.entries(catalog)) {
    for (const code of codes) {
      for (const lang of languages) checks.push({lang, id, code})
    }
  }
  const resolved = resolve(read, catalog, checks)
  let passed = 0
  for (const [index, {lang, id, code}] of checks.entries()) {
    const [target, path] = resolved[index]
    const page = guides.get(path)
    if (target === id && paths.has(lang) && path === paths.get(lang) + id + '/'
        && verified.has(path) && page?.id === id && page.lang === lang
        && Array.isArray(page.messages) && page.messages.includes(code)) passed++
  }
  return {total: checks.length, passed}
}

process.stdout.write(JSON.stringify({php: verify('php'), js: verify('js'), java: verify('java')}))
