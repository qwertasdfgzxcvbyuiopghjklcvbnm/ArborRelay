"""Real loopback HTTP regression for generated visualization server."""
from pathlib import Path
import ast, json, os, socket, subprocess, tempfile, time, unittest, urllib.request, shutil

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/visualization.py'
def server(s):
    return next(ast.literal_eval(n.value) for n in ast.parse(s).body if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='SERVER')
def get(url, route='api/tree'):
    with urllib.request.urlopen(url+route,timeout=5) as resp:
        assert resp.status==200
        return json.load(resp)
def run(source, n, instrumented=True, folder='主工作区', expected_directory=True):
    with tempfile.TemporaryDirectory(prefix='wt-poll-') as temp:
        ws=Path(temp);gov=ws/'.governance';(gov/'state').mkdir(parents=True)
        (gov/'config.json').write_text(json.dumps({'workspaceFolder':folder}))
        (ws/folder).mkdir()
        if expected_directory: (ws/folder/'entry').mkdir()
        else: (ws/folder/'entry').write_text('ordinary file')
        registry=gov/'state'/'registry.json'
        registry.write_text(json.dumps({'nodes':{'entry':{'members':{}}},'agents':{}}))
        text=server(source).replace('__ROOT_NODE_JSON__',json.dumps('entry'))
        counter=ws/'snapshots.log'
        if instrumented:
            # Pure observation: one append for each actual call to snapshot().
            text=text.replace('function snapshot() {','function snapshot() {\n  fs.appendFileSync('+json.dumps(str(counter))+', "1\\n")')
        (ws/'server.mjs').write_text(text,encoding='utf8')
        proc=subprocess.Popen(['node',str(ws/'server.mjs')],cwd=ws,env={**os.environ,'WORKSPACE_ROOT':str(ws),'WORKSPACE_AGENT_ID':'fixture-agent'},stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        clients=[]
        try:
            line=proc.stdout.readline().strip();assert line.startswith('WORKSPACE_TREE_URL='),line
            url=line.split('=',1)[1];port=int(url.rstrip('/').rsplit(':',1)[1])
            assert get(url,'health')['ok']
            initial=get(url)
            assert initial['nodes'][0]['exists']==expected_directory,initial
            if folder!='主工作区': assert initial['nodes'][0]['path']==str(ws/folder/'entry'),initial
            old=initial['hash']
            def count():return counter.read_text().count('\n') if counter.exists() else 0
            def begin():
                s=socket.create_connection(('127.0.0.1',port),timeout=3)
                s.sendall(f'GET /api/tree?since={old} HTTP/1.1\r\nHost: localhost:{port}\r\nConnection: close\r\n\r\n'.encode())
                return s
            for i in range(n): clients.append(begin())
            if instrumented:
                deadline=time.monotonic()+3
                while count()<1+n and time.monotonic()<deadline:time.sleep(.005)
                assert count()>=1+n
            else:time.sleep(.12)
            for x in clients: x.shutdown(socket.SHUT_RDWR);x.close()
            clients.clear()
            # Wait for close events and any in-progress checks, then measure two subsequent poll periods.
            time.sleep(.65)
            pre=count();time.sleep(.95);post=count()
            # Concurrent valid waiter after disconnect, then real registry change.
            live=begin();clients.append(live)
            if instrumented:
                deadline=time.monotonic()+3
                while count()<=post and time.monotonic()<deadline:time.sleep(.005)
                assert count()>post
            else:time.sleep(.12)
            registry.write_text(json.dumps({'nodes':{'entry':{'members':{},'created_at':'new'}},'agents':{}}))
            buf=b''
            while True:
                chunk=live.recv(65536)
                if not chunk:break
                buf+=chunk
            header,body=buf.split(b'\r\n\r\n',1)
            assert b'200 OK' in header
            payload=json.loads(body)
            assert payload['hash']!=old and payload['nodes'][0]['created_at']=='new'
            assert get(url)['hash']==payload['hash']
            return post-pre
        finally:
            for x in clients:x.close()
            proc.kill();proc.wait(timeout=3)
            proc.stdout.close();proc.stderr.close()



@unittest.skipUnless(shutil.which("node"), "Node.js is unavailable")
class VisualizationReliabilityTests(unittest.TestCase):
    def test_aborted_long_polls_no_more_snapshots(self):
        for n in (1, 4, 12):
            with self.subTest(clients=n):
                self.assertEqual(run(SOURCE.read_text(),n),0)
    def test_configured_workspace_and_file_in_place_of_directory(self):
        self.assertEqual(run(SOURCE.read_text(),1,folder='custom-work',expected_directory=True),0)
        self.assertEqual(run(SOURCE.read_text(),1,folder='custom-work',expected_directory=False),0)
