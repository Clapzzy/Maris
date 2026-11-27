#!/usr/bin/env python3
"""Drive the CDSE JupyterLab server from the laptop, without SSH.

Uses the standard JupyterHub/Jupyter Server REST API (files) and the kernel
websocket (code). Python stdlib only. Settings come from <repo>/.env:

  LAB_TOKEN=...   # from the lab terminal: echo $JUPYTERHUB_API_TOKEN   (or the hub's Token page)
  LAB_HUB=https://jupyterhub.dataspace.copernicus.eu    # optional
  LAB_SERVER=https://jupyterhub.dataspace.copernicus.eu/user/NAME/   # optional; found from the token

The token never reaches stdout, prompts or logs. Start the Large server in the
browser first: starting it through the API could pick the default (Small) flavour.
"""
import argparse, base64, io, json, os, re, socket, ssl, struct, subprocess, sys, tarfile, time, uuid
import urllib.error, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SESSIONS = ROOT / '.hk' / 'lab-sessions.json'
REMOTE_REPO = 'mystorage/maris'          # relative to the server root; only mystorage/ survives a restart
REMOTE_JOBS = 'mystorage/jobs'
CHUNK = 8 * 1024 * 1024


def env():
    out = {}
    p = ROOT / '.env'
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    out.update({k: v for k, v in os.environ.items() if k.startswith('LAB_')})
    if not out.get('LAB_TOKEN'):
        sys.exit('LAB_TOKEN missing in .env (see docs/lab.md, step 2)')
    out.setdefault('LAB_HUB', 'https://jupyterhub.dataspace.copernicus.eu')
    return out


class Lab:
    def __init__(self):
        e = env()
        self.token, self.hub = e['LAB_TOKEN'], e['LAB_HUB'].rstrip('/')
        self.server = e.get('LAB_SERVER', '').rstrip('/')
        if not self.server:
            user = self.hub_user()
            self.server = f"{self.hub}/user/{urllib.parse.quote(user['name'], safe='@')}"

    # -- HTTP --
    def req(self, method, url, body=None, raw=False, timeout=60):
        data = json.dumps(body).encode() if body is not None and not isinstance(body, bytes) else body
        r = urllib.request.Request(url, data=data, method=method,
                                   headers={'Authorization': 'token ' + self.token, 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                payload = resp.read()
        except urllib.error.HTTPError as err:
            detail = err.read()[:300].decode(errors='replace')
            sys.exit(f'{method} {url.replace(self.token, "***")} -> HTTP {err.code} {detail}')
        except urllib.error.URLError as err:
            sys.exit(f'{method} {url} -> {err.reason}')
        if raw:
            return payload
        return json.loads(payload) if payload else None

    def hub_user(self):
        return self.req('GET', self.hub + '/hub/api/user')

    def api(self, method, path, body=None, **kw):
        return self.req(method, f'{self.server}/api/{path}', body, **kw)

    # -- files --
    def put(self, local, remote):
        data = Path(local).read_bytes()
        self.mkdirs(str(Path(remote).parent))
        path = urllib.parse.quote(remote)
        if len(data) <= CHUNK:
            self.api('PUT', 'contents/' + path, dict(type='file', format='base64', content=base64.b64encode(data).decode()))
        else:
            parts = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)]
            for n, part in enumerate(parts, 1):
                self.api('PUT', 'contents/' + path, dict(type='file', format='base64', name=Path(remote).name, path=remote,
                                                          chunk=-1 if n == len(parts) else n,
                                                          content=base64.b64encode(part).decode()), timeout=300)
                print(f'  chunk {n}/{len(parts)}', file=sys.stderr)
        return len(data)

    def mkdirs(self, remote):
        acc = ''
        for part in [p for p in remote.split('/') if p and p != '.']:
            acc = f'{acc}/{part}' if acc else part
            r = urllib.request.Request(f'{self.server}/api/contents/{urllib.parse.quote(acc)}?content=0', method='GET',
                                       headers={'Authorization': 'token ' + self.token})
            try:
                urllib.request.urlopen(r, timeout=30).read()
            except urllib.error.HTTPError as err:
                if err.code != 404:
                    raise
                self.api('PUT', 'contents/' + urllib.parse.quote(acc), dict(type='directory'))

    def get(self, remote, local):
        url = f'{self.server}/files/{urllib.parse.quote(remote)}'
        r = urllib.request.Request(url, headers={'Authorization': 'token ' + self.token})
        Path(local).parent.mkdir(parents=True, exist_ok=True)
        n = 0
        with urllib.request.urlopen(r, timeout=600) as resp, open(local, 'wb') as f:
            while block := resp.read(1 << 20):
                f.write(block)
                n += len(block)
        return n

    def ls(self, remote):
        m = self.api('GET', 'contents/' + urllib.parse.quote(remote) + '?content=1')
        if m['type'] != 'directory':
            return [(m['name'], m['type'], m.get('size'), m['last_modified'])]
        return sorted((c['name'], c['type'], c.get('size'), c['last_modified']) for c in m['content'])

    # -- kernels (started through /api/sessions: CDSE resets connections to /api/kernels) --
    def kernel(self, name='python3', session=None):
        saved = json.loads(SESSIONS.read_text()) if SESSIONS.exists() else {}
        entry = saved.get(session) if session else None
        if isinstance(entry, dict) and any(s['id'] == entry['session'] for s in self.api('GET', 'sessions')):
            return entry['kernel'], None
        s = self.api('POST', 'sessions', dict(path=f'.hk-{session or uuid.uuid4().hex[:8]}', name='', type='console',
                                              kernel=dict(name=name)), timeout=180)
        if session:
            saved[session] = dict(kernel=s['kernel']['id'], session=s['id'])
            SESSIONS.parent.mkdir(parents=True, exist_ok=True)
            SESSIONS.write_text(json.dumps(saved))
            return s['kernel']['id'], None
        return s['kernel']['id'], s['id']

    def execute(self, code, kernel='python3', session=None, timeout=3600, quiet=False):
        kid, temporary = self.kernel(kernel, session)   # temporary: the session id to delete afterwards
        ws = WebSocket(self.server.replace('https://', 'wss://').replace('http://', 'ws://') +
                       f'/api/kernels/{kid}/channels?session_id={uuid.uuid4().hex}', self.token)
        msg_id = uuid.uuid4().hex
        ws.send(json.dumps(dict(
            header=dict(msg_id=msg_id, username='hk', session=uuid.uuid4().hex, msg_type='execute_request', version='5.3',
                        date=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())),
            parent_header={}, metadata={}, channel='shell', buffers=[],
            content=dict(code=code, silent=False, store_history=False, user_expressions={}, allow_stdin=False,
                         stop_on_error=True))))
        ok, idle, replied, deadline = True, False, False, time.time() + timeout
        try:
            while not (idle and replied):
                if time.time() > deadline:
                    sys.exit(f'timeout after {timeout}s (its kernel keeps running; `lab kernels --kill` stops kernels started by hk)')
                raw = ws.recv(timeout=max(1, deadline - time.time()))
                if raw is None:
                    sys.exit('kernel websocket closed')
                m = json.loads(raw)
                if m.get('parent_header', {}).get('msg_id') != msg_id:
                    continue
                t, c = m['header']['msg_type'], m['content']
                if t == 'stream' and not quiet:
                    (sys.stdout if c['name'] == 'stdout' else sys.stderr).write(c['text'])
                    sys.stdout.flush()
                elif t in ('execute_result', 'display_data') and not quiet:
                    print(c['data'].get('text/plain', '[non-text output]'))
                elif t == 'error':
                    ok = False
                    print(re.sub(r'\x1b\[[0-9;]*m', '', '\n'.join(c['traceback'])), file=sys.stderr)
                elif t == 'execute_reply':
                    replied = True
                    ok = ok and c['status'] == 'ok'
                elif t == 'status' and c['execution_state'] == 'idle':
                    idle = True
        finally:
            ws.close()
            if temporary:
                self.api('DELETE', f'sessions/{temporary}', raw=True)
        return ok

    def sh(self, command, timeout=3600):
        code = (f'import subprocess,sys\nr=subprocess.run({command!r},shell=True,executable="/bin/bash",'
                'stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)\nprint(r.stdout,end="")\n'
                'print(f"[exit {r.returncode}]")\nif r.returncode: raise SystemExit(r.returncode)')
        return self.execute(code, timeout=timeout)


class WebSocket:
    """Minimal RFC 6455 client: text frames, masking, ping/pong, fragmentation."""

    def __init__(self, url, token):
        u = urllib.parse.urlparse(url)
        port = u.port or (443 if u.scheme == 'wss' else 80)
        sock = socket.create_connection((u.hostname, port), timeout=30)
        if u.scheme == 'wss':
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=u.hostname)
        self.sock, self.buf = sock, b''
        key = base64.b64encode(os.urandom(16)).decode()
        path = u.path + ('?' + u.query if u.query else '')
        sock.sendall((f'GET {path} HTTP/1.1\r\nHost: {u.hostname}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                      f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nAuthorization: token {token}\r\n'
                      f'Origin: {u.scheme.replace("ws", "http")}://{u.hostname}\r\n\r\n').encode())
        while b'\r\n\r\n' not in self.buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise SystemExit('websocket handshake: connection closed')
            self.buf += chunk
        head, self.buf = self.buf.split(b'\r\n\r\n', 1)
        if b' 101 ' not in head.split(b'\r\n')[0]:
            raise SystemExit('websocket handshake failed: ' + head.split(b'\r\n')[0].decode(errors='replace'))

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(1 << 16)
            if not chunk:
                raise ConnectionError('closed')
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _frame(self, opcode, payload):
        head = bytes([0x80 | opcode])
        n = len(payload)
        head += bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack('!H', n) if n < 65536 \
            else bytes([0x80 | 127]) + struct.pack('!Q', n)
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def send(self, text):
        self._frame(0x1, text.encode())

    def recv(self, timeout=None):
        self.sock.settimeout(timeout)
        parts = []
        try:
            while True:
                b1, b2 = self._read(2)
                opcode, n = b1 & 0x0F, b2 & 0x7F
                if n == 126:
                    n = struct.unpack('!H', self._read(2))[0]
                elif n == 127:
                    n = struct.unpack('!Q', self._read(8))[0]
                mask = self._read(4) if b2 & 0x80 else None
                data = self._read(n)
                if mask:
                    data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
                if opcode == 0x9:
                    self._frame(0xA, data)
                    continue
                if opcode == 0xA:
                    continue
                if opcode == 0x8:
                    return None
                parts.append(data)
                if b1 & 0x80:
                    return b''.join(parts).decode(errors='replace')
        except socket.timeout:
            raise SystemExit('no kernel output within the timeout')

    def close(self):
        try:
            self._frame(0x8, b'')
            self.sock.close()
        except OSError:
            pass


DOCTOR = r'''
import os, shutil, subprocess, importlib.util, socket
def sh(c):
    return subprocess.run(c, shell=True, capture_output=True, text=True).stdout.strip()
print("cpus", os.cpu_count(), "| cgroup cpu", sh("cat /sys/fs/cgroup/cpu.max 2>/dev/null"))
print("memory", sh("free -g | sed -n 2p"), "| cgroup", sh("cat /sys/fs/cgroup/memory.max 2>/dev/null"))
print("gpu", sh("nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null") or "none")
print("cwd", os.getcwd(), "| home", os.path.expanduser("~"))
for p in (".", "mystorage", "/tmp", "/eodata"):
    try:
        u = shutil.disk_usage(p); print(f"disk {p}: {u.free/1e9:.0f} GB free of {u.total/1e9:.0f} GB")
    except OSError as e:
        print(f"disk {p}: {e.strerror}")
print("/eodata", sh("ls /eodata 2>&1 | head -5 | tr '\n' ' '") or "absent")
print("env names", sorted(k for k in os.environ if k.startswith(("AWS", "S3_", "EODATA", "SH_", "CDSE", "COPERNICUS", "JUPYTERHUB_USER", "EO_"))))
print("JUPYTERHUB_USER", os.environ.get("JUPYTERHUB_USER"))
for m in ("numpy", "scipy", "rasterio", "xarray", "geopandas", "shapely", "sentinelhub", "openeo", "boto3", "torch", "ultralytics", "snappy", "esa_snappy"):
    print("pkg", m, "yes" if importlib.util.find_spec(m) else "no")
print("snap gpt", shutil.which("gpt") or "no")
for host in ("pypi.org", "stream.aisstream.io", "gateway.api.globalfishingwatch.org", "eodata.dataspace.copernicus.eu"):
    try:
        socket.create_connection((host, 443), timeout=5).close(); print("net", host, "ok")
    except OSError as e:
        print("net", host, "FAIL", e)
print("conda envs", sh("ls /opt/conda/envs 2>/dev/null | tr '\n' ' '"))
'''


def main(argv=None):
    p = argparse.ArgumentParser(prog='hk lab', description=__doc__.split('\n')[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('whoami')
    sub.add_parser('doctor')
    s = sub.add_parser('kernels'); s.add_argument('--kill', action='store_true'); s.add_argument('--specs', action='store_true')
    s = sub.add_parser('ls'); s.add_argument('path', nargs='?', default='mystorage')
    s = sub.add_parser('put'); s.add_argument('local'); s.add_argument('remote')
    s = sub.add_parser('get'); s.add_argument('remote'); s.add_argument('local')
    s = sub.add_parser('py'); s.add_argument('code', nargs='?'); s.add_argument('-f', '--file')
    s.add_argument('--kernel', default='geo'); s.add_argument('--session'); s.add_argument('--timeout', type=int, default=3600)
    s = sub.add_parser('sh'); s.add_argument('command'); s.add_argument('--timeout', type=int, default=3600)
    s = sub.add_parser('deploy'); s.add_argument('ref', nargs='?', default='HEAD')
    s = sub.add_parser('bg'); s.add_argument('name'); s.add_argument('command')
    s = sub.add_parser('ps')
    s = sub.add_parser('tail'); s.add_argument('name'); s.add_argument('-n', type=int, default=30)
    s = sub.add_parser('stop'); s.add_argument('name')
    a = p.parse_args(argv)
    lab = Lab()
    if a.cmd == 'whoami':
        u = lab.hub_user()
        servers = u.get('servers') or {}
        print('user', u['name'], '| server', lab.server, '| last activity', u.get('last_activity'))
        for name, s in servers.items():
            print(f"  server {name or '(default)'} ready={s.get('ready')} started={s.get('started')} options={s.get('user_options')}")
        if not servers:
            print('  no running server: start the Large flavour in the browser first')
        return 0
    if a.cmd == 'doctor':
        print('server', lab.server)
        print('status', lab.api('GET', 'status'))
        return 0 if lab.execute(DOCTOR) else 1
    if a.cmd == 'kernels':
        if a.specs:
            for name, spec in lab.api('GET', 'kernelspecs')['kernelspecs'].items():
                print(name, '|', spec['spec']['display_name'])
            return 0
        for s in lab.api('GET', 'sessions'):
            ours = s['path'].startswith('.hk-')
            print(s['id'][:8], s['kernel']['name'], s['kernel']['execution_state'], s['path'], '(hk)' if ours else '')
            if a.kill and ours:   # never touch teammates' notebooks
                lab.api('DELETE', f"sessions/{s['id']}", raw=True)
        return 0
    if a.cmd == 'ls':
        for name, typ, size, mod in lab.ls(a.path):
            print(f"{typ[:3]} {size if size is not None else '':>12} {mod[:16]} {name}")
        return 0
    if a.cmd == 'put':
        print(f'put {lab.put(a.local, a.remote)} bytes -> {a.remote}')
        return 0
    if a.cmd == 'get':
        print(f'got {lab.get(a.remote, a.local)} bytes -> {a.local}')
        return 0
    if a.cmd == 'py':
        code = Path(a.file).read_text() if a.file else (a.code if a.code is not None else sys.stdin.read())
        return 0 if lab.execute(code, a.kernel, a.session, a.timeout) else 1
    if a.cmd == 'sh':
        return 0 if lab.sh(a.command, a.timeout) else 1
    if a.cmd == 'deploy':
        sha = subprocess.run(['git', 'rev-parse', '--short', a.ref], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        blob = subprocess.run(['git', 'archive', '--format=tar.gz', a.ref], cwd=ROOT, capture_output=True, check=True).stdout
        tmp = ROOT / '.hk' / 'lab-deploy.tar.gz'
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(blob)
        lab.put(tmp, 'mystorage/maris-code.tar.gz')
        ok = lab.sh(f'mkdir -p {REMOTE_REPO} && tar -xzf mystorage/maris-code.tar.gz -C {REMOTE_REPO} && '
                    f'echo {sha} > {REMOTE_REPO}/DEPLOYED && rm mystorage/maris-code.tar.gz && '
                    f'(test ! -f {REMOTE_REPO}/requirements-lab.txt || pip install -q --user -r {REMOTE_REPO}/requirements-lab.txt)')
        print(f'deployed {sha} to {REMOTE_REPO}')
        return 0 if ok else 1
    if a.cmd == 'bg':
        if not re.fullmatch(r'[a-z0-9_-]{1,40}', a.name):
            sys.exit('job names are lowercase letters, digits, - and _')
        q = a.command.replace("'", "'\"'\"'")
        # The kernel starts in the server root; jobs run from the deployed repo and log into mystorage/jobs.
        return 0 if lab.sh(f"R=$PWD; mkdir -p $R/{REMOTE_JOBS}; cd $R/{REMOTE_REPO} 2>/dev/null || true; "
                           f"nohup setsid bash -lc '{q}' > $R/{REMOTE_JOBS}/{a.name}.log 2>&1 < /dev/null & "
                           f"echo $! > $R/{REMOTE_JOBS}/{a.name}.pid; echo started {a.name} pid $!") else 1
    if a.cmd == 'ps':
        return 0 if lab.sh(f'cd {REMOTE_JOBS} 2>/dev/null || exit 0; for f in *.pid; do [ -e "$f" ] || continue; '
                           f'n=${{f%.pid}}; p=$(cat $f); if kill -0 $p 2>/dev/null; then s=RUNNING; else s=DEAD; fi; '
                           f'echo "$n $s pid $p | $(tail -n1 $n.log | cut -c1-90)"; done') else 1
    if a.cmd == 'tail':
        return 0 if lab.sh(f'tail -n {a.n} {REMOTE_JOBS}/{a.name}.log') else 1
    if a.cmd == 'stop':
        return 0 if lab.sh(f'kill -- -$(cat {REMOTE_JOBS}/{a.name}.pid) && echo stopped {a.name}') else 1


if __name__ == '__main__':
    sys.exit(main())
