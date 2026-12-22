"""One serial HTTP worker. No runtime dependencies or external data."""
import hashlib,json,time
from http.server import HTTPServer,BaseHTTPRequestHandler
from pathlib import Path
BLOCK=bytes(range(256))*256
class Serial(HTTPServer):
    request_queue_size=128
class Work(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def do_GET(self):
        if self.path=='/ready':
            data={'quota':Path('/sys/fs/cgroup/cpu.max').read_text().strip(),
                  'block':hashlib.sha256(BLOCK).hexdigest(),'completed':self.server.finished}
        else:
            _,ep,slot,units=self.path.split('/')
            j=int(slot);n=int(units)
            if not (1<=n<=50000 and 0<=j<350):
                self.send_error(400);return
            start=time.process_time_ns()
            for _ in range(n):h=hashlib.sha256(BLOCK).digest()
            cost=time.process_time_ns()-start
            self.server.finished+=1
            data=dict(episode=ep,slot=j,units=n,cpu_ns=cost,serial=self.server.finished,block=h.hex())
        body=json.dumps(data,separators=(',',':')).encode()
        self.send_response(200)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Content-Type','application/json')
        self.end_headers()
        self.wfile.write(body)
if __name__=='__main__':
    worker=Serial(('0.0.0.0',8080),Work)
    worker.finished=0
    worker.serve_forever()
