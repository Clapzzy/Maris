// A tiny local health server: no Streamlit, browser, data or external network.
import { createServer } from 'node:http';
import { writeFileSync } from 'node:fs';

if (process.env.FAKE_SERVER_MODE === 'exit') process.exit(7);
const server = createServer((request, response) => {
  response.statusCode = ['/_stcore/health', '/api/scenes', '/data-root'].includes(request.url) ? 200 : 404;
  const body = request.url === '/api/scenes' ? '[]' : request.url === '/data-root' ? process.env.MARIS_DATA : 'ok';
  response.end(process.env.FAKE_SERVER_MODE === 'unhealthy' ? 'starting' : body);
});
server.listen(Number(process.argv[2]), '127.0.0.1', () => {
  if (process.env.FAKE_SERVER_PID) writeFileSync(process.env.FAKE_SERVER_PID, String(process.pid));
});
process.on('SIGTERM', () => server.close(() => process.exit(0)));
