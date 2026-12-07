/**
 * PM2 entry point for Deriv Crypto AI Bot.
 * Spawns the Python process so PM2 can manage it on Windows.
 */
const { spawn } = require('child_process');
const path = require('path');

const pythonCmd = process.platform === 'win32' ? 'python' : 'python3';
const scriptPath = path.join(__dirname, 'main.py');
const args = process.argv.slice(2).length > 0 ? process.argv.slice(2) : ['--paper', '3600'];

const child = spawn(pythonCmd, [scriptPath, ...args], {
  stdio: 'inherit',
  env: { ...process.env, PYTHONUNBUFFERED: '1' },
  shell: true,
});

child.on('exit', (code) => {
  process.exit(code || 0);
});

child.on('error', (err) => {
  console.error('Failed to start Python bot:', err);
  process.exit(1);
});
