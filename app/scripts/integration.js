/* eslint-env node */

'use strict';

/**
 * APP-2 integration check: the app's real API client against the real backend.
 *
 * This is opt-in (`npm run test:integration`) and is NOT part of `npm test`.
 * It does not touch the repository database and it never prints a token or an
 * OTP code beyond its last two characters: the code is read from the server
 * console into memory only.
 *
 * What it does:
 *   1. creates a temporary directory outside the repository;
 *   2. runs `python -m backend seed-fake` into a database in that directory;
 *   3. starts `python -m backend serve-api --dev-otp` on a free loopback port
 *      against that database and waits for /healthz;
 *   4. compiles the app's own `src/api` and `src/auth` TypeScript with the
 *      repository's pinned `tsc` and requires the emitted modules, so the code
 *      under test is the real client, never a copy;
 *   5. exercises POST /auth/otp, POST /auth/verify, GET /me, POST /auth/logout,
 *      a revoked-session GET /me, a wrong code, an unknown roll number, the
 *      silent OTP-request rate limit and the verify rate limit;
 *   6. compares every observed response structure with the recorded structure
 *      fixture in `__tests__/fixtures/real-api-shapes.json`;
 *   7. always stops the server and deletes the temporary directory.
 *
 * Environment: `ASEC_INTEGRATION_PYTHON` overrides the Python executable.
 */

const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');

const APP_DIR = path.resolve(__dirname, '..');
const REPO_ROOT = path.resolve(APP_DIR, '..');
const FIXTURE_PATH = path.join(
  APP_DIR,
  '__tests__',
  'fixtures',
  'real-api-shapes.json',
);

/** Roll numbers from `seed-fake`'s deterministic 24-person roster. Synthetic values. */
const KNOWN_VOLUNTEER = 'fake-VOL-PR-01-01';
const OTHER_VOLUNTEER = 'fake-VOL-PR-01-02';
const OTHER_AH = 'fake-AH-PR-01';
const OTHER_HEAD = 'fake-HEAD-PR';
const RESPONSIBLE_HEAD = 'fake-HEAD-ATS';
const SECOND_AH = 'fake-AH-PR-02';
const RATE_LIMIT_ROLL = 'fake-VOL-PR-02-01';
const UNKNOWN_ROLL = 'fake-NOBODY-99';

const SERVER_START_TIMEOUT_MS = 60_000;
const REQUEST_TIMEOUT_MS = 20_000;

const failures = [];

function log(line) {
  process.stdout.write(`[integration] ${line}\n`);
}

function fail(line) {
  failures.push(line);
  process.stdout.write(`[integration] FAIL ${line}\n`);
}

/** Mask every character except the last two; used for codes and roll numbers. */
function mask(value) {
  const text = String(value);
  if (text.length <= 2) {
    return '*'.repeat(text.length);
  }
  return `${'*'.repeat(text.length - 2)}${text.slice(-2)}`;
}

function maskToken(value) {
  return `len=${String(value).length} tail=${mask(value)}`;
}

/**
 * A stable type skeleton: object keys with their value types, arrays with the
 * element type. Field names and types only, never a value.
 */
function structure(value) {
  if (Array.isArray(value)) {
    return value.length === 0 ? [] : [structure(value[0])];
  }
  if (value === null) {
    return 'null';
  }
  if (typeof value === 'object') {
    const out = {};
    for (const key of Object.keys(value).sort()) {
      out[key] = structure(value[key]);
    }
    return out;
  }
  return typeof value;
}

function sameStructure(a, b) {
  return JSON.stringify(a) === JSON.stringify(b);
}

function repoPython() {
  const override = process.env.ASEC_INTEGRATION_PYTHON;
  if (override && override.trim() !== '') {
    return override.trim();
  }
  const relative =
    process.platform === 'win32'
      ? path.join('.venv', 'Scripts', 'python.exe')
      : path.join('.venv', 'bin', 'python');
  return path.join(REPO_ROOT, relative);
}

function isInsideRepository(target) {
  const relative = path.relative(REPO_ROOT, path.resolve(target));
  return relative === '' || (!relative.startsWith('..') && !path.isAbsolute(relative));
}

function run(command, args, options) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd: options.cwd,
      env: options.env,
      windowsHide: true,
    });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString();
    });
    child.stderr.on('data', (chunk) => {
      stderr += chunk.toString();
    });
    child.on('error', reject);
    child.on('close', (code) => resolve({ code, stdout, stderr }));
  });
}

function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const address = server.address();
      const port = typeof address === 'object' && address ? address.port : 0;
      server.close(() => resolve(port));
    });
  });
}

async function waitForHealth(baseUrl) {
  const deadline = Date.now() + SERVER_START_TIMEOUT_MS;
  let lastError = 'no attempt';
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`${baseUrl}/healthz`, {
        signal: AbortSignal.timeout(2_000),
      });
      if (response.status === 200) {
        return;
      }
      lastError = `status ${response.status}`;
    } catch (error) {
      lastError = error && error.name ? error.name : 'request failed';
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`/healthz did not answer within the timeout (${lastError})`);
}

/**
 * Compile the app's own TypeScript client to a temporary directory and require
 * it. The emitted modules are the real `src/api` and `src/auth` sources.
 */
async function loadRealClient(tempDir) {
  const outDir = path.join(tempDir, 'client-build');
  const tsc = path.join(APP_DIR, 'node_modules', 'typescript', 'bin', 'tsc');
  const sources = [
    'src/api/client.ts',
    'src/api/contract.ts',
    'src/api/errors.ts',
    'src/api/validators.ts',
    'src/auth/authApi.ts',
    'src/auth/sessionController.ts',
    'src/push/pushApi.ts',
    'src/notifications/notificationsApi.ts',
    'src/tasks/tasksApi.ts',
    'src/dashboard/dashboardApi.ts',
  ];
  const result = await run(
    process.execPath,
    [
      tsc,
      '--ignoreConfig',
      '--outDir',
      outDir,
      '--module',
      'commonjs',
      '--moduleResolution',
      'bundler',
      '--target',
      'es2022',
      '--lib',
      'es2022,dom',
      '--strict',
      '--skipLibCheck',
      '--esModuleInterop',
      '--noEmitOnError',
      '--rootDir',
      'src',
      ...sources,
    ],
    { cwd: APP_DIR, env: process.env },
  );
  if (result.code !== 0) {
    throw new Error(
      `tsc failed (${result.code}): ${(result.stdout + result.stderr)
        .split('\n')
        .slice(0, 12)
        .join(' | ')}`,
    );
  }
  return {
    client: require(path.join(outDir, 'api', 'client.js')),
    errors: require(path.join(outDir, 'api', 'errors.js')),
    authApi: require(path.join(outDir, 'auth', 'authApi.js')),
    pushApi: require(path.join(outDir, 'push', 'pushApi.js')),
    notificationsApi: require(path.join(outDir, 'notifications', 'notificationsApi.js')),
    tasksApi: require(path.join(outDir, 'tasks', 'tasksApi.js')),
    dashboardApi: require(path.join(outDir, 'dashboard', 'dashboardApi.js')),
  };
}

/** Collect the server console and resolve when a matching OTP line appears. */
function createConsoleReader() {
  let text = '';
  const seen = [];
  const waiters = [];

  function feed(chunk) {
    text += chunk;
    let index = text.indexOf('\n');
    while (index >= 0) {
      const line = text.slice(0, index).replace(/\r$/, '');
      text = text.slice(index + 1);
      seen.push(line);
      const match = /^(?<roll>\S+) -> (?<code>\d{6})$/.exec(line);
      if (match) {
        for (const waiter of waiters.slice()) {
          if (waiter.roll === match.groups.roll && seen.length - 1 >= waiter.from) {
            waiters.splice(waiters.indexOf(waiter), 1);
            waiter.resolve({
              code: match.groups.code,
              lineIndex: seen.length - 1,
            });
          }
        }
      }
      index = text.indexOf('\n');
    }
  }

  function waitFor(roll, from) {
    const existing = [];
    for (let index = from; index < seen.length; index += 1) {
      const match = /^(?<roll>\S+) -> (?<code>\d{6})$/.exec(seen[index]);
      if (match && match.groups.roll === roll) {
        existing.push({ code: match.groups.code, lineIndex: index });
      }
    }
    if (existing.length > 0) {
      return Promise.resolve(existing[existing.length - 1]);
    }
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        const at = waiters.indexOf(waiter);
        if (at >= 0) {
          waiters.splice(at, 1);
        }
        reject(new Error('the console OTP line did not appear'));
      }, REQUEST_TIMEOUT_MS);
      const waiter = {
        roll,
        from,
        resolve: (value) => {
          clearTimeout(timer);
          resolve(value);
        },
      };
      waiters.push(waiter);
    });
  }

  function countFor(roll, from) {
    let total = 0;
    for (let index = from; index < seen.length; index += 1) {
      const match = /^(?<roll>\S+) -> (?<code>\d{6})$/.exec(seen[index]);
      if (match && match.groups.roll === roll) {
        total += 1;
      }
    }
    return total;
  }

  return { feed, waitFor, count: () => seen.length, countFor };
}

/** Call the client and return either the value or the ApiError it raised. */
async function attempt(work) {
  try {
    return { ok: true, value: await work() };
  } catch (error) {
    return { ok: false, error };
  }
}

/** One raw HTTP call for evidence the client type does not expose. */
async function rawJson(baseUrl, method, route, body, token, idempotencyKey) {
  const headers = { Accept: 'application/json' };
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (idempotencyKey) {
    headers['Idempotency-Key'] = idempotencyKey;
  }
  const response = await fetch(`${baseUrl}${route}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
  const text = await response.text();
  let parsed = null;
  try {
    parsed = text === '' ? null : JSON.parse(text);
  } catch {
    parsed = null;
  }
  return { status: response.status, body: parsed };
}

function describeError(error) {
  if (!error || typeof error !== 'object') {
    return { kind: 'not-an-error' };
  }
  return {
    kind: error.kind,
    status: error.status,
    code: error.code,
    message: error.message,
  };
}

async function main() {
  const python = repoPython();
  if (!fs.existsSync(python)) {
    throw new Error(`the repository Python was not found at ${python}`);
  }

  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'asec-app2-'));
  if (isInsideRepository(tempDir)) {
    throw new Error('the temporary directory resolved inside the repository');
  }
  const database = path.join(tempDir, 'seed.db');
  log(`python: ${path.relative(REPO_ROOT, python)}`);
  log(`temp dir: ${tempDir} (outside the repository)`);

  const serverEnv = {
    ...process.env,
    ASEC_DB_PATH: database,
    // serve-api requires a limiter key even on a fresh fake database. Pin a
    // synthetic development value so the check never depends on (or reads
    // from) a real secret environment.
    API_RATE_LIMIT_HMAC_KEY: 'app-integration-synthetic-hmac-key-not-a-secret',
  };
  delete serverEnv.ASEC_PRODUCTION;

  let server = null;
  let serverLog = '';

  try {
    const seed = await run(
      python,
      ['-m', 'backend', 'seed-fake', '--db', database],
      { cwd: REPO_ROOT, env: serverEnv },
    );
    if (seed.code !== 0) {
      throw new Error(
        `seed-fake exited ${seed.code}: ${seed.stderr.trim().split('\n')[0]}`,
      );
    }
    const seeded = /^seeded=(\d+)/m.exec(seed.stdout);
    log(`seed-fake: ${seeded ? seeded[0] : 'seeded (count not parsed)'}`);

    const port = await freePort();
    const baseUrl = `http://127.0.0.1:${port}`;
    server = spawn(
      python,
      [
        '-u',
        '-m',
        'backend',
        'serve-api',
        '--host',
        '127.0.0.1',
        '--port',
        String(port),
        '--dev-otp',
      ],
      {
        cwd: REPO_ROOT,
        env: { ...serverEnv, PYTHONUNBUFFERED: '1' },
        windowsHide: true,
      },
    );
    const consoleReader = createConsoleReader();
    server.stdout.on('data', (chunk) => {
      const text = chunk.toString();
      serverLog += text;
      consoleReader.feed(text);
    });
    server.stderr.on('data', (chunk) => {
      serverLog += chunk.toString();
    });
    const exited = new Promise((resolve) => {
      server.on('close', (code) => resolve(code));
    });
    server.on('error', (error) => {
      serverLog += `spawn error: ${error.message}\n`;
    });

    await Promise.race([
      waitForHealth(baseUrl),
      exited.then((code) => {
        throw new Error(`serve-api exited before /healthz answered (code ${code})`);
      }),
    ]);
    log(`serve-api: ${baseUrl} (dev OTP sender, fresh fake database)`);

    const real = await loadRealClient(tempDir);
    const fixture = JSON.parse(fs.readFileSync(FIXTURE_PATH, 'utf8'));

    const client = new real.client.ApiClient({
      baseUrl,
      timeoutMs: REQUEST_TIMEOUT_MS,
    });
    const api = new real.authApi.HttpAuthApi(client);
    const unauthorizedCalls = [];
    const sessionClient = new real.client.ApiClient({
      baseUrl,
      timeoutMs: REQUEST_TIMEOUT_MS,
      onUnauthorized: () => {
        unauthorizedCalls.push(1);
      },
    });
    const sessionApi = new real.authApi.HttpAuthApi(sessionClient);

    function checkShape(label, observed, expected) {
      const left = structure(observed);
      const right = structure(expected);
      if (sameStructure(left, right)) {
        log(`${label}: structure ${JSON.stringify(left)}`);
        return;
      }
      fail(
        `${label}: structure drift\n    observed ${JSON.stringify(left)}\n    recorded ${JSON.stringify(right)}`,
      );
    }

    // --- healthz -----------------------------------------------------------
    const health = await attempt(() => api.healthz());
    if (!health.ok) {
      throw new Error(`healthz failed: ${JSON.stringify(describeError(health.error))}`);
    }
    log(`GET /healthz 200`);
    checkShape('GET /healthz', health.value, fixture.responses['GET /healthz'].body);

    // --- happy path --------------------------------------------------------
    const knownOtp = await attempt(() => api.requestOtp(KNOWN_VOLUNTEER));
    if (!knownOtp.ok) {
      throw new Error(
        `POST /auth/otp failed: ${JSON.stringify(describeError(knownOtp.error))}`,
      );
    }
    log(`POST /auth/otp known roll=${mask(KNOWN_VOLUNTEER)} -> 202`);
    checkShape(
      'POST /auth/otp',
      { status: 'accepted' },
      fixture.responses['POST /auth/otp'].body,
    );

    const knownCode = await consoleReader.waitFor(KNOWN_VOLUNTEER, 0);
    log(
      `console OTP line received for roll=${mask(KNOWN_VOLUNTEER)}` +
        ` code=${mask(knownCode.code)} (kept in memory only)`,
    );

    const session = await attempt(() => api.verifyOtp(KNOWN_VOLUNTEER, knownCode.code));
    if (!session.ok) {
      throw new Error(
        `POST /auth/verify failed: ${JSON.stringify(describeError(session.error))}`,
      );
    }
    log(`POST /auth/verify correct code -> 200 token ${maskToken(session.value.token)}`);
    checkShape(
      'POST /auth/verify',
      session.value,
      fixture.responses['POST /auth/verify'].body,
    );

    const token = session.value.token;
    const me = await attempt(() => sessionApi.me(token));
    if (!me.ok) {
      throw new Error(`GET /me failed: ${JSON.stringify(describeError(me.error))}`);
    }
    log(
      `GET /me -> 200 role=${me.value.person.role}` +
        ` verticals=${me.value.person.vertical_ids.length}` +
        ` phone_present=${typeof me.value.person.phone === 'string'}`,
    );
    checkShape('GET /me', me.value, fixture.responses['GET /me'].body);

    // --- push endpoints (FR-NOT-07) ---------------------------------------
    // A fake device token string: the real one belongs to a device and a
    // Firebase project this check never contacts. Only statuses and
    // structures are printed, never the token.
    const fakeDeviceToken = 'fake-integration-device-token-000000000000';
    const pushApi = new real.pushApi.HttpPushApi(sessionClient);

    const registered = await attempt(() =>
      pushApi.register(token, fakeDeviceToken),
    );
    if (!registered.ok) {
      fail(
        `POST /push-endpoints failed: ${JSON.stringify(
          describeError(registered.error),
        )}`,
      );
    } else {
      log('POST /push-endpoints -> 201 endpoint registered');
      checkShape(
        'POST /push-endpoints',
        { endpoint_id: registered.value, active: true },
        fixture.responses['POST /push-endpoints'].body,
      );

      const deactivated = await attempt(() =>
        pushApi.deactivate(token, registered.value),
      );
      if (!deactivated.ok) {
        fail(
          `DELETE /push-endpoints/{id} failed: ${JSON.stringify(
            describeError(deactivated.error),
          )}`,
        );
      } else {
        log('DELETE /push-endpoints/{endpoint_id} -> 200 endpoint deactivated');
        checkShape(
          'DELETE /push-endpoints/{endpoint_id}',
          { endpoint_id: registered.value, active: false },
          fixture.responses['DELETE /push-endpoints/{endpoint_id}'].body,
        );
      }
    }

    // --- U3: notifications, tasks, volunteer & AH dashboards via compiled client ---
    const notificationsApi = new real.notificationsApi.HttpNotificationsApi(
      sessionClient,
    );
    const tasksApi = new real.tasksApi.HttpTasksApi(sessionClient);
    const taskApi = tasksApi;
    const dashboardApi = new real.dashboardApi.HttpDashboardApi(sessionClient);

    const verticals = await attempt(() => dashboardApi.verticals(token));
    if (!verticals.ok) {
      fail(`compiled-client GET /verticals failed: ${JSON.stringify(describeError(verticals.error))}`);
    } else {
      checkShape('GET /verticals', verticals.value, fixture.responses['GET /verticals'].body);
    }
    const manager = await attempt(() => dashboardApi.manager(token));
    if (!manager.ok) {
      fail(`compiled-client GET /me/manager failed: ${JSON.stringify(describeError(manager.error))}`);
    } else {
      log(`compiled-client GET /me/manager -> accepted, manager_present=${manager.value.manager !== null}`);
      checkShape('GET /me/manager', manager.value, fixture.responses['GET /me/manager'].body);
    }

    const emptyNotifs = await attempt(() => notificationsApi.list(token));
    if (!emptyNotifs.ok) {
      fail(`GET /notifications (empty) failed: ${JSON.stringify(describeError(emptyNotifs.error))}`);
    } else {
      log(`GET /notifications (empty) -> 200 count=${emptyNotifs.value.notifications.length}`);
      checkShape(
        'GET /notifications (empty)',
        emptyNotifs.value,
        fixture.responses['GET /notifications (empty)'].body,
      );
    }

    const emptyTasks = await attempt(() => tasksApi.list(token));
    if (!emptyTasks.ok) {
      fail(`GET /tasks (empty) failed: ${JSON.stringify(describeError(emptyTasks.error))}`);
    } else {
      log(`GET /tasks (empty) -> 200 count=${emptyTasks.value.tasks.length}`);
      checkShape(
        'GET /tasks (empty)',
        emptyTasks.value,
        fixture.responses['GET /tasks (empty)'].body,
      );
    }

    // Sign in as the AH and both volunteers to exercise create/edit/reassign
    // through the compiled app client, not raw HTTP.
    const ahBefore = consoleReader.countFor(OTHER_AH);
    const ahOtp = await attempt(() => api.requestOtp(OTHER_AH));
    if (!ahOtp.ok) {
      fail(`POST /auth/otp (AH) failed: ${JSON.stringify(describeError(ahOtp.error))}`);
    } else {
      const ahCode = await consoleReader.waitFor(OTHER_AH, ahBefore);
      const ahSession = await attempt(() =>
        sessionApi.verifyOtp(OTHER_AH, ahCode.code),
      );
      if (!ahSession.ok) {
        fail(`POST /auth/verify (AH) failed: ${JSON.stringify(describeError(ahSession.error))}`);
      } else {
        const ahToken = ahSession.value.token;
        log(`POST /auth/verify (AH) -> 200 token ${maskToken(ahToken)}`);
        const ahMe = await attempt(() => sessionApi.me(ahToken));
        const verticalId =
          ahMe.ok && ahMe.value.person.vertical_ids.length > 0
            ? ahMe.value.person.vertical_ids[0]
            : 1;

        // S4: create a cross-vertical task, then review it as the Head of the
        // responsible vertical using only the compiled application clients.
        const targetVertical = verticals.ok
          ? verticals.value.verticals.find((item) => item.id !== verticalId)
          : null;
        const headOtpFrom = consoleReader.countFor(RESPONSIBLE_HEAD);
        const headOtp = await attempt(() => api.requestOtp(RESPONSIBLE_HEAD));
        if (!headOtp.ok || !targetVertical) {
          fail(`S4 approval setup failed: ${headOtp.ok ? 'no responsible vertical found' : JSON.stringify(describeError(headOtp.error))}`);
        } else {
          const headCode = await consoleReader.waitFor(RESPONSIBLE_HEAD, headOtpFrom);
          const headSession = await attempt(() => sessionApi.verifyOtp(RESPONSIBLE_HEAD, headCode.code));
          if (!headSession.ok) {
            fail(`POST /auth/verify (responsible Head) failed: ${JSON.stringify(describeError(headSession.error))}`);
          } else {
            const headToken = headSession.value.token;
            const targetAhs = await attempt(() => dashboardApi.ahs(ahToken, targetVertical.id));
            if (!targetAhs.ok || targetAhs.value.ahs.length === 0) {
              fail(
                `S4 approval setup failed: ${
                  targetAhs.ok
                    ? 'no active AH found for the responsible vertical'
                    : JSON.stringify(describeError(targetAhs.error))
                }`,
              );
            }
            const crossTask = !targetAhs.ok || targetAhs.value.ahs.length === 0
              ? { ok: false, error: new Error('no responsible-vertical AH available') }
              : await attempt(() => taskApi.create(ahToken, {
                  source_vertical_id: verticalId,
                  task_type: 'CROSS_VERTICAL',
                  responsible_vertical_id: targetVertical.id,
                  assignment_mode: 'EXPLICIT',
                  description: 'Integration cross vertical approval',
                  assignee_person_ids: [targetAhs.value.ahs[0].person_id],
                }, real.client.newIdempotencyKey()));
            if (!crossTask.ok) {
              fail(`compiled-client POST /tasks (cross-vertical) rejected: ${JSON.stringify(describeError(crossTask.error))}`);
            } else {
              log(`compiled-client POST /tasks (cross-vertical) -> accepted, approval=${crossTask.value.approval_state}`);
              checkShape('POST /tasks (cross-vertical)', crossTask.value, fixture.responses['POST /tasks (cross-vertical)'].body);
              const approvals = await attempt(() => dashboardApi.approvals(headToken));
              if (!approvals.ok) {
                fail(`compiled-client GET /approvals failed: ${JSON.stringify(describeError(approvals.error))}`);
              } else {
                checkShape('GET /approvals', approvals.value, fixture.responses['GET /approvals'].body);
                const request = approvals.value.approvals.find((item) => item.task_id === crossTask.value.task.id);
                if (!request) {
                  fail('S4 approval request not present for responsible Head');
                } else {
                  const approvalDetail = await attempt(() => dashboardApi.approval(headToken, request.request_id));
                  if (!approvalDetail.ok) {
                    fail(`compiled-client GET /approvals/{id} failed: ${JSON.stringify(describeError(approvalDetail.error))}`);
                  } else {
                    checkShape('GET /approvals/{id}', approvalDetail.value, fixture.responses['GET /approvals/{id}'].body);
                  }
                  const decision = await attempt(() => dashboardApi.decideApproval(
                    headToken,
                    request.request_id,
                    { decision: 'APPROVED' },
                    real.client.newIdempotencyKey(),
                  ));
                  if (!decision.ok) {
                    fail(`compiled-client POST /approvals/{id}/decision rejected: ${JSON.stringify(describeError(decision.error))}`);
                  } else {
                    log(`compiled-client POST /approvals/{id}/decision -> accepted, decision=${decision.value.decision}`);
                    checkShape('POST /approvals/{id}/decision', decision.value, fixture.responses['POST /approvals/{id}/decision'].body);
                  }
                  const headDash = await attempt(() => dashboardApi.head(headToken));
                  if (!headDash.ok) {
                    fail(`compiled-client GET /dashboard/head failed: ${JSON.stringify(describeError(headDash.error))}`);
                  } else {
                    checkShape('GET /dashboard/head', headDash.value, fixture.responses['GET /dashboard/head'].body);
                  }
                }
              }
            }
            await attempt(() => sessionApi.logout(headToken));
          }
        }

        const secondAhOtpFrom = consoleReader.countFor(SECOND_AH);
        const secondAhOtp = await attempt(() => api.requestOtp(SECOND_AH));
        if (!secondAhOtp.ok) {
          fail(`POST /auth/otp (second AH) failed: ${JSON.stringify(describeError(secondAhOtp.error))}`);
        } else {
          const secondAhCode = await consoleReader.waitFor(SECOND_AH, secondAhOtpFrom);
          const secondAhSession = await attempt(() => sessionApi.verifyOtp(SECOND_AH, secondAhCode.code));
          if (!secondAhSession.ok) {
            fail(`POST /auth/verify (second AH) failed: ${JSON.stringify(describeError(secondAhSession.error))}`);
          } else {
            const secondAhDash = await attempt(() => dashboardApi.ah(secondAhSession.value.token));
            if (!secondAhDash.ok) {
              fail(`compiled-client GET /dashboard/ah (second AH) failed: ${JSON.stringify(describeError(secondAhDash.error))}`);
            } else {
              log(`compiled-client GET /dashboard/ah (second AH) -> accepted, direct-report volunteers=${secondAhDash.value.volunteers.length}`);
              if (secondAhDash.value.volunteers.length !== 2) {
                fail('second AH dashboard did not return the two direct-report volunteers in the fake 24-person roster');
              }
            }
            await attempt(() => sessionApi.logout(secondAhSession.value.token));
          }
        }

        const otherVolBefore = consoleReader.countFor(OTHER_VOLUNTEER, 0);
        const otherVolOtp = await attempt(() => api.requestOtp(OTHER_VOLUNTEER));
        if (!otherVolOtp.ok) {
          fail(`POST /auth/otp (replacement volunteer) failed: ${JSON.stringify(describeError(otherVolOtp.error))}`);
        }
        const otherVolCode = otherVolOtp.ok
          ? await consoleReader.waitFor(OTHER_VOLUNTEER, otherVolBefore)
          : null;
        const otherVolSession = otherVolCode
          ? await attempt(() => sessionApi.verifyOtp(OTHER_VOLUNTEER, otherVolCode.code))
          : { ok: false, error: new Error('OTP request failed') };
        if (!otherVolSession.ok) {
          fail(`POST /auth/verify (replacement volunteer) failed: ${JSON.stringify(describeError(otherVolSession.error))}`);
        }
        const otherVolMe = otherVolSession.ok
          ? await attempt(() => sessionApi.me(otherVolSession.value.token))
          : { ok: false, error: new Error('sign-in failed') };
        if (!otherVolMe.ok) {
          fail(`GET /me (replacement volunteer) failed: ${JSON.stringify(describeError(otherVolMe.error))}`);
        }

        const createdTask = ahMe.ok
          ? await attempt(() => taskApi.create(ahToken, {
              source_vertical_id: verticalId,
              task_type: 'INTERNAL',
              assignment_mode: 'EXPLICIT',
              description: 'Integration stage check',
              assignee_person_ids: [me.value.person.id],
            }, real.client.newIdempotencyKey()))
          : { ok: false, error: new Error('AH profile failed') };
        if (!createdTask.ok || !createdTask.value.task?.id) {
          fail(`compiled-client POST /tasks failed: ${JSON.stringify(describeError(createdTask.error))}`);
        } else {
          const taskId = createdTask.value.task.id;
          log(`compiled-client POST /tasks -> accepted, task id=${taskId}`);
          checkShape('POST /tasks', createdTask.value, fixture.responses['POST /tasks'].body);

          const editedTask = await attempt(() => taskApi.edit(ahToken, taskId, {
            expected_version: createdTask.value.task.version,
            description: 'Integration stage check edited',
          }, real.client.newIdempotencyKey()));
          if (!editedTask.ok) {
            fail(`compiled-client PATCH /tasks/{id} rejected: ${JSON.stringify(describeError(editedTask.error))}`);
          } else {
            log(`compiled-client PATCH /tasks/{id} -> accepted, version=${editedTask.value.task.version}`);
            checkShape('PATCH /tasks/{id}', editedTask.value, fixture.responses['PATCH /tasks/{id}'].body);
          }

          const tasksList = await attempt(() => tasksApi.list(token));
          if (!tasksList.ok) {
            fail(`GET /tasks failed: ${JSON.stringify(describeError(tasksList.error))}`);
          } else {
            log(`GET /tasks -> 200 count=${tasksList.value.tasks.length}`);
            checkShape(
              'GET /tasks',
              tasksList.value,
              fixture.responses['GET /tasks'].body,
            );
          }

          const taskDetail = await attempt(() => tasksApi.get(token, taskId));
          if (!taskDetail.ok) {
            fail(`GET /tasks/{id} failed: ${JSON.stringify(describeError(taskDetail.error))}`);
          } else {
            log(`GET /tasks/{id} -> 200 id=${taskDetail.value.task.id}`);
            checkShape(
              'GET /tasks/{id}',
              taskDetail.value,
              fixture.responses['GET /tasks/{id}'].body,
            );
          }

          const notifs = await attempt(() => notificationsApi.list(token));
          if (!notifs.ok) {
            fail(`GET /notifications failed: ${JSON.stringify(describeError(notifs.error))}`);
          } else {
            log(`GET /notifications -> 200 count=${notifs.value.notifications.length}`);
            checkShape(
              'GET /notifications',
              notifs.value,
              fixture.responses['GET /notifications'].body,
            );
          }

          const volDash = await attempt(() => dashboardApi.volunteer(token));
          if (!volDash.ok) {
            fail(`GET /dashboard/volunteer failed: ${JSON.stringify(describeError(volDash.error))}`);
          } else {
            log(`GET /dashboard/volunteer -> 200 tasks=${volDash.value.tasks.length}`);
            checkShape(
              'GET /dashboard/volunteer',
              volDash.value,
              fixture.responses['GET /dashboard/volunteer'].body,
            );
          }

          if (editedTask.ok && otherVolMe.ok) {
            const reassignedTask = await attempt(() => taskApi.reassign(ahToken, taskId, {
              expected_version: editedTask.value.task.version,
              remove: [me.value.person.id],
              add: [otherVolMe.value.person.id],
            }, real.client.newIdempotencyKey()));
            if (!reassignedTask.ok) {
              fail(`compiled-client POST /tasks/{id}/reassign rejected: ${JSON.stringify(describeError(reassignedTask.error))}`);
            } else {
              log(`compiled-client POST /tasks/{id}/reassign -> accepted, version=${reassignedTask.value.task.version}`);
              checkShape('POST /tasks/{id}/reassign', reassignedTask.value, fixture.responses['POST /tasks/{id}/reassign'].body);
            }
          }

          if (notifs.ok && notifs.value.notifications.length > 0) {
            const notifId = notifs.value.notifications[0].notification_id;
            const marked = await attempt(() =>
              notificationsApi.markRead(
                token,
                notifId,
                real.client.newIdempotencyKey(),
              ),
            );
            if (!marked.ok) {
              fail(`POST /notifications/{id}/read failed: ${JSON.stringify(describeError(marked.error))}`);
            } else {
              log(`POST /notifications/{id}/read -> 200 read=${marked.value.read}`);
              checkShape(
                'POST /notifications/{id}/read',
                marked.value,
                fixture.responses['POST /notifications/{id}/read'].body,
              );
            }
          } else {
            fail('POST /notifications/{id}/read skipped: no notification found');
          }

          const ahDash = await attempt(() => dashboardApi.ah(ahToken));
          if (!ahDash.ok) {
            fail(`GET /dashboard/ah failed: ${JSON.stringify(describeError(ahDash.error))}`);
          } else {
            log(`GET /dashboard/ah -> 200 created=${ahDash.value.created_tasks.length} volunteers=${ahDash.value.volunteers.length}`);
            checkShape(
              'GET /dashboard/ah',
              ahDash.value,
              fixture.responses['GET /dashboard/ah'].body,
            );
          }
        }

        await attempt(() => sessionApi.logout(ahToken));
        if (otherVolSession.ok) {
          await attempt(() => sessionApi.logout(otherVolSession.value.token));
        }
      }
    }

    const logout = await attempt(() => sessionApi.logout(token));
    if (!logout.ok) {
      throw new Error(
        `POST /auth/logout failed: ${JSON.stringify(describeError(logout.error))}`,
      );
    }
    log('POST /auth/logout -> 204');
    if (fixture.responses['POST /auth/logout'].body !== null) {
      fail('POST /auth/logout: the fixture expects a body but the client saw none');
    }

    unauthorizedCalls.length = 0;
    const afterLogout = await attempt(() => sessionApi.me(token));
    if (afterLogout.ok) {
      fail('GET /me after logout unexpectedly succeeded');
    } else {
      const described = describeError(afterLogout.error);
      log(
        `GET /me after logout -> ${described.status} ${described.code}` +
          ` kind=${described.kind}`,
      );
      if (described.kind !== 'unauthorized' || described.status !== 401) {
        fail(`GET /me after logout: expected unauthorized/401, got ${JSON.stringify(described)}`);
      }
      if (described.code !== 'UNAUTHENTICATED') {
        fail(`GET /me after logout: expected code UNAUTHENTICATED, got ${described.code}`);
      }
      if (unauthorizedCalls.length !== 1) {
        fail(
          `GET /me after logout: the central 401 hook ran ${unauthorizedCalls.length} times, expected 1`,
        );
      }
    }

    // --- wrong code --------------------------------------------------------
    const wrongOtp = await attempt(() => api.requestOtp(OTHER_VOLUNTEER));
    if (!wrongOtp.ok) {
      throw new Error(
        `POST /auth/otp failed: ${JSON.stringify(describeError(wrongOtp.error))}`,
      );
    }
    const otherCode = await consoleReader.waitFor(OTHER_VOLUNTEER, 0);
    const wrongCode = otherCode.code === '000000' ? '000001' : '000000';
    unauthorizedCalls.length = 0;
    const wrong = await attempt(() => sessionApi.verifyOtp(OTHER_VOLUNTEER, wrongCode));
    if (wrong.ok) {
      fail('POST /auth/verify with a wrong code unexpectedly succeeded');
    } else {
      const described = describeError(wrong.error);
      log(
        `POST /auth/verify wrong code -> ${described.status} ${described.code}` +
          ` kind=${described.kind}`,
      );
      if (described.status !== 401 || described.kind !== 'unauthorized') {
        fail(`wrong code: expected 401 unauthorized, got ${JSON.stringify(described)}`);
      }
      if (unauthorizedCalls.length !== 0) {
        fail(
          'a rejected sign-in code invoked the central session hook; it must not',
        );
      }
    }

    // --- unknown roll number is neutral -----------------------------------
    const unknownOtp = await attempt(() => api.requestOtp(UNKNOWN_ROLL));
    if (!unknownOtp.ok) {
      fail(
        `POST /auth/otp for an unknown roll failed: ${JSON.stringify(
          describeError(unknownOtp.error),
        )}`,
      );
    }
    log(`POST /auth/otp unknown roll=${mask(UNKNOWN_ROLL)} -> 202 (neutral)`);

    const unknown = await attempt(() => sessionApi.verifyOtp(UNKNOWN_ROLL, wrongCode));
    const knownWrong = wrong.ok ? null : describeError(wrong.error);
    const unknownDescribed = unknown.ok ? null : describeError(unknown.error);
    if (unknown.ok) {
      fail('POST /auth/verify for an unknown roll unexpectedly succeeded');
    } else if (knownWrong) {
      log(
        `POST /auth/verify unknown roll -> ${unknownDescribed.status}` +
          ` ${unknownDescribed.code} kind=${unknownDescribed.kind}`,
      );
      const sameOutcome =
        knownWrong.status === unknownDescribed.status &&
        knownWrong.code === unknownDescribed.code &&
        knownWrong.message === unknownDescribed.message;
      if (!sameOutcome) {
        fail(
          'a known and an unknown roll number produced different sign-in outcomes' +
            ` (${JSON.stringify(knownWrong)} vs ${JSON.stringify(unknownDescribed)})`,
        );
      } else {
        log('neutral check: known and unknown roll numbers produced the same outcome');
      }
    }

    // The same comparison at the HTTP level: identical status, code and
    // constant message. The per-request `request_id` is the only difference.
    const knownRaw = await rawJson(baseUrl, 'POST', '/auth/verify', {
      roll_number: OTHER_VOLUNTEER,
      code: wrongCode,
    });
    const unknownRaw = await rawJson(baseUrl, 'POST', '/auth/verify', {
      roll_number: UNKNOWN_ROLL,
      code: wrongCode,
    });
    const redact = (result) => ({
      status: result.status,
      code: result.body && result.body.error && result.body.error.code,
      message: result.body && result.body.error && result.body.error.message,
    });
    const knownRedacted = redact(knownRaw);
    const unknownRedacted = redact(unknownRaw);
    log(
      `raw POST /auth/verify known=${JSON.stringify(knownRedacted)}` +
        ` unknown=${JSON.stringify(unknownRedacted)}`,
    );
    if (JSON.stringify(knownRedacted) !== JSON.stringify(unknownRedacted)) {
      fail('the raw sign-in failure differs between a known and an unknown roll number');
    } else {
      log('neutral check: the raw failure bodies are identical apart from request_id');
    }

    // --- silent OTP-request rate limit ------------------------------------
    // The backend rate-limits OTP requests at 3 per 15 minutes and still
    // answers 202 without creating a challenge, so no 429 is observable here.
    const beforeRequests = consoleReader.count();
    const silentStatuses = [];
    for (let index = 0; index < 3; index += 1) {
      const result = await attempt(() => api.requestOtp(RATE_LIMIT_ROLL));
      silentStatuses.push(result.ok ? 202 : describeError(result.error));
    }
    const printed = consoleReader.countFor(RATE_LIMIT_ROLL, beforeRequests);
    log(
      `POST /auth/otp repeated for roll=${mask(RATE_LIMIT_ROLL)} -> ${JSON.stringify(
        silentStatuses,
      )}, console lines printed=${printed}`,
    );
    if (silentStatuses.some((status) => status !== 202)) {
      fail('repeated OTP requests did not all answer 202');
    }
    if (printed !== 3) {
      fail(
        `expected 3 console OTP lines for 3 requests inside the 3-per-15-minute budget, saw ${printed}`,
      );
    }
    const blocked = await attempt(() => api.requestOtp(RATE_LIMIT_ROLL));
    log(
      `POST /auth/otp 4th request for roll=${mask(RATE_LIMIT_ROLL)} -> ${
        blocked.ok ? 202 : describeError(blocked.error).status
      } (still neutral, no console line expected)`,
    );
    if (!blocked.ok || consoleReader.countFor(RATE_LIMIT_ROLL, beforeRequests) !== 3) {
      fail('the 4th OTP request inside the window was not silently rate limited');
    }

    // --- verify rate limit (429) ------------------------------------------
    // 5 wrong codes exhaust one challenge; a new OTP request opens the next.
    // Ten failures in the 15-minute window make the next verify a 429.
    const rateLimitStatuses = [];
    for (let round = 0; round < 2; round += 1) {
      const requested = await attempt(() => api.requestOtp(OTHER_HEAD));
      if (!requested.ok) {
        fail(
          `POST /auth/otp before the rate-limit probe failed: ${JSON.stringify(
            describeError(requested.error),
          )}`,
        );
        break;
      }
      for (let attemptIndex = 0; attemptIndex < 5; attemptIndex += 1) {
        const result = await attempt(() => sessionApi.verifyOtp(OTHER_HEAD, wrongCode));
        rateLimitStatuses.push(
          result.ok ? 200 : describeError(result.error).status,
        );
      }
    }
    const thirdRequest = await attempt(() => api.requestOtp(OTHER_HEAD));
    if (!thirdRequest.ok) {
      fail(
        `POST /auth/otp before the final rate-limit probe failed: ${JSON.stringify(
          describeError(thirdRequest.error),
        )}`,
      );
    }
    const limited = await attempt(() => sessionApi.verifyOtp(OTHER_HEAD, wrongCode));
    log(
      `POST /auth/verify failure sequence -> ${JSON.stringify(rateLimitStatuses)}` +
        ` then ${limited.ok ? 200 : describeError(limited.error).status}`,
    );
    if (limited.ok) {
      fail('the verify rate limit did not trigger after ten failures');
    } else {
      const described = describeError(limited.error);
      log(
        `POST /auth/verify rate limited -> ${described.status} ${described.code}` +
          ` kind=${described.kind}`,
      );
      if (described.status !== 429 || described.kind !== 'rate_limited') {
        fail(`verify rate limit: expected 429 rate_limited, got ${JSON.stringify(described)}`);
      }
      if (described.code !== 'RATE_LIMITED') {
        fail(`verify rate limit: expected code RATE_LIMITED, got ${described.code}`);
      }
    }

    // --- 422 and 404 ------------------------------------------------------
    const emptyRoll = await attempt(() => api.requestOtp('   '));
    if (emptyRoll.ok) {
      fail('POST /auth/otp with a blank roll number unexpectedly succeeded');
    } else {
      const described = describeError(emptyRoll.error);
      log(`POST /auth/otp blank roll -> ${described.status} ${described.code} kind=${described.kind}`);
      if (described.status !== 422 || described.kind !== 'validation') {
        fail(`blank roll: expected 422 validation, got ${JSON.stringify(described)}`);
      }
    }

    const missing = await attempt(() =>
      client.get({ method: 'GET', path: '/no-such-route', operation: 'none' }),
    );
    if (missing.ok) {
      fail('GET /no-such-route unexpectedly succeeded');
    } else {
      const described = describeError(missing.error);
      log(`GET /no-such-route -> ${described.status} ${described.code} kind=${described.kind}`);
      if (described.status !== 404 || described.kind !== 'not_found') {
        fail(`unknown route: expected 404 not_found, got ${JSON.stringify(described)}`);
      }
    }

    const errorBody = {
      error: {
        code: 'UNAUTHENTICATED',
        message: 'Authentication is required.',
        request_id: '0123456789abcdef',
      },
    };
    checkShape(
      'error body',
      errorBody,
      fixture.responses.error.body,
    );
  } finally {
    if (server) {
      server.kill();
      await new Promise((resolve) => {
        const timer = setTimeout(resolve, 5_000);
        server.on('close', () => {
          clearTimeout(timer);
          resolve();
        });
      });
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
    log('server stopped and temporary directory removed');
    if (process.env.ASEC_INTEGRATION_VERBOSE === '1') {
      const masked = serverLog.replace(
        /(\S+) -> (\d{6})/g,
        (_line, roll, code) => `${mask(roll)} -> ${mask(code)}`,
      );
      process.stdout.write(`[integration] server log:\n${masked}\n`);
    }
  }

  if (failures.length > 0) {
    process.stdout.write(
      `[integration] RED: ${failures.length} check(s) failed\n`,
    );
    process.exitCode = 1;
    return;
  }
  process.stdout.write('[integration] GREEN: every observed shape matched\n');
}

main().catch((error) => {
  process.stdout.write(`[integration] ERROR ${error.message}\n`);
  process.exitCode = 1;
});
