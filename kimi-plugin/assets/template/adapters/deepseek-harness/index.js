import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'

const PLUGIN_DIR = path.dirname(fileURLToPath(import.meta.url))
const BRIDGE_PATH = path.join(PLUGIN_DIR, 'deepseek_harness_bridge.py')
const BRIDGE_RELATIVE = path.join('adapters', 'deepseek-harness', 'deepseek_harness_bridge.py')
const activeCwds = new Map()
const activeRootSessions = new Set()
const activeRootTokens = new Map()
const sessionQueues = new Map()

// Require the host-owned services used to bind policy to the exact Session cwd.
export const inject = ['tools', 'workingDirectory']

function normalizePath(value) {
  const text = typeof value === 'string' ? value.trim() : ''
  return text && !/\$\{[A-Za-z_][A-Za-z0-9_]*\}/.test(text) ? text : ''
}

function governedRoot(config) {
  const configured = normalizePath(config?.workspaceRoot)
  const environment = normalizePath(process.env.WORKSPACE_ROOT)
  if (!configured && !environment) return null
  let current = path.resolve(configured || environment)
  const stop = path.parse(current).root
  while (true) {
    if (fs.existsSync(path.join(current, '.governance', 'config.json'))) return current
    if (current === stop) return null
    current = path.dirname(current)
  }
}

function pythonInvocation(config) {
  if (typeof config?.pythonCommand === 'string' && config.pythonCommand.trim()) {
    return [config.pythonCommand.trim(), []]
  }
  return process.platform === 'win32' ? ['py', ['-3']] : ['python3', []]
}

function bridgePath(root) {
  if (fs.existsSync(BRIDGE_PATH)) return BRIDGE_PATH
  const candidate = path.join(root, BRIDGE_RELATIVE)
  return fs.existsSync(candidate) ? candidate : BRIDGE_PATH
}

function deny(reason, code = 'WORKSPACE_GUARD') {
  return {
    kind: 'deny',
    reason: String(reason || 'Workspace governance denied the tool call'),
    info: { name: 'shared-workspace-governance', code, reason: 'Workspace boundary' },
  }
}

function toolFailure(reason, code = 'WORKSPACE_GUARD') {
  const message = String(reason || 'Workspace governance denied the tool call')
  return {
    isError: true,
    error: { message, info: { name: 'ArborRelayGuardError', code } },
    content: [{ type: 'text', text: `Error: ${message}` }],
  }
}

async function hostSessionContext(ctx, exec) {
  const agent = exec?.agent
  if (!agent || typeof agent.id !== 'string' || !agent.session) {
    throw new Error('DSH tool execution is missing its authenticated runtime Agent/Session')
  }
  const selectedEnvironment = typeof ctx.workingDirectory?.environment === 'function'
    ? ctx.workingDirectory.environment(agent.session)
    : undefined
  const nonLocal = exec.environment !== undefined || exec.parent?.environment !== undefined || selectedEnvironment !== undefined
  if (nonLocal) return { sessionId: agent.id, cwd: null, nonLocal: true }
  if (typeof ctx.workingDirectory?.ensure !== 'function') {
    throw new Error('DSH host workingDirectory.ensure service is unavailable')
  }
  const cwd = await ctx.workingDirectory.ensure(agent, exec.signal)
  if (typeof cwd !== 'string' || !path.isAbsolute(cwd)) {
    throw new Error('DSH host returned a missing or non-absolute effective Session cwd')
  }
  return { sessionId: agent.id, cwd, nonLocal: false }
}

function runBridge(root, exec, hostCwd, config, nonLocal = false) {
  const bridge = bridgePath(root)
  if (!fs.existsSync(bridge)) {
    return { decision: 'deny', reason: 'Workspace guard bridge file is missing; refusing the tool call' }
  }
  const payload = {
    hook_event_name: 'PreToolUse',
    session_id: String(exec?.agent?.id || 'unknown'),
    workspace_root: root,
    host_cwd: hostCwd,
    non_local_environment: Boolean(nonLocal),
    cwd: hostCwd,
    tool_name: String(exec?.name || ''),
    tool_input: exec?.arguments && typeof exec.arguments === 'object' ? exec.arguments : {},
    config: {
      unboundSessionPolicy: config?.unboundSessionPolicy === 'pass-through' ? 'pass-through' : 'deny',
    },
  }
  const [command, baseArgs] = pythonInvocation(config)
  const timeout = Number.isFinite(config?.timeoutMs) && config.timeoutMs > 0 ? config.timeoutMs : 8000
  let result
  try {
    result = spawnSync(command, [...baseArgs, '-B', bridge], {
      cwd: root,
      input: JSON.stringify(payload),
      encoding: 'utf8',
      env: { ...process.env, WORKSPACE_ROOT: root },
      timeout,
      maxBuffer: 1024 * 1024,
    })
  } catch (error) {
    return { decision: 'deny', reason: `Workspace guard failed closed: ${String(error?.message || error)}` }
  }
  if (result.error) {
    return { decision: 'deny', reason: `Workspace guard failed closed: ${String(result.error.message || result.error)}` }
  }
  const stdout = String(result.stdout || '').trim()
  let decision
  try {
    const lastLine = stdout.split('\n').filter(Boolean).pop() || '{}'
    decision = JSON.parse(lastLine)
  } catch {
    return { decision: 'deny', reason: 'Workspace guard returned malformed JSON; refusing the tool call' }
  }
  if (result.status !== 0) {
    return { decision: 'deny', reason: `Workspace guard exited with status ${result.status}; refusing the tool call` }
  }
  if (decision?.decision !== 'allow' && decision?.decision !== 'deny') {
    return { decision: 'deny', reason: 'Workspace guard returned an unknown decision; refusing the tool call' }
  }
  return decision
}

async function withSessionQueue(sessionId, signal, action) {
  const previous = sessionQueues.get(sessionId) || Promise.resolve()
  let release
  const gate = new Promise((resolve) => { release = resolve })
  const queued = previous.then(() => gate)
  sessionQueues.set(sessionId, queued)
  await previous
  try {
    if (signal?.aborted) throw signal.reason || new Error('DSH tool execution was cancelled while waiting for the ArborRelay session guard')
    return await action()
  } finally {
    release()
    if (sessionQueues.get(sessionId) === queued) sessionQueues.delete(sessionId)
  }
}

function isAllowed(decision) {
  return decision?.decision === 'allow'
}

export default async function sharedWorkspaceGovernance(ctx, config = {}) {
  ctx.on('working-directory/access', async (request, next) => {
    // The official filesystem/search/shell tools call workingDirectory.ensure()
    // before resolving relative paths. If a Host move raced the final dispatch
    // check, reject when that ensure returns a different cwd; the executor never
    // receives the new path. A move after ensure is safe because the executor
    // keeps using the cwd value it already captured.
    if (request?.path !== null) return next()
    const sessionId = String(request?.agent?.id || '')
    const expected = activeCwds.get(sessionId)
    if (!expected) return next()
    const actual = await next()
    if (actual !== expected.cwd) {
      throw new Error('ArborRelay refused the DSH tool call because the Host Session cwd changed between policy admission and filesystem resolution')
    }
    return actual
  })

  ctx.on('tools/pre-execute', async (exec, next) => {
    const sessionId = String(exec?.agent?.id || '')
    // A sibling/nested call can reach pre-execute while the current Session's
    // tool body is still running. Defer its authoritative decision to the
    // serialized tools/execute wrapper instead of racing the active cwd lease.
    if (sessionId && activeCwds.has(sessionId)) return next()
    const root = governedRoot(config)
    if (!root) return deny('ArborRelay governance root is missing or cannot be resolved', 'WORKSPACE_GUARD_ERROR')
    let host
    try {
      host = await hostSessionContext(ctx, exec)
    } catch (error) {
      return deny(String(error?.message || error), 'WORKSPACE_CWD_UNAVAILABLE')
    }
    const decision = runBridge(root, exec, host.cwd, config, host.nonLocal)
    if (isAllowed(decision)) return next()
    return deny(decision?.reason || 'Workspace governance denied the tool call')
  })

  ctx.on('tools/execute', async (exec, next) => {
    const root = governedRoot(config)
    if (!root) return toolFailure('ArborRelay governance root is missing or cannot be resolved', 'WORKSPACE_GUARD_ERROR')

    const sessionId = String(exec?.agent?.id || '')
    if (!sessionId) return toolFailure('DSH tool execution is missing its authenticated Session', 'WORKSPACE_CWD_UNAVAILABLE')

    const executeUnderCwd = async (expectedLease = null, ownsLease = false) => {
      let host
      try {
        host = await hostSessionContext(ctx, exec)
      } catch (error) {
        return toolFailure(String(error?.message || error), 'WORKSPACE_CWD_UNAVAILABLE')
      }
      const decision = runBridge(root, exec, host.cwd, config, host.nonLocal)
      if (!isAllowed(decision)) {
        return toolFailure(decision?.reason || 'Workspace governance denied the tool call')
      }
      // Explicit pass-through means this Session is outside ArborRelay
      // governance; do not impose local cwd or dispatch-lease requirements.
      if (expectedLease && (decision.session_bound !== true || decision.agent_id !== expectedLease.agentId)) {
        return toolFailure('DSH Agent identity binding changed during a nested tool call; refusing dispatch', 'WORKSPACE_IDENTITY_MISMATCH')
      }
      if (decision.session_bound === false && decision.source === 'pass-through') {
        return next()
      }
      if (host.nonLocal || !host.cwd) {
        return toolFailure('ArborRelay-bound DSH Sessions require a validated local Host cwd', 'WORKSPACE_CWD_UNAVAILABLE')
      }
      if (expectedLease && host.cwd !== expectedLease.cwd) {
        return toolFailure('DSH Session cwd changed during a nested tool call; refusing dispatch', 'WORKSPACE_CWD_MISMATCH')
      }
      if (!ownsLease) return next()

      activeCwds.set(sessionId, { cwd: host.cwd, agentId: decision.agent_id, token: exec.token })
      try {
        return await next()
      } finally {
        activeCwds.delete(sessionId)
      }
    }

    // Nested calls inherit an active bound lease when one exists. If their
    // parent was explicitly pass-through, re-evaluate the current binding:
    // an operator may have bound the Session while the parent tool was running.
    if (exec?.parent != null) {
      const expectedLease = activeCwds.get(sessionId)
      if (expectedLease) {
        if (expectedLease.token !== exec.parent.token) {
          return toolFailure('Nested DSH call does not belong to the active Session execution token', 'WORKSPACE_PARENT_MISMATCH')
        }
        return executeUnderCwd(expectedLease, false)
      }
      if (activeRootSessions.has(sessionId)) {
        if (activeRootTokens.get(sessionId) !== exec.parent.token) {
          return toolFailure('Nested DSH call does not match the active parent execution', 'WORKSPACE_PARENT_MISMATCH')
        }
        return executeUnderCwd(null, true)
      }
      // A nested call can target a different Session (for example, a subagent).
      // It needs its own queue unless it inherits an already active same-Session
      // root dispatch.
      return withSessionQueue(sessionId, exec?.signal, async () => {
        activeRootSessions.add(sessionId)
        activeRootTokens.set(sessionId, exec.token)
        try {
          return await executeUnderCwd(null, true)
        } finally {
          activeRootSessions.delete(sessionId)
          activeRootTokens.delete(sessionId)
        }
      })
    }

    // DSH can dispatch sibling calls concurrently. Serialize the final policy
    // check and body per bound Session so one call cannot overwrite another
    // call's expected cwd while its tool body is resolving paths.
    return withSessionQueue(sessionId, exec?.signal, async () => {
      activeRootSessions.add(sessionId)
      activeRootTokens.set(sessionId, exec.token)
      try {
        return await executeUnderCwd(null, true)
      } finally {
        activeRootSessions.delete(sessionId)
        activeRootTokens.delete(sessionId)
      }
    })
  })
}
