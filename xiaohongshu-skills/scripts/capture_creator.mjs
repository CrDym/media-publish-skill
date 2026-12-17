#!/usr/bin/env node
import {spawnSync} from 'node:child_process';
import {mkdirSync, writeFileSync, readdirSync, existsSync, rmSync} from 'node:fs';
import path from 'node:path';
import {parseArgs} from 'node:util';

const {values} = parseArgs({options: {
  out: {type: 'string'}, pages: {type: 'string', default: '3'},
  'note-id': {type: 'string', multiple: true, default: []},
  space: {type: 'string'},
  keep: {type: 'string', default: '5'},
}});
const pages = Number(values.pages);
const space = values.space === undefined ? null : Number(values.space);
const keep = Number(values.keep);
// ISO-timestamp 风格的快照目录名（saved.observed_at 将 ':' 替换为 '-'），
// 形如 2026-12-09T12-34-56.789Z；与命名式目录（如 2026-12-09-today-publish）区分。
const ISO_DIR = /^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}\.\d{3}Z$/;
if (!values.out || !Number.isInteger(pages) || pages < 1 || pages > 30 ||
    (space !== null && (!Number.isInteger(space) || space < 1)) ||
    !Number.isInteger(keep) || keep < 1 || keep > 50 ||
    values['note-id'].some(id => !/^[0-9a-f]{24}$/.test(id))) {
  console.error('用法：node scripts/capture_creator.mjs --out <目录> [--pages 3] [--note-id <笔记ID>] [--space <现有空间ID>] [--keep 5]');
  process.exit(2);
}

// The function runs inside the documented ego-browser Node runtime.
async function capture({pages, requestedIds, space}) {
  const existing = space && (await listTaskSpaces()).find(entry => entry.id === space);
  const task = existing
    ? existing.ownership === 'user' ? await claimTaskSpace(space) : await taskSpace(space)
    : await taskSpace('采集小红书发布状态与复盘数据');
  const page = (await task.pages())[0] ?? await task.adopt((await task.tabs())[0].page);
  console.log(`XHS_CAPTURE_SPACE ${task.spaceId}`);

  const manager = 'https://creator.xiaohongshu.com/new/note-manager';
  const listPath = '/api/galaxy/v2/creator/note/user/posted';
  await page.cdp('Network.enable');
  await page.events();
  await page.goto(manager);
  await page.waitForSelector('.note-card', {timeout: 15000});
  const listResponse = (events, index) => events.find(event => {
    if (event.method !== 'Network.responseReceived') return false;
    const url = new URL(event.params.response.url);
    return url.pathname === listPath && url.searchParams.get('tab') === '0' &&
      url.searchParams.get('page') === String(index);
  });
  const original = listResponse(await page.events(), 0);
  if (!original) throw new Error('创作者后台没有返回笔记列表，请核对登录状态和页面');

  function unpack(payload) {
    if (payload?.success !== true || !Array.isArray(payload.data?.notes)) {
      throw new Error('创作者后台笔记列表格式已变化');
    }
    return payload.data.notes;
  }
  const body = await page.cdp('Network.getResponseBody', {requestId: original.params.requestId});
  const raw = unpack(JSON.parse(body.body));
  let pagesCaptured = 1;
  for (let index = 1; index < pages && raw.length; index += 1) {
    const count = await page.evaluate(() => document.querySelectorAll('.note-card').length);
    await page.evaluate(() => {
      const list = document.querySelector('.note-card')?.parentElement;
      if (list) list.scrollTop = list.scrollHeight;
    });
    await page.waitForFunction(previous => document.querySelectorAll('.note-card').length > previous,
      count, {timeout: 6500}).catch(() => {});
    const response = listResponse(await page.events(), index);
    if (!response) break;
    const next = await page.cdp('Network.getResponseBody', {requestId: response.params.requestId});
    const more = unpack(JSON.parse(next.body));
    pagesCaptured += 1;
    if (!more.length) break;
    if (more[0].id === raw[0].id) throw new Error('笔记分页未前进，停止采集');
    raw.push(...more);
  }

  const checkedAt = new Date().toISOString();
  const epoch = seconds => Number.isFinite(seconds) && seconds > 0
    ? new Date(seconds > 1e12 ? seconds : seconds * 1000).toISOString() : null;
  const noteItems = new Map();
  for (const note of raw) {
    const kind = {normal: 'image', video: 'video'}[note.type];
    const scheduledAt = epoch(note.schedule_post_time);
    const publishedAt = epoch(note.visible_time);
    // Tab values are the creator site's filters: published=1, reviewing=2, rejected=3.
    let status = {2: 'review', 3: 'rejected'}[note.tab_status];
    if (!status && scheduledAt) status = 'scheduled';
    if (!status && note.tab_status === 1 && publishedAt && note.permission_code === 0) {
      status = 'published';
    }
    if (kind && status && /^[0-9a-f]{24}$/.test(note.id)) {
      noteItems.set(note.id, {note_id: note.id, kind, title: note.display_title ?? '', status,
        display_time: note.time ?? '', scheduled_at: scheduledAt,
        published_at: status === 'published' ? publishedAt : null});
    }
  }
  const notes = [...noteItems.values()];
  const publications = notes.filter(note => note.status === 'published');
  const due = publications.filter(note => {
    const age = (Date.parse(checkedAt) - Date.parse(note.published_at)) / 3600000;
    return age >= 48 && age <= 54;
  });
  const inspect = [...new Set([...due.map(note => note.note_id), ...requestedIds])];
  const metrics = [];
  const errors = [];
  for (const id of inspect) {
    try {
      await page.goto(`https://creator.xiaohongshu.com/statistics/note-detail?noteId=${id}`);
      await page.waitForFunction(() => document.body.innerText.includes('基础数据') &&
        document.body.innerText.includes('互动数据'), undefined, {timeout: 12000});
      const fields = await page.evaluate(() => {
        const text = document.body.innerText;
        const core = text.slice(text.indexOf('基础数据'));
        const lines = core.split('\n').map(line => line.trim());
        function value(label, unit) {
          const index = lines.indexOf(label);
          if (index === -1) return null;
          const match = lines[index + 1]?.replaceAll(',', '').match(/^(\d+(?:\.\d+)?)(%|秒)?$/);
          if (!match || (unit === '%' && match[2] !== '%')) return null;
          return Number(match[1]) / (unit === '%' ? 100 : 1);
        }
        return {impressions: value('曝光数'), cover_ctr: value('封面点击率', '%'),
          saves: value('收藏数'), exits_2s: value('2秒退出率', '%'),
          avg_watch_seconds: value('平均观看时长', '秒'), completion_rate: value('完播率', '%')};
      });
      metrics.push({note_id: id, observed_at: new Date().toISOString(), ...fields});
    } catch (error) {
      errors.push({note_id: id, error: String(error).split('\n')[0]});
    }
  }
  console.log('XHS_CAPTURE_RESULT ' + JSON.stringify({
    observed_at: checkedAt, pages_captured: pagesCaptured, items: notes, publications, metrics, errors,
  }));
}

function runEgo(script) {
  return spawnSync('ego-browser', ['nodejs'], {input: `${script}\n`, encoding: 'utf8', maxBuffer: 8 << 20});
}

const result = runEgo(`${capture.toString()}\nawait capture(${JSON.stringify({pages, requestedIds: values['note-id'], space})});`);
const lines = `${result.stdout ?? ''}\n${result.stderr ?? ''}`.split('\n');
const outputLine = lines.find(line => line.startsWith('XHS_CAPTURE_RESULT '));
const spaceLine = lines.find(line => line.startsWith('XHS_CAPTURE_SPACE '));
for (const line of lines.filter(line => line && !line.startsWith('XHS_CAPTURE_'))) {
  console.error(line);
}
if (result.status !== 0) {
  if (result.error) console.error(result.error.message);
  process.exit(1);
}
if (!outputLine || !spaceLine) throw new Error('未收到创作者后台采集结果');
const saved = JSON.parse(outputLine.slice(19));
const spaceId = Number(spaceLine.slice(18));
const dir = path.join(path.resolve(values.out), saved.observed_at.replaceAll(':', '-'));
mkdirSync(dir, {recursive: true});
for (const [filename, payload] of Object.entries({
  'creator.json': {source: 'xiaohongshu-creator', observed_at: saved.observed_at,
    pages_captured: saved.pages_captured, items: saved.items},
  'publications.json': {items: saved.publications},
  'metrics.json': {items: saved.metrics, errors: saved.errors},
})) {
  writeFileSync(path.join(dir, filename), JSON.stringify(payload, null, 2) + '\n', {flag: 'wx'});
}
// ── 旧快照目录清理（--keep） ───────────────────────────────────────────
// 仅删除 resolved out 下匹配 ISO-timestamp 命名（YYYY-MM-DDTHH-MM-SS.mmmZ）
// 的兄弟目录中"最新 keep 之外"的旧目录。跳过含 review-48h.md 的目录、
// 跳过非 ISO 命名目录（如 2026-12-09-today-publish）。绝不删除刚写入的目录。
const outRoot = path.resolve(values.out);
const justWritten = path.resolve(dir);
let pruned = 0;
try {
  const siblings = readdirSync(outRoot, {withFileTypes: true})
    .filter(entry => entry.isDirectory() && ISO_DIR.test(entry.name))
    .map(entry => path.join(outRoot, entry.name))
    .filter(candidate => path.resolve(candidate) !== justWritten);
  // 新→旧排序（目录名即降序 ISO 时间戳）
  siblings.sort((a, b) => b.localeCompare(a));
  for (const candidate of siblings.slice(keep - 1)) {
    // 含 review-48h.md 的目录一律保留，跳过
    if (existsSync(path.join(candidate, 'review-48h.md'))) continue;
    rmSync(candidate, {recursive: true, force: true});
    pruned += 1;
  }
} catch (pruneError) {
  process.stderr.write(`快照清理失败（不影响本次采集）: ${pruneError}\n`);
}
if (pruned > 0) console.log(`XHS_CAPTURE_PRUNED ${pruned}`);
const cleanup = runEgo(`const task = await taskSpace(${spaceId});\nawait task.finish({keep: []});`);
if (cleanup.stderr) process.stderr.write(cleanup.stderr);
console.log(JSON.stringify({directory: dir, pages_captured: saved.pages_captured,
  notes: saved.items.length, observations: saved.metrics.length,
  errors: saved.errors, browser_closed: cleanup.status === 0}, null, 2));
