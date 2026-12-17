from io import BytesIO
import os
from pathlib import Path
import re
import sys
from urllib.parse import parse_qsl,urlencode
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ['PI_HOSTED']='1'
os.environ['PYTHONDONTWRITEBYTECODE']='1'
from serve import Handler

def app(environ, start_response):
    method=environ.get('REQUEST_METHOD','GET')
    if method not in ('GET','HEAD'):
        start_response('405 Method Not Allowed',[('Content-Type','text/plain'),('Allow','GET, HEAD')])
        return [b'Read-only application.']
    path=environ.get('PATH_INFO','/') or '/'
    query=parse_qsl(environ.get('QUERY_STRING',''),keep_blank_values=True,max_num_fields=60)
    marked=[v for k,v in query if k=='__pi_route']
    if marked and path.rstrip('/') in ('/api/index','/api/index.py'):
        path=marked[0] if len(marked)==1 else '/not-found'
    # Assets and API routes are exact allowlists in the reused handler.
    if not re.fullmatch(r'/[A-Za-z0-9._/-]{0,250}',path) or '//' in path or '..' in path.split('/'):
        path='/not-found'
    if path in ('/gno','/payout','/payout/pre-sign'):
        path+='/'
    query=[(k,v) for k,v in query if k not in ('__pi_route','piPath')]
    h=object.__new__(Handler)
    h.path=path+('?' + urlencode(query) if query else '')
    h.command=method
    h.headers={'Host':'127.0.0.1:8768','Sec-Fetch-Site':environ.get('HTTP_SEC_FETCH_SITE')}
    h.wfile=BytesIO()
    res={'code':500,'headers':[]}
    h.send_response=lambda code,*args: res.update(code=int(code))
    h.send_header=lambda k,v:res['headers'].append((k,str(v)))
    h.end_headers=lambda:None
    h.log_message=lambda *args:None
    try:
        h.do_GET()
    except (ValueError,TypeError,KeyError,AttributeError,OSError):
        res={'code':503,'headers':[('Content-Type','application/json; charset=utf-8'),('Cache-Control','no-store')]}
        h.wfile=BytesIO(b'{"error":"The hosted source is temporarily unavailable."}')
    import http
    status=http.HTTPStatus(res['code'])
    start_response(str(status.value)+' '+status.phrase,res['headers'])
    return [b'' if method=='HEAD' else h.wfile.getvalue()]
