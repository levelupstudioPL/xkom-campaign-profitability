"""macOS: nowa wersja serwera zamyka starszą, ale nigdy cudzego programu ani nowszej wersji."""
import sys

import pytest

import server


def test_is_older():
    assert server._is_older("0.4.9", "0.11.0")
    assert not server._is_older("0.11.1", "0.11.1")
    assert not server._is_older("0.12.0", "0.11.1")
    assert not server._is_older(None, "0.11.1") and not server._is_older("dev", "0.11.1")


def _run(monkeypatch, tmp_path, version, name):
    import socket
    import subprocess
    import sys
    import time
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    f = tmp_path / f"{name}.py"
    f.write_text(f'''import http.server,json
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({{"version": {version!r}}}).encode())
    def log_message(self,*a): pass
http.server.HTTPServer(("127.0.0.1",{port}),H).serve_forever()''')
    p = subprocess.Popen([sys.executable, str(f)])
    for _ in range(50):
        if server._port_in_use("127.0.0.1", port):
            break
        time.sleep(0.1)
    real = subprocess.run

    def fake(cmd, **kw):     # lsof bywa niedostępny w CI — podstawiamy PID, ps zostaje prawdziwy
        if "lsof" in cmd[0]:
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{p.pid}\n", stderr="")
        return real(cmd, **kw)
    monkeypatch.setattr(subprocess, "run", fake)
    try:
        return server._replace_older_server("127.0.0.1", port), p.poll() is not None or _dead(p)
    finally:
        p.kill()
        p.wait()


def _dead(p):
    try:
        p.wait(timeout=1)
        return True
    except Exception:
        return False


@pytest.mark.skipif(sys.platform == "win32", reason="podmiana działającego serwera dotyczy macOS (ps, sygnały)")
def test_replaces_only_older_perfo(monkeypatch, tmp_path):
    assert _run(monkeypatch, tmp_path, "0.4.9", "PerfoDailyServer") == (True, True)
    monkeypatch.undo()
    assert _run(monkeypatch, tmp_path, "99.0.0", "PerfoDailyServer") == (False, False)
