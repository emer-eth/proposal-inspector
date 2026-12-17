
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json,urllib.parse,importlib.util,re,subprocess,sys
from pathlib import Path
from threading import BoundedSemaphore
from inspectors import inspect,Refusal
from presign_sources import queue,find_receipt
ROOT=Path(__file__).resolve().parent
ASSETS={'/':('index.html','text/html'),'/style.css':('style.css','text/css'),'/app.mjs':('app.mjs','text/javascript'),'/examples.json':('examples.json','application/json')}
ASSETS.update({'/motion.js': ('motion.js','text/javascript'), '/mark.svg': ('mark.svg','image/svg+xml'), '/fonts/literata.woff2': ('fonts/literata.woff2','font/woff2'), '/fonts/public-sans.woff2': ('fonts/public-sans.woff2','font/woff2'),'/suite.css': ('suite.css', 'text/css'), '/gno/': ('sections/gno/ui/index.html', 'text/html'), '/gno/style.css': ('sections/gno/ui/style.css', 'text/css'), '/gno/inspector.js': ('sections/gno/ui/inspector.js', 'text/javascript'), '/payout/': ('sections/payout/index.html', 'text/html'), '/payout/style.css': ('sections/payout/style.css', 'text/css'), '/payout/app.mjs': ('sections/payout/app.mjs', 'text/javascript'), '/payout/engine.mjs': ('sections/payout/engine.mjs', 'text/javascript'), '/payout/approvals.json': ('sections/payout/approvals.json', 'application/json'), '/payout/receipts.json': ('sections/payout/receipts.json', 'application/json')})
ASSETS.update({
 '/gno/readiness.mjs':('sections/gno/ui/readiness.mjs','text/javascript'),
 '/payout/pre-sign/':('sections/payout/pre-sign.html','text/html'),
 '/payout/preflight.mjs':('sections/payout/preflight.mjs','text/javascript'),
 '/payout/preflight-engine.mjs':('sections/payout/preflight-engine.mjs','text/javascript'),
})
_SPEC=importlib.util.spec_from_file_location('gno_dashboard', ROOT/'sections/gno/serve.py')
_GNO=importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_GNO)
GNO_API={'/v1/inspect','/v1/validators','/v1/submission-access','/v1/admission-preflight','/inspect'}
SLOTS=BoundedSemaphore(6)
class Handler(_GNO.Handler):
 def send(self,data,ctype,status=200):
  self.send_response(status)
  for k,v in {'Content-Type':ctype if ctype.startswith('font/') else ctype+'; charset=utf-8','Content-Length':str(len(data)),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"}.items(): self.send_header(k,v)
  self.end_headers()
  try:self.wfile.write(data)
  except (BrokenPipeError,ConnectionResetError):pass
 def js(self,data,status=200):
  self.send(json.dumps(data,ensure_ascii=False,allow_nan=False).encode(),'application/json',status)
 def log_request(self,code='-',size='-'):
  self.log_message('%s %s %s',self.command,self.path.partition('?')[0],code)
 def do_GET(self):
  if self.headers.get('Host') not in ('127.0.0.1:8768','localhost:8768'):return self.js({'error':'Use the local app address.'},403)
  u=urllib.parse.urlsplit(self.path)
  if u.path in GNO_API:
   if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):return self.js({'error':'Use the local app page.'},403)
   return super().do_GET()
  if u.path in ASSETS:
   f,t=ASSETS[u.path];return self.send((ROOT/f).read_bytes(),t)
  if u.path=='/api/gno/readiness':return self.gno_readiness(u)
  if u.path in ('/api/payout/receipt','/api/payout/queue'):return self.payout_read(u)
  if u.path!='/api/inspect':return self.send((ROOT/'not-found.html').read_bytes(),'text/html',404)
  if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):return self.js({'error':'Use the local app page.'},403)
  if len(u.query)>2500:return self.js({'error':'Link is too long.'},400)
  if not SLOTS.acquire(blocking=False):return self.js({'error':'The verifier is busy. Retry shortly.'},503)
  try:
   q=urllib.parse.parse_qs(u.query,keep_blank_values=True,strict_parsing=True,max_num_fields=1)
   if set(q)!={'url'} or len(q['url'])!=1:raise Refusal('Provide exactly one proposal link.')
   self.js(inspect(q['url'][0]))
  except Refusal as e:self.js({'error':str(e)},422)
  except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError):self.js({'error':'Could not verify the public source for this link. No proposal figures or effects are assumed.'},502)
  finally:SLOTS.release()
 def gno_readiness(self,u):
  if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):return self.js({'status':'unknown','reason':'Use the local app page.'},403)
  if len(u.query)>180:return self.js({'status':'unknown','reason':'Invalid input.'},400)
  if not SLOTS.acquire(blocking=False):return self.js({'status':'unknown','reason':'The verifier is busy. Try again.'},503)
  try:
   q=urllib.parse.parse_qs(u.query,keep_blank_values=True,strict_parsing=True,max_num_fields=2)
   if not set(q)<= {'candidate','proposal'} or len(q.get('candidate',[]))!=1 or any(len(v)!=1 for v in q.values()):raise Refusal('Use one candidate and, optionally, one proposal.')
   candidate=q['candidate'][0];prop=q.get('proposal',[None])[0]
   if not re.fullmatch(r'g1[0-9a-z]{38}',candidate) or prop is not None and not re.fullmatch(r'[1-9][0-9]{0,8}',prop):raise Refusal('Use an official candidate address and GovDAO proposal.')
   p=subprocess.run([sys.executable,'-B',str(ROOT/'sections/gno/engine/admission_readiness.py')],input=json.dumps({'candidate':candidate,'proposal':int(prop) if prop else None}),capture_output=True,text=True,timeout=55,check=True,cwd=ROOT)
   result=json.loads(p.stdout)
   if result.get('status')=='verified' and result.get('subject')!=candidate:raise Refusal('Evidence did not match this candidate.')
   self.js(result)
  except Refusal as e:self.js({'status':'unknown','reason':str(e)},400)
  except (subprocess.SubprocessError,OSError,ValueError,KeyError,TypeError,IndexError,AttributeError):self.js({'status':'unknown','reason':'Fresh matching chain evidence could not be verified.'},502)
  finally:SLOTS.release()
 def payout_read(self,u):
  if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):return self.js({'error':'Use the local app page.'},403)
  if len(u.query)>230:return self.js({'error':'Invalid request.'},400)
  if not SLOTS.acquire(blocking=False):return self.js({'error':'The source checker is busy.'},503)
  try:
   q=urllib.parse.parse_qs(u.query,keep_blank_values=True,strict_parsing=True,max_num_fields=1)
   key='tx' if u.path.endswith('/receipt') else 'safe'
   if set(q)!={key} or len(q[key])!=1:raise Refusal('Provide exactly one public identifier.')
   self.js((find_receipt if key=='tx' else queue)(q[key][0]))
  except Refusal as e:self.js({'error':str(e)},422)
  except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError):self.js({'error':'The public source did not respond. No empty queue or payment result was assumed.'},502)
  finally:SLOTS.release()
if __name__=='__main__':
 print('Multi-chain Proposal Inspector: http://127.0.0.1:8768/ (keep this Terminal open)',flush=True)
 ThreadingHTTPServer(('127.0.0.1',8768),Handler).serve_forever()

