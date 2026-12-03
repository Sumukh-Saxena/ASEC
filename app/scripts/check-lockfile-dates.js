#!/usr/bin/env node
/**
 * Supply-chain check for the app's npm lockfile.
 *
 * Reads `package-lock.json`, makes one request per unique package name to the
 * public npm registry (never another host) and reports:
 *
 *   - entries resolved from somewhere other than https://registry.npmjs.org
 *     (git+ URLs, tarballs, file: links) - a hard failure;
 *   - entries published within the last 14 days - a warning for review;
 *   - entries whose package runs an install script - a warning for review.
 *
 * Only package names and versions are printed; no URL query strings, tokens or
 * personal data. Exit code 1 means a hard violation or a registry request that
 * could not be completed.
 */
'use strict';

const fs = require('node:fs');
const path = require('node:path');

const REGISTRY = 'https://registry.npmjs.org/';
const RECENT_DAYS = 14;
const CONCURRENCY = 8;
const RETRIES = 3;
const REQUEST_TIMEOUT_MS = 30_000;

const LOCKFILE = path.join(__dirname, '..', 'package-lock.json');

function out(line) {
  process.stdout.write(`[check:deps] ${line}\n`);
}

function delay(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

function packageName(key) {
  const marker = 'node_modules/';
  const index = key.lastIndexOf(marker);
  return index < 0 ? null : key.slice(index + marker.length);
}

/** One registry request per unique name, retried on 429, 5xx and network errors. */
async function fetchPackument(name) {
  const encoded = name.startsWith('@')
    ? `@${encodeURIComponent(name.slice(1)).replace(/%2F/g, '%2f')}`
    : encodeURIComponent(name);
  const url = `${REGISTRY}${encoded}`;

  let lastError;
  for (let attempt = 1; attempt <= RETRIES; attempt += 1) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
    try {
      const response = await fetch(url, {
        headers: { accept: 'application/json' },
        signal: controller.signal,
      });
      if (response.status === 429 || response.status >= 500) {
        throw new Error(`HTTP ${response.status}`);
      }
      if (!response.ok) {
        const error = new Error(`HTTP ${response.status}`);
        error.permanent = true;
        throw error;
      }
      return await response.json();
    } catch (error) {
      lastError = error;
      if (error.permanent) {
        break;
      }
      if (attempt < RETRIES) {
        await delay(500 * attempt * attempt);
      }
    } finally {
      clearTimeout(timer);
    }
  }
  throw lastError;
}

async function mapLimit(items, limit, worker) {
  const results = new Array(items.length);
  let next = 0;

  async function run() {
    for (;;) {
      const index = next;
      next += 1;
      if (index >= items.length) {
        return;
      }
      results[index] = await worker(items[index], index);
    }
  }

  await Promise.all(
    Array.from({ length: Math.min(limit, items.length) }, () => run()),
  );
  return results;
}

function readEntries() {
  const lockfile = JSON.parse(fs.readFileSync(LOCKFILE, 'utf8'));
  const packages = lockfile.packages || {};
  const entries = [];
  for (const [key, value] of Object.entries(packages)) {
    if (key === '' || !value.version) {
      continue;
    }
    // npm aliases carry the real package name; the key is the alias path.
    const name = value.name || packageName(key);
    if (!name) {
      continue;
    }
    entries.push({
      name,
      version: value.version,
      resolved: typeof value.resolved === 'string' ? value.resolved : null,
      hasInstallScript: value.hasInstallScript === true,
    });
  }
  return { entries, total: Object.keys(packages).length };
}

function daysAgo(date, now) {
  return (now.getTime() - date.getTime()) / 86_400_000;
}

function isRecent(published, now) {
  const age = daysAgo(published, now);
  return age <= RECENT_DAYS || age < 0;
}

async function main() {
  const now = new Date();
  const cutoff = new Date(now.getTime() - RECENT_DAYS * 86_400_000);
  const { entries, total } = readEntries();
  const resolved = entries.filter(entry => entry.resolved !== null);
  const uniqueNames = [...new Set(entries.map(entry => entry.name))].sort();

  out(`lockfile: ${path.relative(process.cwd(), LOCKFILE)}`);
  out(
    `${total} lockfile entries (${entries.length} packages + root), ` +
      `${resolved.length} with a resolution, ` +
      `${uniqueNames.length} unique package names`,
  );
  out(`registry: ${REGISTRY} (one request per unique name)`);

  const packuments = new Map();
  const fetchFailures = [];
  await mapLimit(uniqueNames, CONCURRENCY, async name => {
    try {
      packuments.set(name, await fetchPackument(name));
    } catch (error) {
      fetchFailures.push(`${name} (${error.message})`);
    }
  });

  const offRegistry = resolved.filter(
    entry => !entry.resolved.startsWith(REGISTRY),
  );
  const unresolved = entries.filter(entry => entry.resolved === null);

  const recent = [];
  const unknownDate = [];
  for (const entry of entries) {
    const packument = packuments.get(entry.name);
    const published = packument && packument.time && packument.time[entry.version];
    if (!published) {
      if (packument) {
        unknownDate.push(entry);
      }
      continue;
    }
    if (isRecent(new Date(published), now)) {
      recent.push({ entry, published: new Date(published) });
    }
  }

  const installScripts = entries.filter(entry => entry.hasInstallScript);
  const scriptNames = [];
  for (const entry of entries) {
    const packument = packuments.get(entry.name);
    const scripts =
      packument &&
      packument.versions &&
      packument.versions[entry.version] &&
      packument.versions[entry.version].scripts;
    if (!scripts) {
      continue;
    }
    const hooks = ['preinstall', 'install', 'postinstall'].filter(
      hook => typeof scripts[hook] === 'string' && scripts[hook] !== '',
    );
    if (hooks.length > 0) {
      scriptNames.push({ entry, hooks });
    }
  }

  out(
    `resolutions: ${resolved.length - offRegistry.length} of ${resolved.length} ` +
      `from ${REGISTRY}`,
  );

  const problems = [];
  if (fetchFailures.length > 0) {
    problems.push(`${fetchFailures.length} registry request(s) failed`);
  }
  if (offRegistry.length > 0) {
    problems.push(`${offRegistry.length} resolution(s) not from the registry`);
  }
  if (unresolved.length > 0) {
    problems.push(`${unresolved.length} entry/entries without a resolution`);
  }

  if (offRegistry.length > 0) {
    out(`resolutions outside ${REGISTRY}:`);
    for (const entry of offRegistry) {
      const scheme = entry.resolved.split(':')[0];
      let host = '';
      try {
        host = new URL(entry.resolved).host;
      } catch {
        host = '';
      }
      out(
        `  ${entry.name}@${entry.version} scheme=${scheme}` +
          (host ? ` host=${host}` : ''),
      );
    }
  }

  if (unresolved.length > 0) {
    out('entries without a resolution:');
    for (const entry of unresolved) {
      out(`  ${entry.name}@${entry.version}`);
    }
  }

  if (fetchFailures.length > 0) {
    out('registry requests that failed:');
    for (const failure of fetchFailures) {
      out(`  ${failure}`);
    }
  }

  out(
    `published within ${RECENT_DAYS} days of ${now.toISOString().slice(0, 10)} ` +
      `(after ${cutoff.toISOString().slice(0, 10)}): ${recent.length}`,
  );
  for (const item of recent) {
    const day = item.published.toISOString().slice(0, 10);
    out(`  ${item.entry.name}@${item.entry.version} published ${day}`);
  }

  if (unknownDate.length > 0) {
    out(
      `registry had no publish date for ${unknownDate.length} entr(y/ies): ` +
        unknownDate.map(entry => `${entry.name}@${entry.version}`).join(', '),
    );
  }

  out(`install scripts (lockfile flag): ${installScripts.length}`);
  for (const entry of installScripts) {
    out(`  ${entry.name}@${entry.version}`);
  }
  if (scriptNames.length > 0) {
    out(`install scripts (registry metadata): ${scriptNames.length}`);
    for (const item of scriptNames) {
      out(`  ${item.entry.name}@${item.entry.version} ${item.hooks.join(',')}`);
    }
  }

  if (problems.length > 0) {
    out(`FAIL - ${problems.join('; ')}`);
    process.exitCode = 1;
    return;
  }

  out(
    `OK - every resolution is the public npm registry; ` +
      `${recent.length} recent publish(es) and ${installScripts.length} ` +
      `install script(s) are listed for review`,
  );
}

main().catch(error => {
  out(`FAIL - ${error.message}`);
  process.exitCode = 1;
});
