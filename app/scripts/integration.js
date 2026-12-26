/* eslint-env node */
'use strict';

const assert = require('node:assert/strict');
const { spawn, execFileSync } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');

const app = path.resolve(__dirname, '..');
const repo = path.dirname(app);
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'asec-integration-'));
const bundledPython = path.join(repo, '.venv', process.platform === 'win32'
  ? 'Scripts/python.exe' : 'bin/python');
const python = process.env.ASEC_INTEGRATION_PYTHON ||
  (fs.existsSync(bundledPython) ? bundledPython : 'python');
const env = Object.fromEntries(Object.entries(process.env).filter(([key]) =>
  /^(PATH|SYSTEMROOT|WINDIR|TMP|TEMP|TMPDIR|PATHEXT|LANG)$/i.test(key),
));
const io = { cwd: repo, env, windowsHide: true, stdio: 'ignore' };
const fixture = path.join(app, '__tests__/fixtures/real-api-shapes.json');

async function reservePort() {
  const reservation = net.createServer();
  reservation.listen(0, '127.0.0.1');
  await once(reservation, 'listening');
  const { port } = reservation.address();
  reservation.close();
  await once(reservation, 'close');
  return port;
}

async function awaitHealth(server, baseUrl) {
  const deadline = Date.now() + 30_000;
  while (server.exitCode === null && server.signalCode === null && Date.now() < deadline) {
    const response = await fetch(`${baseUrl}/healthz`, { signal: AbortSignal.timeout(500) })
      .catch(() => null);
    if (response?.ok) {
      return;
    }
    await delay(100);
  }
  throw new Error('Loopback backend did not become healthy.');
}

function loadClient() {
  const output = path.join(temp, 'client');
  execFileSync(process.execPath, [
    require.resolve('typescript/bin/tsc'), '--ignoreConfig', '--outDir', output,
    '--rootDir', 'src', '--module', 'node16', '--target', 'es2022', '--lib', 'es2022,dom',
    '--strict', '--skipLibCheck', '--noEmitOnError',
    'src/auth/authApi.ts', 'src/dashboard/dashboardApi.ts',
  ], { ...io, cwd: app, stdio: 'inherit' });
  return {
    ...require(path.join(output, 'api/client.js')),
    ...require(path.join(output, 'api/contract.js')),
    ...require(path.join(output, 'auth/authApi.js')),
    ...require(path.join(output, 'dashboard/dashboardApi.js')),
    ...require(path.join(output, 'notifications/notificationsApi.js')),
    ...require(path.join(output, 'tasks/tasksApi.js')),
  };
}

function publicValue(key, value) {
  if (typeof value !== 'string') {
    return value;
  }
  if (/token|secret|credential/i.test(key)) {
    return 'synthetic-redacted-value';
  }
  if (key === 'request_id') {
    return 'recorded-request';
  }
  if (/^\d{4}-\d\d-\d\dT/.test(value)) {
    return '2000-01-01T00:00:00+00:00';
  }
  return value;
}

async function exercise(baseUrl, secret) {
  const {
    ApiClient, HttpAuthApi, HttpDashboardApi, HttpNotificationsApi, HttpTasksApi,
    newIdempotencyKey, ENDPOINTS,
  } = loadClient();
  const responses = {};
  let observed;
  const client = new ApiClient({
    baseUrl,
    fetchImpl: async (url, options) => {
      const response = await fetch(url, options);
      const body = response.status === 204 ? null : await response.clone().json();
      observed = { status: response.status, body: JSON.parse(JSON.stringify(body, publicValue)) };
      return response;
    },
  });
  const auth = new HttpAuthApi(client);
  const tasks = new HttpTasksApi(client);
  const dashboards = new HttpDashboardApi(client);
  const inbox = new HttpNotificationsApi(client);
  const copy = (name) => { responses[name] = observed; };
  const login = (actor) => auth.devLogin(`fake-FULL-${actor}`, secret);
  const idempotency = newIdempotencyKey;

  await auth.healthz();
  copy('GET /healthz');
  const { token: volunteer } = await login('VOL-PR-01-01');
  copy('POST /auth/dev-login');
  const me = await auth.me(volunteer);
  assert.equal(me.person.role, 'Volunteer');
  copy('GET /me');
  const { token: ah } = await login('AH-PR-01');
  const { token: fco } = await login('FCO-01');
  const { token: fc } = await login('FC');
  const head = await login('HEAD-PR');
  const ahPerson = await auth.me(ah);
  const { person: ats, token: atsToken } = await login('AH-ATS-01');
  assert.equal((await tasks.list(volunteer)).tasks.length, 0);
  copy('GET /tasks (empty)');
  assert.equal((await inbox.list(volunteer)).notifications.length, 0);
  copy('GET /notifications (empty)');

  const taskBody = {
    source_vertical_id: me.person.vertical_ids[0],
    task_type: 'INTERNAL', assignment_mode: 'EXPLICIT',
    description: 'Synthetic integration task', assignee_person_ids: [me.person.id],
  };
  await assert.rejects(tasks.create(volunteer, taskBody, idempotency()), { status: 403 });
  const created = await tasks.create(ah, taskBody, idempotency());
  copy('POST /tasks');
  assert.equal(created.approval_state, 'NOT_REQUIRED');
  const taskId = created.task.id;
  const listed = await tasks.list(volunteer);
  assert(listed.tasks.some((task) => task.id === taskId));
  copy('GET /tasks');
  await tasks.setAgreement(volunteer, taskId, 'ACCEPTED', idempotency());
  await tasks.updateStatus(volunteer, taskId, 'IN_PROGRESS', idempotency());
  await tasks.updateStatus(volunteer, taskId, 'COMPLETED', idempotency());
  const view = await tasks.get(volunteer, taskId);
  assert.equal(view.task.my_assignment.work_status, 'COMPLETED');
  copy('GET /tasks/{id}');
  await dashboards.volunteer(volunteer);
  copy('GET /dashboard/volunteer');
  await dashboards.ah(ah);
  copy('GET /dashboard/ah');

  const open = await tasks.create(ah, {
    ...taskBody, description: 'Synthetic open task', assignment_mode: 'OPEN',
    assignee_person_ids: [], people_needed: 1,
  }, idempotency());
  assert.equal((await tasks.claim(volunteer, open.task.id, idempotency())).task_id, open.task.id);

  const second = await login('VOL-PR-01-02');
  const replaceable = await tasks.create(ah, taskBody, idempotency());
  const reassigned = await tasks.reassign(ah, replaceable.task.id, {
    expected_version: replaceable.task.version,
    remove: [me.person.id], add: [second.person.id],
  }, idempotency());
  assert(reassigned.task.version > replaceable.task.version);
  copy('POST /tasks/{id}/reassign');
  const replacementView = await tasks.get(second.token, replaceable.task.id);
  assert.equal(replacementView.task.my_assignment.agreement, 'AWAITING');

  const coordinated = await tasks.create(fco, {
    ...taskBody, description: 'Synthetic leadership delegation', assignee_person_ids: [head.person.id],
  }, idempotency());
  const delegatedTask = coordinated.task.id;
  assert((await tasks.list(head.token, { scope: 'assigned' })).tasks.some((item) => item.id === delegatedTask));
  await tasks.setAgreement(head.token, delegatedTask, 'ACCEPTED', idempotency());
  const leadershipCandidates = await tasks.delegations.candidates(head.token, delegatedTask);
  assert(leadershipCandidates.some((person) => person.person_id === ahPerson.person.id));
  await tasks.delegations.create(head.token, delegatedTask, [ahPerson.person.id], idempotency());
  const [toAh] = await tasks.delegations.list(ah, delegatedTask);
  await tasks.delegations.change(ah, toAh.id, { type: 'agreement', agreement: 'ACCEPTED' }, idempotency());
  await tasks.delegations.create(ah, delegatedTask, [me.person.id], idempotency(), toAh.id);
  const [toVolunteer] = await tasks.delegations.list(volunteer, delegatedTask);
  assert.equal(toVolunteer.parent_delegation_id, toAh.id);
  await tasks.delegations.change(volunteer, toVolunteer.id, { type: 'agreement', agreement: 'ACCEPTED' }, idempotency());
  await tasks.delegations.change(volunteer, toVolunteer.id, { type: 'status', status: 'IN_PROGRESS' }, idempotency());
  await tasks.delegations.change(volunteer, toVolunteer.id, { type: 'status', status: 'COMPLETED' }, idempotency());
  assert.equal((await tasks.createdProgress(fco, delegatedTask)).assignees[0].work_status, 'NOT_STARTED');

  await client.post(ENDPOINTS.festivalAnnouncementPublish, {
    token: fc, idempotencyKey: idempotency(),
    body: { all_verticals: true, content: 'Synthetic integration announcement' },
  });
  const notifications = await inbox.list(volunteer);
  copy('GET /notifications');
  const item = notifications.notifications.find((entry) => entry.event_type === 'ANNOUNCEMENT');
  assert(item, 'The announcement created a notification');
  await assert.rejects(inbox.markRead(ah, item.notification_id, idempotency()), { status: 403 });
  assert.equal((await inbox.markRead(volunteer, item.notification_id, idempotency())).read, true);
  copy('POST /notifications/{id}/read');
  assert.equal((await inbox.markRead(volunteer, item.notification_id, idempotency())).read, false);

  for (const decision of ['APPROVED', 'DENIED']) {
    const cross = await tasks.create(ah, {
      ...taskBody, description: `Synthetic cross-vertical ${decision}`,
      task_type: 'CROSS_VERTICAL', responsible_vertical_id: ats.vertical_ids[0],
      assignee_person_ids: [ats.id],
    }, idempotency());
    assert.equal(cross.approval_state, 'PENDING');
    const queue = await dashboards.approvals(atsToken);
    copy('GET /approvals');
    const request = queue.approvals.find((entry) => entry.task_id === cross.task.id);
    assert(request, 'The receiving AH sees the pending request');
    assert(!(await dashboards.approvals(fco)).approvals.some((entry) => entry.request_id === request.request_id));
    assert(!(await inbox.list(fco)).notifications.some((entry) => entry.event_type === 'CROSS_VERTICAL_REQUEST'));
    await assert.rejects(dashboards.decideApproval(fco, request.request_id,
      { decision, message: 'Unescalated decision' }, idempotency()), { status: 403 });
    if (decision === 'APPROVED') {
      const raised = await client.post(ENDPOINTS.escalationRaise, {
        token: atsToken, idempotencyKey: idempotency(),
        body: { item_type: 'APPROVAL_REQUEST', item_id: request.request_id,
          title: 'Synthetic coordination escalation' },
      });
      const escalations = await client.get(ENDPOINTS.escalationList, { token: fco });
      assert(escalations.escalations.some((entry) => entry.id === raised.escalation.id));
    }
    const result = await dashboards.decideApproval(decision === 'APPROVED' ? fco : atsToken, request.request_id,
      { decision, message: 'Synthetic integration decision' }, idempotency());
    assert.equal(result.decision, decision);
    copy('POST /approvals/{id}/decision');
  }

  const newRoll = 'fake-integration-new-volunteer';
  const added = await client.post(ENDPOINTS.addVolunteer, {
    token: ah, idempotencyKey: idempotency(),
    body: { vertical_id: me.person.vertical_ids[0], name: 'Synthetic New Volunteer', roll_number: newRoll },
  });
  const newcomer = await auth.devLogin(newRoll, secret);
  assert.equal((await auth.me(newcomer.token)).person.phone, null);
  assert.equal(newcomer.person.id, added.person_id);
  await auth.saveMyPhone(newcomer.token, '+15550100999');
  assert.equal((await auth.me(newcomer.token)).person.phone, '+15550100999');
  const leave = await client.post(ENDPOINTS.createLeaveRequest, {
    token: newcomer.token, idempotencyKey: idempotency(),
    body: { vertical_id: me.person.vertical_ids[0], reason: 'Synthetic leave request' },
  });
  const leaveDecision = await client.post({
    ...ENDPOINTS.decideLeaveRequest,
    path: `/leave-requests/${leave.leave_request.id}/decision`,
  }, {
    token: ah, idempotencyKey: idempotency(), body: { decision: 'APPROVED' },
  });
  assert.equal(leaveDecision.leave_request.status, 'APPROVED');
  await assert.rejects(auth.me(newcomer.token), { status: 401 });

  await auth.logout(volunteer);
  copy('POST /auth/logout');
  await assert.rejects(auth.me(volunteer), { status: 401 });
  copy('error');
  await assert.rejects(auth.devLogin('fake-FULL-VOL-PR-01-01', 'wrong-local-secret'), { status: 401 });
  return responses;
}

async function main() {
  let server;
  try {
    execFileSync(python, ['-m', 'backend', 'test-setup', '--root', temp], io);
    const profile = path.join(temp, 'deployment.toml');
    const secrets = fs.readFileSync(path.join(temp, 'secrets.env'), 'utf8');
    const secret = secrets.match(/^ASEC_DEV_LOGIN_SECRET=(\S+)$/m)?.[1];
    if (!secret) {
      throw new Error('Disposable sandbox did not provide a development secret.');
    }
    const port = await reservePort();
    server = spawn(python, ['-m', 'backend', '--profile', profile,
      'serve-api', '--host', '127.0.0.1', '--port', String(port)], io);
    await once(server, 'spawn');
    const baseUrl = `http://127.0.0.1:${port}`;
    await awaitHealth(server, baseUrl);
    execFileSync(python, ['-m', 'backend', '--profile', profile, 'deliver', '--once'], io);
    const responses = await exercise(baseUrl, secret);
    if (process.argv.includes('--record')) {
      fs.writeFileSync(fixture, JSON.stringify({
        description: 'Recorded from a disposable managed synthetic backend. Tokens are redacted.',
        responses,
      }, null, 2) + '\n');
    }
    console.log('Offline backend integration passed.');
  } finally {
    if (server?.pid && server.exitCode === null && server.signalCode === null) {
      const stopped = once(server, 'exit');
      server.kill();
      await stopped;
    }
    fs.rmSync(temp, { recursive: true, force: true, maxRetries: 3 });
  }
}

main().catch((error) => {
  console.error(`Offline backend integration failed: ${error.message}`);
  process.exitCode = 1;
});
