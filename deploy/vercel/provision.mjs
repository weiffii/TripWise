import { spawn } from 'node:child_process';
import { access, readFile, readdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Sandbox } from '@vercel/sandbox';

const root = fileURLToPath(new URL('../..', import.meta.url));
const graphs = process.argv[2] && resolve(process.argv[2]);
const name = process.env.TRIPWISE_SANDBOX_NAME || 'tripwise-hobby';
const remote = '/vercel/sandbox/tripwise';
const demoTimeout = 10 * 60 * 1000;
const setupTimeout = 35 * 60 * 1000;

if (!graphs) throw new Error('Укажите путь к каталогу готовых графов OSRM.');
const graphFiles = [];
for (const profile of ['foot', 'car']) {
  await access(resolve(graphs, profile, 'map.osrm.names'));
  const files = await readdir(resolve(graphs, profile), { withFileTypes: true });
  for (const file of files) {
    if (file.isFile() && /^map\.osrm(?:\.|$)/.test(file.name)) {
      graphFiles.push(`${profile}/${file.name}`);
    }
  }
}

const sandbox = await Sandbox.getOrCreate({
  name,
  region: 'iad1',
  resources: { vcpus: 1 },
  ports: [8765],
  timeout: demoTimeout,
  persistent: true,
  snapshotExpiration: 0,
  keepLastSnapshots: { count: 1, deleteEvicted: true },
});

async function run(cmd, args, options = {}) {
  const result = await sandbox.runCommand({ cmd, args, ...options });
  if (result.exitCode !== 0) throw new Error(`${cmd}: код выхода ${result.exitCode}`);
}

async function upload(from, to, command, args) {
  const stream = spawn(command, args, {
    cwd: from,
    stdio: ['ignore', 'pipe', 'inherit'],
    env: { ...process.env, COPYFILE_DISABLE: '1' },
  });
  const result = new Promise((resolveExit, reject) => {
    stream.once('error', reject);
    stream.once('close', (code) => {
      if (code === 0) resolveExit();
      else reject(new Error(`Локальная упаковка завершилась с кодом ${code}`));
    });
  });
  try {
    await Promise.all([
      result,
      run('tar', ['-xzf', '-', '-C', to], { stdin: stream.stdout, stderr: process.stderr }),
    ]);
  } finally {
    if (stream.exitCode === null) stream.kill();
  }
}

try {
  await sandbox.update({ timeout: setupTimeout });
  await run('mkdir', ['-p', `${remote}/state`, `${remote}/source`, `${remote}/graphs`]);
  await run('chmod', ['700', `${remote}/state`]);
  await run('bash', ['-c', 'command -v dockerd >/dev/null || (apt-get update && apt-get install -y --no-install-recommends docker.io)'], {
    sudo: true, stdout: process.stdout, stderr: process.stderr,
  });
  console.log('Загружаю исходники TripWise.');
  await upload(root, `${remote}/source`, 'git', ['archive', '--format=tar.gz', 'HEAD',
    'requirements.txt', 'backend', 'ai_ds', 'config', 'data', 'frontend',
    'deploy/vercel/Dockerfile', 'deploy/vercel/gateway.py', 'deploy/vercel/serve.sh',
  ]);
  console.log('Загружаю пешеходный и автомобильный графы Москвы.');
  await upload(graphs, `${remote}/graphs`, 'tar', ['-czf', '-', ...graphFiles]);
  await sandbox.writeFiles([{
    path: `${remote}/start-sandbox.sh`,
    content: await readFile(new URL('./start-sandbox.sh', import.meta.url)),
  }]);
  await run('bash', [`${remote}/start-sandbox.sh`, 'prepare'], {
    stdout: process.stdout, stderr: process.stderr,
  });
} finally {
  try {
    await sandbox.update({ timeout: demoTimeout });
  } finally {
    await sandbox.stop();
  }
}
console.log('TripWise подготовлен, сессия остановлена для сохранения снимка.');
