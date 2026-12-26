/* eslint-env node */
'use strict';

const http = require('node:http');
const { randomBytes, randomUUID } = require('node:crypto');

function normalizeFault(value = 'none') {
  if (!['none', 'rate-limit', 'unauthorized'].includes(value)) {
    throw new Error('Mock fault must be none, rate-limit, or unauthorized.');
  }
  return value;
}

function json(response, status, payload) {
  response.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
  });
  response.end(JSON.stringify(payload));
}

function reject(response, status, code) {
  json(response, status, { error: { code, message: 'Request failed.', request_id: randomUUID() } });
}

async function readToken(request) {
  let body = '';
  for await (const chunk of request) {
    body += chunk;
    if (body.length > 32_768) {
      return null;
    }
  }
  try {
    const parsed = JSON.parse(body);
    return typeof parsed?.id_token === 'string' && parsed.id_token.length <= 8192
      ? parsed.id_token : null;
  } catch {
    return null;
  }
}

function createMockServer({ fault: requestedFault, verifyGoogle } = {}) {
  const fault = normalizeFault(requestedFault);
  const sessions = new Map();

  async function route(request, response) {
    const pathname = new URL(request.url, 'http://localhost').pathname;
    const endpoint = `${request.method} ${pathname}`;
    if (endpoint === 'GET /healthz') {
      return json(response, 200, { status: 'ok' });
    }
    if (endpoint === 'POST /auth/google') {
      if (fault === 'rate-limit') {
        return reject(response, 429, 'RATE_LIMITED');
      }
      const proof = await readToken(request);
      if (!proof) {
        return reject(response, 422, 'INVALID_REQUEST');
      }
      const person = verifyGoogle ? await verifyGoogle(proof) : null;
      if (!person) {
        return reject(response, 401, 'UNAUTHENTICATED');
      }
      const token = randomBytes(32).toString('base64url');
      const expires = Date.now() + 7 * 24 * 60 * 60 * 1000;
      sessions.set(token, { person, expires });
      return json(response, 200, {
        token, expires_at: new Date(expires).toISOString(),
        person: { id: person.id, role: person.role, vertical_ids: person.vertical_ids },
      });
    }
    if (!['GET /me', 'GET /me/consent', 'POST /auth/logout'].includes(endpoint)) {
      return reject(response, 404, 'NOT_FOUND');
    }
    const token = request.headers.authorization?.match(/^Bearer (\S+)$/)?.[1];
    const session = sessions.get(token);
    if (fault === 'unauthorized' || !session || session.expires <= Date.now()) {
      sessions.delete(token);
      return reject(response, 401, 'UNAUTHENTICATED');
    }
    if (endpoint === 'POST /auth/logout') {
      sessions.delete(token);
      response.writeHead(204, { 'Cache-Control': 'no-store' });
      return response.end();
    }
    if (endpoint === 'GET /me/consent') {
      return json(response, 200, { required_version: null, accepted_version: null });
    }
    return json(response, 200, { person: session.person });
  }

  const server = http.createServer((request, response) => {
    route(request, response).catch(() => {
      if (!response.headersSent) {
        reject(response, 500, 'INTERNAL_ERROR');
      }
    });
  });
  return { server, fault };
}

if (require.main === module) {
  const port = Number(process.env.MOCK_PORT || '8787');
  if (!Number.isInteger(port) || port < 1 || port > 65535 || process.argv.length > 2) {
    console.error('Run npm run mock with optional MOCK_PORT and MOCK_FAULT.');
    process.exitCode = 1;
  } else {
    const { server } = createMockServer({ fault: process.env.MOCK_FAULT });
    server.listen(port, '127.0.0.1', () => {
      console.log(`ASEC mock API on loopback port ${port}. Use a test-injected verifier for sign-in.`);
    });
  }
}

module.exports = { createMockServer, normalizeFault };
