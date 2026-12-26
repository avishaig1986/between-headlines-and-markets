import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { readFile, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const dashboardFile = fileURLToPath(new URL('./data/dashboard.json', import.meta.url));

function dashboardData() {
  return {
    name: 'dashboard-data',
    configureServer(server) {
      server.middlewares.use('/between-headlines-and-markets/dashboard.json', (_request, response) => {
        readFile(dashboardFile, (error, contents) => {
          if (error) {
            server.config.logger.error(`Cannot read dashboard data: ${error.message}`);
            response.statusCode = 500;
            response.end('Cannot read dashboard data');
            return;
          }
          response.setHeader('Content-Type', 'application/json; charset=utf-8');
          response.end(contents);
        });
      });
    },
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'dashboard.json', source: readFileSync(dashboardFile) });
    },
  };
}

export default defineConfig({
  plugins: [react(), dashboardData()],
  base: '/between-headlines-and-markets/',
  server: {
    watch: { ignored: ['**/data/dashboard.json'] },
  },
});
