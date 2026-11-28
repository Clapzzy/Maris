// A tiny local health server: no Streamlit, browser, data or external network.
import { createServer } from 'node:http';
import { writeFileSync } from 'node:fs';

if (process.env.FAKE_SERVER_MODE === 'exit') process.exit(7);
const server = createServer((request, response) => {
  response.statusCode = request.url === '/_stcore/health' ? 200 : 404;
  response.end(process.env.FAKE_SERVER_MODE === 'unhealthy' ? 'starting' : 'ok');
});
server.listen(Number(process.argv[2]), '127.0.0.1', () => {
  if (process.env.FAKE_SERVER_PID) writeFileSync(process.env.FAKE_SERVER_PID, String(process.pid));
});
process.on('SIGTERM', () => server.close(() => process.exit(0)));
