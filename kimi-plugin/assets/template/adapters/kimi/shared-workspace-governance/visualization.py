"""自动为每个登记节点生成并刷新本地子树可视化程序。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REQUIRED_FILES = ("可视化.html", "可视化服务.js", "package.json", "启动可视化.cmd", "启动可视化.sh")

PACKAGE = """{
  "name": "workspace-tree-view",
  "private": true,
  "type": "module",
  "scripts": {
    "dev": "node 可视化服务.js"
  }
}
"""

LAUNCH_CMD = "@echo off\r\nnpm run dev -- --open\r\n"
LAUNCH_SH = "#!/bin/sh\nnpm run dev -- --open\n"

SERVER = r'''import fs from 'node:fs'
import path from 'node:path'
import http from 'node:http'
import crypto from 'node:crypto'
import os from 'node:os'
import { spawn, spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const ROOT_NODE = __ROOT_NODE_JSON__
const HERE = path.dirname(fileURLToPath(import.meta.url))

function findRoot(start) {
  const explicit = process.env.WORKSPACE_ROOT
  const usable = explicit && !/\$\{[A-Za-z_][A-Za-z0-9_]*\}/.test(explicit) ? explicit : ''
  let current = path.resolve(usable || start)
  while (true) {
    if (fs.existsSync(path.join(current, '.governance', 'config.json'))) return current
    const parent = path.dirname(current)
    if (parent === current) throw new Error('Workspace root not found')
    current = parent
  }
}

const ROOT = findRoot(process.cwd())
const REGISTRY = path.join(ROOT, '.governance', 'state', 'registry.json')
const CONFIG = JSON.parse(fs.readFileSync(path.join(ROOT, '.governance', 'config.json'), 'utf8'))
const WORKSPACE_FOLDER = CONFIG.workspaceFolder ?? '主工作区'
const WORK_ROOT = path.resolve(ROOT, WORKSPACE_FOLDER)
const GOVERNANCE = path.join(ROOT, '.governance', 'governance.py')

function primaryArborRelay(nodeId) {
  if (!nodeId) return null
  const registry = JSON.parse(fs.readFileSync(REGISTRY, 'utf8'))
  function resolve(id) {
    if (!id) return null
    const parent = id.includes('/') ? id.slice(0, id.lastIndexOf('/')) : null
    const expected = resolve(parent)
    const candidates = Object.entries(registry.nodes?.[id]?.members || {}).filter(([, role]) => role === 'worktree').map(([agent]) => agent)
    const inherited = candidates.filter(agent => (registry.agents?.[agent]?.worktree_id ?? null) === expected)
    if (inherited.length) return inherited.sort()[0]
    if (candidates.includes(expected)) return expected
    return candidates.sort()[0] || null
  }
  return resolve(nodeId)
}

const ACTOR_ID = process.env.WORKSPACE_AGENT_ID || primaryArborRelay(ROOT_NODE)
const CSRF_TOKEN = crypto.randomBytes(32).toString('hex')

function authorizeMutation(request) {
  const rawHost = String(request.headers.host || '').toLowerCase()
  const hostName = rawHost.startsWith('[') ? rawHost.slice(1, rawHost.indexOf(']')) : rawHost.split(':')[0]
  if (!['127.0.0.1', 'localhost', '::1'].includes(hostName)) return false
  const expectedOrigin = `http://${rawHost}`
  const origin = String(request.headers.origin || '').toLowerCase()
  const site = request.headers['sec-fetch-site']
  const supplied = Buffer.from(String(request.headers['x-arborrelay-csrf'] || ''))
  const expected = Buffer.from(CSRF_TOKEN)
  if (origin !== expectedOrigin || (site && !['same-origin', 'same-site'].includes(site))) return false
  return supplied.length === expected.length && crypto.timingSafeEqual(supplied, expected)
}

function snapshot() {
  const registry = JSON.parse(fs.readFileSync(REGISTRY, 'utf8'))
  const nodes = []
  const problems = []
  for (const [id, node] of Object.entries(registry.nodes || {})) {
    if (id !== ROOT_NODE && !id.startsWith(ROOT_NODE + '/')) continue
    const nodePath = path.join(WORK_ROOT, ...id.split('/'))
    let exists = false
    try { exists = fs.statSync(nodePath).isDirectory() } catch (error) {
      if (!['ENOENT', 'ENOTDIR'].includes(error?.code)) throw error
    }
    if (!exists) problems.push(`节点目录缺失：${id}`)
    const members = Object.entries(node.members || {}).map(([agentId, role]) => ({
      agent_id: agentId,
      role,
      function_id: registry.agents?.[agentId]?.function_id || agentId,
      platform: registry.agents?.[agentId]?.platform || 'unknown',
      worktree_id: registry.agents?.[agentId]?.worktree_id ?? null,
    }))
    nodes.push({
      id, parent: id.includes('/') ? id.slice(0, id.lastIndexOf('/')) : null,
      members, created_at: node.created_at || null,
      path: nodePath, exists,
    })
  }
  nodes.sort((a, b) => a.id.localeCompare(b.id, 'zh-CN'))
  if (!nodes.some(node => node.id === ROOT_NODE)) problems.push(`当前节点未登记：${ROOT_NODE}`)
  const payload = {root: ROOT_NODE, workspaceRoot: ROOT, actor: ACTOR_ID, nodes, problems, generatedAt: new Date().toISOString()}
  const hash = crypto.createHash('sha256').update(JSON.stringify({root: ROOT_NODE, nodes, problems})).digest('hex')
  return { ...payload, hash }
}

function sendJson(response, status, value) {
  const body = JSON.stringify(value)
  response.writeHead(status, {'Content-Type': 'application/json; charset=utf-8', 'Content-Length': Buffer.byteLength(body), 'Cache-Control': 'no-store'})
  response.end(body)
}
function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)) }
async function treeResponse(since, response) {
  if (response.destroyed) return null
  let current = snapshot()
  if (!since || since !== current.hash) return current
  const deadline = Date.now() + 15000
  while (Date.now() < deadline) {
    await sleep(400)
    if (response.destroyed) return null
    current = snapshot()
    if (current.hash !== since) return current
  }
  return { unchanged: true, hash: since, root: ROOT_NODE }
}
function runGovernance(args, cwd = ROOT, timeout = 20000) {
  const command = process.platform === 'win32' ? 'py' : 'python3'
  const prefix = process.platform === 'win32' ? ['-3', '-B'] : ['-B']
  const result = spawnSync(command, [...prefix, GOVERNANCE, ...args], {
    cwd, env: {...process.env, WORKSPACE_ROOT: ROOT, WORKSPACE_AGENT_ID: ACTOR_ID || ''}, encoding: 'utf8', timeout,
  })
  const output = String(result.stdout || '') + String(result.stderr || '')
  if (result.status !== 0) throw new Error(output.trim() || '治理命令执行失败')
  try { return JSON.parse(result.stdout || '{}') } catch { return { output } }
}
async function readJsonBody(request) {
  if (!/^application\/json(?:\s*;|$)/i.test(String(request.headers['content-type'] || ''))) {
    throw new Error('仅接受 application/json 请求')
  }
  let text = ''
  for await (const chunk of request) {
    text += chunk
    if (text.length > 32768) throw new Error('请求过大')
  }
  return JSON.parse(text || '{}')
}
function parseArgs() {
  const args = process.argv.slice(2)
  const result = { host: '127.0.0.1', port: 0, open: false }
  for (let index = 0; index < args.length; index++) {
    const arg = args[index]
    if (arg === '--open') result.open = true
    else if (arg === '--host') result.host = args[++index]
    else if (arg === '--port') result.port = Number(args[++index])
    else if (arg.startsWith('--port=')) result.port = Number(arg.slice(7))
    else if (arg.startsWith('--host=')) result.host = arg.slice(7)
  }
  if (!Number.isInteger(result.port) || result.port < 0 || result.port > 65535) throw new Error('Invalid port')
  if (!['127.0.0.1', '::1', 'localhost'].includes(result.host)) {
    throw new Error('工作树可视化服务仅允许绑定本机回环地址；远程访问请使用经过认证的安全隧道')
  }
  return result
}

const options = parseArgs()
const server = http.createServer(async (request, response) => {
  try {
    const url = new URL(request.url, 'http://localhost')
    if (request.method === 'POST' && url.pathname.startsWith('/api/')) {
      if (!authorizeMutation(request)) {
        sendJson(response, 403, { error: '跨站请求或缺少有效的本地 CSRF 令牌' })
        return
      }
    }
    if (request.method === 'POST' && url.pathname === '/api/move') {
      try {
        const body = await readJsonBody(request)
        const source = String(body.source || '')
        const target = body.target ? String(body.target) : null
        if (!source.startsWith(ROOT_NODE + '/') && source !== ROOT_NODE) {
          sendJson(response, 403, { error: '不能移动当前节点之外的工作区' })
          return
        }
        const result = runGovernance(['move-node', '--agent-id', ACTOR_ID || '', '--old', source, ...(target ? ['--new-parent', target] : []), '--new-name', source.split('/').pop()])
        sendJson(response, 200, { ok: true, result, actor: ACTOR_ID })
      } catch (error) { sendJson(response, 409, { error: String(error?.message || error) }) }
      return
    }
    if (request.method === 'POST' && url.pathname === '/api/open') {
      try {
        const body = await readJsonBody(request)
        const source = String(body.source || '')
        if (source !== ROOT_NODE && !source.startsWith(ROOT_NODE + '/')) {
          sendJson(response, 403, { error: '不能打开当前节点之外的工作区' })
          return
        }
        const registry = JSON.parse(fs.readFileSync(REGISTRY, 'utf8'))
        if (!Object.prototype.hasOwnProperty.call(registry.nodes || {}, source)) {
          sendJson(response, 404, { error: '工作区未登记' })
          return
        }
        const folder = path.join(WORK_ROOT, ...source.split('/'))
        if (!fs.existsSync(folder) || !fs.statSync(folder).isDirectory()) {
          sendJson(response, 404, { error: `工作区文件夹不存在：${source}` })
          return
        }
        const command = process.platform === 'win32' ? 'explorer.exe' : process.platform === 'darwin' ? 'open' : 'xdg-open'
        await new Promise((resolve, reject) => {
          const child = spawn(command, [folder], { detached: true, stdio: 'ignore' })
          child.once('error', reject)
          child.once('spawn', () => { child.unref(); resolve() })
        })
        sendJson(response, 200, { ok: true, path: folder })
      } catch (error) { sendJson(response, 409, { error: String(error?.message || error) }) }
      return
    }
    if (request.method === 'POST' && url.pathname === '/api/delete') {
      try {
        const body = await readJsonBody(request)
        const source = String(body.source || '')
        const mode = String(body.mode || 'single-move-files')
        if (!['recursive', 'single-delete-files', 'single-move-files'].includes(mode)) {
          sendJson(response, 400, { error: '删除模式无效' })
          return
        }
        if (['', '.', WORKSPACE_FOLDER, path.basename(ROOT)].includes(source) || path.resolve(source) === ROOT) {
          sendJson(response, 200, { requiresUninstall: true, question: '是否彻底卸载？' })
          return
        }
        if (body.confirm !== true) {
          sendJson(response, 400, { error: '删除工作区必须确认' })
          return
        }
        if (source !== ROOT_NODE && !source.startsWith(ROOT_NODE + '/')) {
          sendJson(response, 403, { error: '不能删除当前节点之外的工作区' })
          return
        }
        const result = runGovernance(['delete-workspace', '--agent-id', ACTOR_ID || '', '--node', source, '--confirm', '--mode', mode])
        sendJson(response, 200, { ok: true, result, actor: ACTOR_ID })
      } catch (error) { sendJson(response, 409, { error: String(error?.message || error) }) }
      return
    }
    if (request.method === 'POST' && url.pathname === '/api/uninstall') {
      try {
        const body = await readJsonBody(request)
        if (body.confirm !== true) {
          sendJson(response, 400, { error: '整体卸载必须确认' })
          return
        }
        // The Node host may itself have ROOT as its current directory. Move the
        // parent process out before asking the helper to remove the workspace;
        // Windows refuses to delete a directory that is another process's cwd.
        const temporaryCwd = os.tmpdir()
        process.chdir(temporaryCwd)
        server.close(() => process.exit(0))
        const result = runGovernance(['uninstall-workspace', '--agent-id', ACTOR_ID || '', '--confirm'], temporaryCwd, 180000)
        sendJson(response, 200, { ok: true, result, actor: ACTOR_ID })
      } catch (error) { sendJson(response, 409, { error: String(error?.message || error) }) }
      return
    }
    if (request.method === 'POST' && url.pathname === '/api/shutdown') {
      sendJson(response, 200, { ok: true })
      setImmediate(() => server.close(() => process.exit(0)))
      return
    }
    if (url.pathname === '/api/tree') {
      const result = await treeResponse(url.searchParams.get('since'), response)
      if (!response.destroyed && result !== null) sendJson(response, 200, result)
      return
    }
    if (url.pathname === '/health') {
      sendJson(response, 200, { ok: true, root: ROOT_NODE })
      return
    }
    if (url.pathname === '/' || url.pathname === '/index.html' || url.pathname === '/可视化.html') {
      const content = fs.readFileSync(path.join(HERE, '可视化.html'), 'utf8')
        .replace('__ARBORRELAY_CSRF_TOKEN__', CSRF_TOKEN)
      response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer' })
      response.end(content)
      return
    }
    sendJson(response, 404, { error: 'not_found' })
  } catch (error) { if (!response.destroyed) sendJson(response, 500, { error: String(error?.message || error) }) }
})
server.listen(options.port, options.host, () => {
  const address = server.address()
  const url = `http://${options.host}:${address.port}/`
  console.log(`WORKSPACE_TREE_URL=${url}`)
  console.log(`WORKSPACE_TREE_ROOT=${ROOT_NODE}`)
  console.log(`WORKSPACE_TREE_ACTOR=${ACTOR_ID}`)
  if (options.open) {
    const command = process.platform === 'win32' ? 'cmd' : process.platform === 'darwin' ? 'open' : 'xdg-open'
    const args = process.platform === 'win32' ? ['/c', 'start', '', url] : [url]
    const child = spawn(command, args, { detached: true, stdio: 'ignore' })
    child.unref()
  }
})
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => server.close(() => process.exit(0)))
'''

HTML = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>工作区</title>
<style>
:root{--ink:oklch(0.25 0.025 210);--muted:oklch(0.46 0.02 210);--paper:oklch(0.985 0.006 155);--panel:oklch(0.96 0.009 155);--line:oklch(0.82 0.02 190);--accent:oklch(0.48 0.09 190);--accent-dark:oklch(0.35 0.07 190);--good:oklch(0.47 0.11 155);--bad:oklch(0.52 0.16 35)}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.65 "Segoe UI","Microsoft YaHei","PingFang SC",sans-serif}button,input,select{font:inherit}button{cursor:pointer}.shell{max-width:1400px;margin:auto;padding:22px 20px 34px}.top{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap}.identity{display:flex;gap:12px;align-items:center}.mark{width:40px;height:40px;color:var(--accent)}
h1{font-size:clamp(24px,4vw,36px);line-height:1.2;margin:0}#rootPath{margin:5px 0 0;color:var(--muted)}#actor{color:var(--accent-dark);font-weight:650}.actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.btn{min-height:44px;border:1px solid var(--line);background:var(--panel);color:var(--ink);padding:8px 13px;border-radius:8px}.btn:hover{background:oklch(0.92 0.018 180)}.btn.primary{background:var(--accent-dark);color:oklch(0.98 0.01 150);border-color:var(--accent-dark)}.btn.danger{color:var(--bad)}
#trashDrop{width:48px;height:48px;display:grid;place-items:center;border:1px dashed var(--bad);border-radius:50%;background:var(--panel);color:var(--bad)}#trashDrop svg{width:27px;height:27px}#trashDrop.drop-target{outline:3px solid var(--bad);background:oklch(0.93 0.03 40)}
.btn:focus-visible,input:focus-visible,select:focus-visible,.tree-node:focus-visible{outline:3px solid oklch(0.68 0.12 190);outline-offset:3px}.statusbar{display:flex;gap:16px;align-items:center;flex-wrap:wrap;margin:18px 0 14px;padding:11px 0;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}.live{display:inline-flex;align-items:center;gap:7px}.dot{width:9px;height:9px;border-radius:50%;background:var(--good)}.dot.off{background:var(--bad)}.stats{margin-left:auto;display:flex;gap:14px;flex-wrap:wrap}.stat{color:var(--muted)}.stat strong{color:var(--ink)}
.tools{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:12px}.search{min-height:44px;flex:1;min-width:220px;max-width:520px;border:1px solid var(--line);border-radius:8px;background:var(--panel);color:var(--ink);padding:8px 12px}#topDrop{margin:10px 0 14px;padding:9px;border:1px dashed var(--accent);border-radius:8px;color:var(--accent-dark);text-align:center}#topDrop.drop-target{outline:3px solid var(--accent);background:oklch(0.92 0.025 180)}
#canvasWrap{overflow:auto;border-top:1px solid var(--line);border-bottom:1px solid var(--line);background:oklch(0.975 0.008 165)}#treeCanvas{display:block;min-width:100%;height:auto}.tree-link{stroke:var(--line);stroke-width:2;fill:none}.tree-node{cursor:pointer}.tree-node circle{fill:var(--paper);stroke:var(--accent-dark);stroke-width:2.2;transition:fill .15s,stroke-width .15s}.tree-node:hover circle{fill:oklch(0.92 0.025 180);stroke-width:3.2}.tree-node text{fill:var(--ink);font-size:15px;text-anchor:middle;dominant-baseline:middle;pointer-events:none}.tree-node.dragging{opacity:.45}.tree-node.drop-target circle{stroke:var(--good);stroke-width:4;fill:oklch(0.92 0.025 155)}.tree-node.collapsed circle{stroke-dasharray:4 3}.empty{padding:28px;color:var(--muted)}#error{display:none;margin:12px 0;padding:12px;border:1px solid var(--bad);border-radius:8px;color:var(--bad)}#message{min-height:28px;color:var(--accent-dark);margin:8px 0}
footer{margin-top:16px;color:var(--muted);font-size:13px}dialog{width:min(540px,calc(100vw - 32px));border:1px solid var(--line);border-radius:12px;background:var(--paper);color:var(--ink);padding:20px}dialog::backdrop{background:oklch(0.2 0.02 210 / .45)}.dialog-actions{display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap;margin-top:18px}.dialog-field{display:grid;gap:8px}.dialog-field select{min-height:44px;background:var(--panel);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:8px}.delete-choice{display:grid;gap:8px}.delete-choice .btn{text-align:left}.hint{color:var(--muted);font-size:13px}
@media(max-width:600px){.shell{padding:16px 12px 28px}.stats{margin-left:0}.search{min-width:100%}.top{gap:12px}}@media(prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
</style>
</head>
<body>
<main class="shell">
  <header class="top">
    <div class="identity"><svg class="mark" viewBox="0 0 40 40" fill="none" aria-hidden="true"><path d="M8 9h10v8H8zM22 23h10v8H22zM8 23h10v8H8zM13 17v6m0-6h9v6" stroke="currentColor" stroke-width="2.4"/><path d="M20 5v20" stroke="currentColor" stroke-width="2.4"/></svg><div><h1>工作区</h1><p id="rootPath"></p><p id="actor"></p></div></div>
    <div class="actions"><button class="btn" id="expandAll" type="button">全部展开</button><button class="btn" id="collapseAll" type="button">智能折叠</button><button class="btn primary" id="refresh" type="button">立即刷新</button><button id="trashDrop" type="button" data-drop-id="__TRASH__" aria-label="将节点拖入垃圾桶删除"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3m-9 0 1 13h10l1-13M10 11v6m4-6v6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg></button></div>
  </header>
  <section class="statusbar" aria-live="polite"><span class="live"><span class="dot" id="liveDot"></span><span id="liveText">正在连接</span></span><span id="updated">尚未读取</span><div class="stats"><span class="stat">节点 <strong id="nodeCount">0</strong></span><span class="stat">成员 <strong id="memberCount">0</strong></span><span class="stat">异常 <strong id="problemCount">0</strong></span></div></section>
  <section class="tools" aria-label="树筛选"><input class="search" id="search" type="search" placeholder="筛选节点、Agent 或功能" aria-label="筛选节点、Agent 或功能"></section>
  <div id="error" role="alert"></div><div id="message" aria-live="polite"></div>
  <div id="canvasWrap"><svg id="treeCanvas" role="tree" aria-label="当前节点完整圆树" viewBox="0 0 1200 700"><g id="links"></g><g id="nodes"></g></svg></div>
  <footer>点击圆节点打开对应文件夹；Alt+点击可移动，Shift+点击可删除。拖节点到新父级可整体迁移目录及文件，拖入右上角垃圾桶可选择删除方式。</footer>
</main>
<dialog id="moveDialog" aria-labelledby="moveTitle"><h2 id="moveTitle">移动工作区</h2><p id="moveSource"></p><div class="dialog-field"><label for="moveTarget">新上级工作区</label><select id="moveTarget"></select></div><div class="dialog-actions"><button class="btn" value="cancel">取消</button><button class="btn primary" id="confirmMove" type="button">确认移动</button></div></dialog>
<dialog id="deleteDialog" aria-labelledby="deleteTitle"><h2 id="deleteTitle">选择删除方式</h2><p id="deleteSource"></p><div id="deleteChoices" class="delete-choice"><button class="btn danger" id="chooseRecursive" type="button">删除本节点及以下的所有节点</button><button class="btn" id="chooseSingle" type="button">仅删除本节点</button></div><div id="deleteConfirm" hidden><p id="deleteQuestion"></p><div class="dialog-actions"><button class="btn" value="cancel">取消</button><button class="btn danger" id="confirmDelete" type="button">确认删除</button></div></div><div id="fileChoice" hidden><p>是否删除本节点工作文件？</p><div class="dialog-actions"><button class="btn" id="keepFiles" type="button">否，移到上级目录</button><button class="btn danger" id="deleteFiles" type="button">是，删除工作文件</button></div></div><div class="dialog-actions"><button class="btn" value="cancel">取消</button></div></dialog>
<dialog id="uninstallDialog" aria-labelledby="uninstallTitle"><h2 id="uninstallTitle">是否彻底卸载？</h2><p>选择“否”不执行任何操作；选择“是”才会进入受保护的整体卸载流程。</p><div class="dialog-actions"><button class="btn" id="cancelUninstall" type="button">否</button><button class="btn danger" id="confirmUninstall" type="button">是，彻底卸载</button></div></dialog>
<script>
const ROOT_NODE = __ROOT_NODE_JSON__;
const state = { data: null, collapsed: new Set(), filter: '', connected: false, layout: new Map() }
const $ = id => document.getElementById(id)
const escapeHtml = value => String(value).replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]))
const isDescendant = (source, target) => target && target.startsWith(source + '/')
const depthOf = id => id.split('/').length - ROOT_NODE.split('/').length

function childrenOf(id) { return state.data.nodes.filter(node => node.parent === id).sort((a,b) => a.id.localeCompare(b.id, 'zh-CN')) }
function ensureCollapsed() {
  if (!state.data) return
  const crowded = state.data.nodes.length > 6
  for (const node of state.data.nodes) {
    const depth = depthOf(node.id)
    const children = childrenOf(node.id).length
    if (children && (depth >= 3 || (crowded && depth >= 2) || children > 4)) state.collapsed.add(node.id)
  }
}
function visibleChildren(id) { return state.collapsed.has(id) ? [] : childrenOf(id).filter(node => !state.filter || hasMatch(node)) }
function hasMatch(node) {
  if (!state.filter) return true
  const text = [node.id, ...node.members.flatMap(member => [member.agent_id, member.function_id, member.platform])].join(' ').toLowerCase()
  return text.includes(state.filter) || childrenOf(node.id).some(hasMatch)
}
function layoutTree() {
  const positions = new Map()
  let leaf = 0, maxDepth = 0
  function place(id, depth) {
    maxDepth = Math.max(maxDepth, depth)
    const children = visibleChildren(id)
    let x
    if (!children.length) { x = leaf * 130 + 70; leaf++ }
    else {
      const xs = children.map(child => place(child.id, depth + 1))
      x = xs.reduce((sum,value) => sum + value, 0) / xs.length
    }
    positions.set(id, {x, y: 65 + depth * 145})
    return x
  }
  if (state.data.nodes.some(node => node.id === ROOT_NODE)) place(ROOT_NODE, 0)
  state.layout = positions
  return {width: Math.max(1200, leaf * 130 + 100), height: Math.max(700, maxDepth * 145 + 180)}
}
function render() {
  if (!state.data) return
  $('rootPath').textContent = ROOT_NODE
  $('actor').textContent = `执行身份：${state.data.actor || '未确定'}`
  $('nodeCount').textContent = state.data.nodes.length
  $('memberCount').textContent = state.data.nodes.reduce((sum,node) => sum + node.members.length, 0)
  $('problemCount').textContent = state.data.problems.length
  $('updated').textContent = `更新于 ${new Date(state.data.generatedAt).toLocaleString()}`
  const size = layoutTree()
  const svg = $('treeCanvas')
  svg.setAttribute('viewBox', `0 0 ${size.width} ${size.height}`)
  svg.style.width = `${size.width}px`
  svg.style.height = `${size.height}px`
  if (!state.layout.has(ROOT_NODE)) {
    $('nodes').innerHTML = '<text x="70" y="70" class="empty">当前节点未登记，无法显示圆树。</text>'
    $('links').innerHTML = ''
    return
  }
  $('links').innerHTML = [...state.layout.entries()].filter(([id]) => id !== ROOT_NODE).map(([id, point]) => {
    const parent = state.data.nodes.find(node => node.id === id).parent
    const source = state.layout.get(parent)
    if (!source) return ''
    return `<line class="tree-link" x1="${source.x}" y1="${source.y + 27}" x2="${point.x}" y2="${point.y - 27}" />`
  }).join('')
  $('nodes').innerHTML = [...state.layout.entries()].map(([id, point]) => {
    const collapsed = state.collapsed.has(id)
    const label = collapsed ? '...' : id.split('/').pop()
    const action = collapsed ? '展开' : '打开'
    return `<g class="tree-node${collapsed ? ' collapsed' : ''}" data-drag-id="${escapeHtml(id)}" data-drop-id="${escapeHtml(id)}" data-node-id="${escapeHtml(id)}" draggable="true" tabindex="0" role="button" aria-label="${action} ${escapeHtml(id)}" transform="translate(${point.x},${point.y})"><title>${escapeHtml(id)}</title><circle r="27"></circle><text y="1">${escapeHtml(label)}</text></g>`
  }).join('')
}
async function getTree(since) {
  const response = await fetch(since ? `/api/tree?since=${encodeURIComponent(since)}` : '/api/tree', {cache: 'no-store'})
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json()
}
let loopBusy = false
async function loop() {
  if (loopBusy) return
  loopBusy = true
  try {
    const firstLoad = !state.data
    const data = await getTree(state.data?.hash || '')
    if (!data.unchanged) {
      state.data = data
      if (firstLoad) ensureCollapsed()
      render()
    }
    state.connected = true
    $('liveDot').classList.remove('off'); $('liveText').textContent = '实时同步'
  } catch {
    state.connected = false; $('liveDot').classList.add('off'); $('liveText').textContent = '连接中断，自动重试'
  } finally { loopBusy = false; setTimeout(loop, 500) }
}
const CSRF_TOKEN = '__ARBORRELAY_CSRF_TOKEN__'
async function postJson(url, body) {
  const response = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-ArborRelay-CSRF': CSRF_TOKEN}, body: JSON.stringify(body)})
  const data = await response.json()
  if (!response.ok) { const problem = new Error(data.error || `HTTP ${response.status}`); Object.assign(problem, data); throw problem }
  return data
}
async function finishOperation(message) {
  state.data = await getTree('')
  render(); $('message').textContent = message; $('liveText').textContent = '实时同步'
}
async function moveNode(source, target) {
  try { const result = await postJson('/api/move', {source, target: target || null}); await finishOperation(`已移动 ${source}${target ? ` → ${target}` : ' 到顶级工作区'}`); return result }
  catch (error) { $('message').textContent = `移动失败：${error.message}`; throw error }
}
async function deleteNode(source, mode) {
  try { const result = await postJson('/api/delete', {source, confirm: true, mode}); await finishOperation(`已删除 ${source}`); return result }
  catch (error) { if (error.requiresUninstall) { openUninstall(); return } $('message').textContent = `删除失败：${error.message}`; throw error }
}
function openUninstall() {
  $('uninstallDialog').showModal()
  $('cancelUninstall').onclick = () => { $('uninstallDialog').close(); $('message').textContent = '已取消卸载，未执行任何操作' }
  $('confirmUninstall').onclick = async () => {
    $('uninstallDialog').close()
    try { await postJson('/api/uninstall', {confirm: true}); $('message').textContent = '卸载流程已完成' }
    catch (error) { $('message').textContent = `卸载未执行：${error.message}` }
  }
}
async function openFolder(id) {
  try { await postJson('/api/open', {source: id}); $('message').textContent = `已打开 ${id}` } catch (error) { $('message').textContent = error.message }
}
function openMove(id) {
  $('moveSource').textContent = id
  const select = $('moveTarget'); select.innerHTML = ''
  for (const node of state.data.nodes) {
    if (node.id === id || isDescendant(id, node.id)) continue
    const option = document.createElement('option'); option.value = node.id; option.textContent = node.id; select.appendChild(option)
  }
  $('moveDialog').showModal()
  $('confirmMove').onclick = async () => { $('moveDialog').close(); try { await moveNode(id, select.value || null) } catch {} }
}
function openDelete(id) {
  $('deleteSource').textContent = id
  $('deleteChoices').hidden = false; $('deleteConfirm').hidden = true; $('fileChoice').hidden = true
  $('deleteDialog').showModal()
  $('chooseRecursive').onclick = () => {
    $('deleteChoices').hidden = true; $('deleteConfirm').hidden = false
    $('deleteQuestion').textContent = '你确定要删除本节点及以下的所有节点？'
    $('confirmDelete').onclick = async () => { $('deleteDialog').close(); try { await deleteNode(id, 'recursive') } catch {} }
  }
  $('chooseSingle').onclick = () => {
    $('deleteChoices').hidden = true; $('deleteConfirm').hidden = false
    $('deleteQuestion').textContent = '你确定要删除本节点？'
    $('confirmDelete').onclick = () => {
      $('deleteConfirm').hidden = true; $('fileChoice').hidden = false
      $('keepFiles').onclick = async () => { $('deleteDialog').close(); try { await deleteNode(id, 'single-move-files') } catch {} }
      $('deleteFiles').onclick = async () => { $('deleteDialog').close(); try { await deleteNode(id, 'single-delete-files') } catch {} }
    }
  }
}
function activateNode(id) {
  if (state.collapsed.has(id)) {
    state.collapsed.delete(id)
    render()
    $('message').textContent = `已展开 ${id}`
    return
  }
  openFolder(id)
}
document.querySelectorAll('dialog [value="cancel"]').forEach(button => button.addEventListener('click', () => button.closest('dialog').close()))
$('refresh').addEventListener('click', async () => { $('refresh').disabled = true; try { await finishOperation('已手动刷新') } finally { $('refresh').disabled = false } })
$('expandAll').addEventListener('click', () => { state.collapsed.clear(); render(); $('message').textContent = '已展开全部节点' })
$('collapseAll').addEventListener('click', () => { state.collapsed.clear(); ensureCollapsed(); render(); $('message').textContent = '已按拥挤程度智能折叠' })
$('search').addEventListener('input', event => { state.filter = event.target.value.trim().toLowerCase(); render() })
$('nodes').addEventListener('click', event => {
  if (suppressClick) { event.preventDefault(); event.stopPropagation(); return }
  const group = event.target.closest('[data-node-id]'); if (!group) return
  const id = group.dataset.nodeId
  if (event.altKey) { event.preventDefault(); openMove(id); return }
  if (event.shiftKey) { event.preventDefault(); openDelete(id); return }
  activateNode(id)
})
$('nodes').addEventListener('keydown', event => {
  const group = event.target.closest('[data-node-id]'); if (!group) return
  if (event.key === 'Enter') { event.preventDefault(); activateNode(group.dataset.nodeId) }
  if (event.key === 'Delete') { event.preventDefault(); openDelete(group.dataset.nodeId) }
})
let dragSource = null, dragState = null, suppressClick = false
function clearDrag() {
  const group = dragSource ? document.querySelector(`[data-drag-id="${dragSource}"]`) : null
  if (group && dragState?.base) group.setAttribute('transform', dragState.base)
  dragSource = null; dragState = null
  document.querySelectorAll('.dragging,.drop-target').forEach(element => element.classList.remove('dragging','drop-target'))
}
function dropTargetAt(x, y) {
  return [...document.querySelectorAll('[data-drop-id]')].filter(element => element.dataset.dropId !== dragSource).find(element => {
    const rect = element.getBoundingClientRect()
    return x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom
  }) || null
}
$('nodes').addEventListener('pointerdown', event => {
  const group = event.target.closest('[data-drag-id]')
  if (!group || event.button !== 0) return
  dragSource = group.dataset.dragId
  dragState = {id: event.pointerId, x: event.clientX, y: event.clientY, moved: false, base: group.getAttribute('transform')}
  try { group.setPointerCapture(event.pointerId) } catch {}
})
document.addEventListener('pointermove', event => {
  if (!dragState || event.pointerId !== dragState.id) return
  const dx = event.clientX - dragState.x, dy = event.clientY - dragState.y
  if (Math.abs(dx) + Math.abs(dy) < 5) return
  event.preventDefault()
  dragState.moved = true
  const group = document.querySelector(`[data-drag-id="${dragSource}"]`)
  if (group) { group.classList.add('dragging'); group.setAttribute('transform', `${dragState.base} translate(${dx},${dy})`) }
  const target = dropTargetAt(event.clientX, event.clientY)
  document.querySelectorAll('.drop-target').forEach(element => element.classList.remove('drop-target'))
  if (target && (target.dataset.dropId === '__TRASH__' || (target.dataset.dropId !== dragSource && !isDescendant(dragSource, target.dataset.dropId)))) {
    target.classList.add('drop-target')
  }
})
document.addEventListener('pointerup', event => {
  if (!dragState || event.pointerId !== dragState.id) return
  const source = dragSource, moved = dragState.moved
  const target = dropTargetAt(event.clientX, event.clientY)
  const targetId = target?.dataset.dropId
  state.lastDrop = {source, moved, targetId}
  if (moved) {
    suppressClick = true
    if (targetId === '__TRASH__') openDelete(source)
    else if (targetId && targetId !== source && !isDescendant(source, targetId)) moveNode(source, targetId).catch(() => {})
    setTimeout(() => { suppressClick = false }, 0)
  }
  clearDrag()
})
document.addEventListener('pointercancel', clearDrag)
$('trashDrop').addEventListener('click', () => { if (dragSource) openDelete(dragSource); else $('message').textContent = '请先把节点拖到此处，再选择删除方式' })
loop()
</script>
</body>
</html>
'''


def _write_if_changed(path: Path, content: str) -> None:
    import os

    path.parent.mkdir(parents=True, exist_ok=True)
    attributes = None
    if os.name == "nt":
        import ctypes

        if path.exists():
            attributes = ctypes.windll.kernel32.GetFileAttributesW(str(path))
            if attributes == 0xFFFFFFFF:
                raise OSError(f"无法读取文件属性：{path}")
    changed = not path.exists() or path.read_text(encoding="utf-8") != content
    try:
        if changed:
            if attributes is not None and attributes & 0x3:
                if not ctypes.windll.kernel32.SetFileAttributesW(str(path), attributes & ~0x3):
                    raise OSError(f"更新前无法临时解除隐藏／只读：{path}")
            path.write_text(content, encoding="utf-8")
    finally:
        if os.name == "nt" and path.exists():
            current = ctypes.windll.kernel32.GetFileAttributesW(str(path))
            desired = (attributes if attributes is not None else current) & ~0x2
            if current != desired and not ctypes.windll.kernel32.SetFileAttributesW(str(path), desired):
                raise OSError(f"无法恢复文件属性并保持可见：{path}")


def sync_visualizers(governance: Any, registry: dict[str, Any] | None = None) -> None:
    registry = registry or governance._load_registry()
    for node_id in registry["nodes"]:
        node_dir = governance._node_path(node_id)
        node_dir.mkdir(parents=True, exist_ok=True)
        root_json = json.dumps(node_id, ensure_ascii=False)
        _write_if_changed(node_dir / "可视化.html", HTML.replace("__ROOT_NODE_JSON__", root_json))
        _write_if_changed(node_dir / "可视化服务.js", SERVER.replace("__ROOT_NODE_JSON__", root_json))
        _write_if_changed(node_dir / "package.json", PACKAGE)
        _write_if_changed(node_dir / "启动可视化.cmd", LAUNCH_CMD)
        _write_if_changed(node_dir / "启动可视化.sh", LAUNCH_SH)


def is_visualization_file(path: Path) -> bool:
    return path.name in REQUIRED_FILES
