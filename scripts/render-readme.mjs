import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { isIP } from 'node:net';

const catalog = JSON.parse(readFileSync(new URL('../sources.json', import.meta.url), 'utf8'));
const readme = new URL('../README.md', import.meta.url);
const formats = { 'maccms-json': 'MacCMS JSON', 'maccms-xml': 'MacCMS XML' };

assert.equal(catalog.schemaVersion, 1);
assert(Number.isFinite(Date.parse(catalog.lastFullCheckAt)));
assert(Array.isArray(catalog.sources) && catalog.sources.length > 0);
const ids = new Set();
const endpoints = new Set();
for (const source of catalog.sources) {
  assert(/^[a-z][a-z0-9_-]{1,63}$/.test(source.id) && !ids.has(source.id), '片源 ID 重复或无效');
  assert(typeof source.name === 'string' && source.name.trim(), `${source.id} 缺少名称`);
  assert(Object.hasOwn(formats, source.format), `${source.id} 格式无效`);
  const url = new URL(source.url);
  assert(['http:', 'https:'].includes(url.protocol) && !url.username && !url.password && !url.hash
    && /^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/.test(url.hostname) && !isIP(url.hostname)
    && !/\.(localhost|local|internal|lan|test|invalid|example|onion|nip\.io|sslip\.io|xip\.io)$/.test(url.hostname)
    && !/token|secret|passw(?:ord|d)|api[-_]?key|signature|session/i.test(url.pathname)
    && [...url.searchParams].every(([key, value]) => key === 'ac' && value === 'list'), `${source.id} 地址不适合公开`);
  const endpoint = `${source.format}:${url.href.replace(/\/+$/, '')}`;
  assert(!endpoints.has(endpoint), `${source.id} 地址重复`);
  assert(Number.isInteger(source.passed) && Number.isInteger(source.total)
    && source.passed >= 0 && source.passed <= source.total, `${source.id} 样本统计无效`);
  assert(source.checkedAt === null ? source.total === 0 : Number.isFinite(Date.parse(source.checkedAt)), `${source.id} 复测时间无效`);
  const ratio = source.total === 0 ? 0 : source.passed / source.total;
  const color = ratio >= 0.9 ? 'green' : ratio >= 0.6 ? 'yellow' : ratio > 0 ? 'red' : 'gray';
  assert.equal(source.status, color, `${source.id} 状态与通过率不符`);
  assert(typeof source.note === 'string' && Array.isArray(source.origins)
    && source.origins.every(origin => /^[\w.-]+\/[\w.-]+$/.test(origin)), `${source.id} 备注或出处无效`);
  ids.add(source.id);
  endpoints.add(endpoint);
}

const text = '自用资源，请勿传播\n';

if (process.argv.includes('--check')) assert.equal(readFileSync(readme, 'utf8'), text, 'README 需要重新生成');
else writeFileSync(readme, text);
