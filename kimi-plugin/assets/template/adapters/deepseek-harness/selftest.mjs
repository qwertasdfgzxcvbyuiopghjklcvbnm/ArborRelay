// Node-level wiring and dispatch self-test for the DeepSeek Harness adapter.
//
// Usage: node selftest.mjs <governed-product-root>
// The Python regression test prepares a temporary ArborRelay fixture and invokes
// this file when Node.js is available. This is a deterministic host-contract
// simulation, not live DSH host verification.
import path from 'node:path'

const root = process.argv[2] || process.env.ARBORRELAY_DSH_TEST_ROOT
if (!root) {
  console.error('usage: node selftest.mjs <governed-product-root>')
  process.exit(2)
}
const { default: register } = await import(new URL('./index.js', import.meta.url).href)

const listeners = new Map()
const cwdBySession = new Map([
  ['session-main', path.join(root, '主工作区', 'DSH工作区')],
  ['session-helper', path.join(root, '主工作区', '其他工作区')],
  ['session-unbound', path.join(root, '主工作区', 'DSH工作区')],
])
const environmentBySession = new Map()
const ctx = {
  on(event, callback) {
    listeners.set(event, callback)
  },
  workingDirectory: {
    environment(session) {
      return environmentBySession.get(session.id)
    },
    async ensure(agent, signal) {
      if (signal?.aborted) throw signal.reason || new Error('aborted')
      const current = cwdBySession.get(agent.id)
      if (!current) throw new Error('missing fake host cwd')
      const access = listeners.get('working-directory/access')
      return access
        ? access({ agent, path: null, signal }, async () => current)
        : current
    },
  },
}
await register(ctx, { workspaceRoot: root })

const preExecute = listeners.get('tools/pre-execute')
const execute = listeners.get('tools/execute')
if (!preExecute || !execute || !listeners.get('working-directory/access')) {
  console.error('adapter did not register all required DSH host hooks')
  process.exit(2)
}

const allow = async () => ({ kind: 'allow' })
function makeExec(name, args, sessionId = 'session-main', extra = {}) {
  return {
    name,
    arguments: args,
    token: Symbol(),
    agent: { id: sessionId, session: { id: sessionId } },
    signal: new AbortController().signal,
    ...extra,
  }
}

async function call(exec, body = async () => {
  const cwd = await ctx.workingDirectory.ensure(exec.agent, exec.signal)
  return { isError: false, value: { cwd }, content: [{ type: 'text', text: cwd }] }
}) {
  try {
    const pre = await preExecute(exec, allow)
    if (pre?.kind === 'deny') {
      return { isError: true, error: { message: pre.reason }, content: [] }
    }
    return await execute(exec, () => body(exec))
  } catch (error) {
    return { isError: true, error: { message: String(error?.message || error) }, content: [] }
  }
}

const results = []
async function check(name, expected, action) {
  const result = await action()
  const actual = result?.isError ? 'deny' : 'allow'
  results.push({ name, expected, actual, pass: actual === expected, reason: result?.error?.message || null })
}

await check('main Agent absolute write inside own workspace', 'allow', () =>
  call(makeExec('write', { file_path: path.join(root, '主工作区', 'DSH工作区', 'absolute.txt'), content: 'ok' })))
await check('main Agent relative write resolves from Host Session cwd', 'allow', () =>
  call(makeExec('write', { file_path: 'relative.txt', content: 'ok' })))
await check('main Agent apply_patch relative target is governed', 'allow', () =>
  call(makeExec('apply_patch', { input: ['*** Begin Patch', '*** Update File: relative-patch.txt', '*** End Patch'].join('\n') })))
await check('main Agent reads credential file', 'deny', () =>
  call(makeExec('read', { file_path: path.join(root, '.governance', 'accounts', 'accounts.json') })))
await check('main Agent reads governance registry', 'deny', () =>
  call(makeExec('read', { file_path: path.join(root, '.governance', 'state', 'registry.json') })))
await check('ordinary Agent relative write inside own workspace', 'allow', () =>
  call(makeExec('write', { file_path: 'own-relative.txt', content: 'ok' }, 'session-helper')))
await check('ordinary Agent relative write to sibling workspace', 'deny', () =>
  call(makeExec('write', { file_path: '../DSH工作区/sibling-relative.txt', content: 'no' }, 'session-helper')))
await check('unbound session is denied by default', 'deny', () =>
  call(makeExec('write', { file_path: 'unbound.txt', content: 'no' }, 'session-unbound')))

await check('non-local DSH environment is denied', 'deny', async () => {
  const exec = makeExec('read', { file_path: 'README.md' }, 'session-main', { environment: { id: 'remote', cwd: '/remote' } })
  return call(exec)
})

await check('nested bound call inherits and rejects a remote parent environment', 'deny', () =>
  call(makeExec('read', { file_path: 'README.md' }, 'session-main', { parent: { token: Symbol(), environment: { id: 'remote', cwd: '/remote' } } })))

await check('cwd changed between pre-execute and dispatch is re-evaluated', 'deny', async () => {
  const exec = makeExec('write', { file_path: 'cwd-drift.txt', content: 'no' })
  const pre = await preExecute(exec, allow)
  if (pre?.kind === 'deny') return { isError: true, error: { message: pre.reason } }
  cwdBySession.set('session-main', path.dirname(root))
  try {
    return await execute(exec, async () => ({ isError: false, value: {}, content: [] }))
  } finally {
    cwdBySession.set('session-main', path.join(root, '主工作区', 'DSH工作区'))
  }
})

await check('cwd changed before executor ensure is rejected', 'deny', () =>
  call(makeExec('write', { file_path: 'cwd-drift-during-tool.txt', content: 'no' }), async (exec) => {
    cwdBySession.set('session-main', path.join(root, '主工作区', '其他工作区'))
    try {
      const cwd = await ctx.workingDirectory.ensure(exec.agent, exec.signal)
      return { isError: false, value: { cwd }, content: [] }
    } finally {
      cwdBySession.set('session-main', path.join(root, '主工作区', 'DSH工作区'))
    }
  }))

await check('Host cwd change after executor captures cwd does not retarget that operation', 'allow', async () => {
  try {
    return await call(makeExec('write', { file_path: 'captured-cwd.txt', content: 'ok' }), async (exec) => {
      const cwd = await ctx.workingDirectory.ensure(exec.agent, exec.signal)
      cwdBySession.set('session-main', path.join(root, '主工作区', '其他工作区'))
      return { isError: false, value: { cwd }, content: [] }
    })
  } finally {
    cwdBySession.set('session-main', path.join(root, '主工作区', 'DSH工作区'))
  }
})

let firstEntered
let releaseFirst
const firstStarted = new Promise((resolve) => { firstEntered = resolve })
const firstGate = new Promise((resolve) => { releaseFirst = resolve })
let secondEntered = false
const first = call(makeExec('write', { file_path: 'parallel-one.txt', content: '1' }), async (exec) => {
  firstEntered()
  await firstGate
  const cwd = await ctx.workingDirectory.ensure(exec.agent, exec.signal)
  return { isError: false, value: { cwd }, content: [] }
})
await firstStarted
const second = call(makeExec('write', { file_path: 'parallel-two.txt', content: '2' }), async (exec) => {
  secondEntered = true
  const cwd = await ctx.workingDirectory.ensure(exec.agent, exec.signal)
  return { isError: false, value: { cwd }, content: [] }
})
await new Promise((resolve) => setImmediate(resolve))
const serialized = !secondEntered
releaseFirst()
const [firstResult, secondResult] = await Promise.all([first, second])
results.push({ name: 'parallel root calls in one Session are serialized', expected: 'allow', actual: firstResult?.isError || secondResult?.isError ? 'deny' : serialized ? 'allow' : 'deny', pass: serialized && !firstResult?.isError && !secondResult?.isError, reason: serialized ? null : 'second tool body entered before first completed' })

await check('nested tool call inherits the active Session cwd lease', 'allow', () =>
  call(makeExec('write', { file_path: 'parent.txt', content: 'ok' }), async (exec) => {
    const nested = makeExec('read', { file_path: 'relative.txt' }, 'session-main', { parent: { token: exec.token, environment: undefined } })
    return call(nested)
  }))

await check('nested same-Session call with a mismatched parent token is denied', 'deny', () =>
  call(makeExec('write', { file_path: 'parent-token.txt', content: 'ok' }), async () => {
    const nested = makeExec('read', { file_path: 'relative.txt' }, 'session-main', { parent: { token: Symbol(), environment: undefined } })
    return call(nested)
  }))

await check('nested subagent call receives its own Session cwd lease', 'allow', () =>
  call(makeExec('todo_write', { todos: [] }, 'session-main'), async (exec) => {
    const nested = makeExec('write', { file_path: 'child-own.txt', content: 'ok' }, 'session-helper', { parent: { token: exec.token, environment: undefined } })
    return call(nested)
  }))

await check('Shell remains disabled even with a trusted cwd', 'deny', () =>
  call(makeExec('pwsh', { command: 'Get-ChildItem' })))

const ok = results.every((item) => item.pass)
console.log(JSON.stringify({ ok, adapter: 'deepseek-harness', root, cases: results }, null, 2))
process.exit(ok ? 0 : 1)
