import { request } from 'node:https';
import { pipeline } from 'node:stream/promises';
import { setTimeout as delay } from 'node:timers/promises';
import express from 'express';
import { Sandbox } from '@vercel/sandbox';

const app = express();
app.disable('x-powered-by');
const PORT = 8765;
const environment = [
  'TRIPWISE_VERCEL_ORIGIN_TOKEN', 'TRIPWISE_MAI_API_KEY',
  'TRIPWISE_MAI_DEEPSEEK_MODEL', 'TRIPWISE_MAI_SILERO_MODEL', 'TRIPWISE_MAI_SILERO_VOICE',
];
const hopByHop = new Set([
  'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
  'te', 'trailer', 'transfer-encoding', 'upgrade',
]);
let readyOrigin;
let starting;

function internalHeaders(host, ip) {
  return {
    'x-tripwise-public-host': host,
    'x-tripwise-client': ip || 'unknown',
    'x-tripwise-origin-token': process.env.TRIPWISE_VERCEL_ORIGIN_TOKEN,
  };
}

async function startOrigin(host) {
  const sandbox = await Sandbox.get({
    name: process.env.TRIPWISE_SANDBOX_NAME || 'tripwise-hobby',
    resume: true,
  });
  const origin = sandbox.domain(PORT);
  const started = await sandbox.runCommand({
    cmd: 'bash',
    args: ['/vercel/sandbox/tripwise/start-sandbox.sh'],
    env: Object.fromEntries(environment.filter((key) => process.env[key]).map((key) => [key, process.env[key]])),
    timeoutMs: 42_000,
  });
  if (started.exitCode !== 0) throw new Error('Не удалось запустить TripWise');
  const headers = internalHeaders(host);
  for (let attempt = 0; attempt < 30; attempt += 1) {
    try {
      const probe = await fetch(`${origin}/api/health`, {
        headers, signal: AbortSignal.timeout(1_500),
      });
      const healthy = probe.ok && (await probe.json()).service === 'TripWise';
      if (healthy) return origin;
      await probe.body?.cancel().catch(() => {});
    } catch {
      // Сервис ещё запускается.
    }
    await delay(350);
  }
  throw new Error('TripWise не ответил на проверку готовности');
}

function getOrigin(host) {
  if (readyOrigin && Date.now() < readyOrigin.validUntil) return readyOrigin.url;
  starting ??= startOrigin(host).then((origin) => {
    readyOrigin = { url: origin, validUntil: Date.now() + 15_000 };
    return origin;
  }).finally(() => { starting = undefined; });
  return starting;
}

app.use(async (req, res) => {
  const publicHost = String(req.headers.host || '');
  if (!/^[a-z0-9][a-z0-9.-]*\.vercel\.app$/.test(publicHost) ||
      !process.env.TRIPWISE_VERCEL_ORIGIN_TOKEN) {
    return res.sendStatus(503);
  }

  try {
    const origin = await getOrigin(publicHost);
    const headers = {};
    for (const [name, value] of Object.entries(req.headers)) {
      if (!hopByHop.has(name) && name !== 'host' && !name.startsWith('x-tripwise-') &&
          !name.startsWith('x-vercel-') && !name.startsWith('x-forwarded-')) {
        headers[name] = value;
      }
    }
    Object.assign(headers, internalHeaders(publicHost, req.headers['x-vercel-forwarded-for']));
    const incoming = await new Promise((resolveResponse, reject) => {
      const upstream = request(origin, {
        method: req.method,
        headers,
        path: req.originalUrl,
        timeout: 230_000,
      }, resolveResponse);
      upstream.once('error', reject);
      upstream.once('timeout', () => upstream.destroy(new Error('TripWise upstream timeout')));
      res.once('close', () => { if (!res.writableEnded) upstream.destroy(); });
      req.pipe(upstream);
    });
    if (incoming.statusCode === 410) {
      incoming.resume();
      throw new Error('Сессия TripWise остановилась во время запроса');
    }
    res.status(incoming.statusCode);
    for (const [key, value] of Object.entries(incoming.headers)) {
      if (!hopByHop.has(key)) res.setHeader(key, value);
    }
    await pipeline(incoming, res);
  } catch {
    readyOrigin = undefined;
    if (!res.headersSent) {
      res.set('Cache-Control', 'no-store').set('Retry-After', '5')
        .status(503).send('TripWise запускается. Попробуйте ещё раз через несколько секунд.');
    } else {
      res.destroy();
    }
  }
});

export default app;
