module.exports = {
  apps: [
    {
      name: 'deriv-crypto-ai-bot',
      script: 'run_bot.js',
      autorestart: true,
      watch: false,
      max_memory_restart: '1G',
      restart_delay: 5000,
      env: {
        NODE_ENV: 'production',
        PYTHONUNBUFFERED: '1',
      },
    },
  ],
};
