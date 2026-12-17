
import base64,json,re,urllib.request,urllib.parse
from datetime import datetime,timezone

class Refusal(ValueError): pass
def need(x,msg="The source returned incomplete or mismatched evidence."):
 if not x: raise Refusal(msg)
def full(p,x): return isinstance(x,str) and re.fullmatch(p,x) is not None
HASH=r'0x[0-9a-fA-F]{64}'
ADDR=r'0x[0-9a-fA-F]{40}'
KEY=r'[1-9A-HJ-NP-Za-km-z]{32,44}'
DEC=r'[1-9][0-9]{0,77}'
GOV='0x0000000000000000000000000000000000002004'
BNB_ID='114845766147238826793403912415069626132065820864163761373883868914692397976587'
BNB_TX='0x99795be1ceca6bafba243770ad205caf929a308b7fa6d808827316b098cde0f5'
CREATED='0x7d84a6263ae0d98d3329bd7b46bb4e8d6f98cd35a7adb45c274c8b7fd5ebd5e0'
STATES=['Pending','Active','Canceled','Defeated','Succeeded','Queued','Expired','Executed']
EVM={
 'bscscan.com':(56,'BNB Smart Chain','https://bsc-dataseed.bnbchain.org'),
 'etherscan.io':(1,'Ethereum','https://ethereum-rpc.publicnode.com'),
 'arbiscan.io':(42161,'Arbitrum One','https://arbitrum.gateway.tenderly.co'),
 'optimistic.etherscan.io':(10,'Optimism','https://optimism-rpc.publicnode.com'),
 'basescan.org':(8453,'Base','https://mainnet.base.org'),
 'polygonscan.com':(137,'Polygon','https://polygon-bor-rpc.publicnode.com'),
 'snowscan.xyz':(43114,'Avalanche C-Chain','https://api.avax.network/ext/bc/C/rpc')
}
NAMES={str(v[0]):v[1] for v in EVM.values()}|{'100':'Gnosis','250':'Fantom','324':'ZKsync Era','59144':'Linea','534352':'Scroll','42220':'Celo','11155111':'Sepolia testnet','97':'BNB Smart Chain testnet'}
COSMOS={
 'cosmos':('Cosmos Hub','cosmoshub-4','https://cosmos-rest.publicnode.com'),
 'osmosis':('Osmosis','osmosis-1','https://osmosis-rest.publicnode.com'),
 'injective':('Injective','injective-1','https://injective-rest.publicnode.com'),
}
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*a,**k): return None
OPENER=urllib.request.build_opener(NoRedirect)
def get(url,payload=None):
 headers={'Accept':'application/json','User-Agent':'ProposalInspectorLocal/1.0'}
 data=None
 if payload is not None: headers['Content-Type']='application/json';data=json.dumps(payload).encode()
 with OPENER.open(urllib.request.Request(url,data=data,headers=headers),timeout=8) as r: body=r.read(2_000_001)
 need(len(body)<=2_000_000,'The source response is too large.')
 return json.loads(body)
def rpc(url,method,params):
 need(method in ('eth_chainId','eth_call','eth_getTransactionReceipt','getAccountInfo'),'Unsupported read method.')
 a=get(url,dict(jsonrpc='2.0',id=1,method=method,params=params))
 need(a.get('id')==1 and a.get('result') is not None,'The public node did not provide the requested record.')
 return a['result']
def evm_rpc(url,chain,method,params):
 call=lambda i,m,p:dict(jsonrpc='2.0',id=i,method=m,params=p)
 d=get(url,[call(1,'eth_chainId',[]),call(2,method,params)])
 need(isinstance(d,list) and len(d)==2,'No chain-bound response from the public node.')
 by={x.get('id'):x for x in d}
 need(int(by[1]['result'],16)==chain and by[2].get('result') is not None,'The public node did not provide matching chain evidence.')
 return by[2]['result']

def detect(raw):
 need(isinstance(raw,str) and 0<len(raw)<=800,'Paste a supported proposal or transaction URL.')
 u=urllib.parse.urlsplit(raw.strip()); h=u.hostname; path=u.path.rstrip('/')
 need(u.scheme=='https' and h and not (u.username or u.password or u.port) and '%' not in path,'Use an ordinary HTTPS link without credentials or a custom port.')
 s=lambda kind,key,**kw: dict(kind=kind,key=key,url='https://'+h+path,**kw)
 if h=='gno.land':
  m=re.fullmatch(r'/r/gov/dao:('+DEC+r')',path)
  if m and len(m[1])<=9:return s('gno',m[1])
 if h in {'snapshot.org','www.snapshot.org','snapshot.box','v1.snapshot.box'}:
  m=re.fullmatch(r'/(?:s:)?([a-z0-9.-]{1,100})/proposal/([0-9A-Za-z]{46,66})',(u.fragment or path).rstrip('/'))
  if m and (full(HASH,m[2]) or full(r'Qm[1-9A-HJ-NP-Za-km-z]{44}',m[2])):
   return dict(kind='snapshot',key=m[2],space=m[1],url='https://'+h+'/#'+(u.fragment or path).rstrip('/'))
 if h in {'tally.xyz','www.tally.xyz','cactushq.xyz','www.cactushq.xyz'}:
  m=re.fullmatch(r'/gov/bnb-chain/proposal/('+DEC+r')',path)
  if m and int(m[1])<2**256:
   gov=urllib.parse.parse_qs(u.query).get('govId')
   need(gov is None or len(gov)==1 and gov[0].lower()=='eip155:56:'+GOV,'This URL does not identify BNB mainnet’s official governor.')
   return s('bnb',m[1])
  raise Refusal('This Tally proposal route is not indexed here. If you have its on-chain creation transaction, paste the explorer link instead.')
 if h in EVM:
  m=re.fullmatch(r'/tx/('+HASH+r')',path)
  if m:return s('evm',m[1].lower(),host=h)
 if h in {'mintscan.io','www.mintscan.io'}:
  m=re.fullmatch(r'/(cosmos|osmosis|injective)/proposals/('+DEC+r')',path)
  if m and len(m[2])<=12:return s('cosmos',m[2],network=m[1])
 if h in {'v2.realms.today','app.realms.today','realms.today'}:
  m=re.fullmatch(r'/dao/('+KEY+r')/proposal/('+KEY+r')(?:/overview)?',path)
  if m:return s('solana',m[2],realm=m[1])
  raise Refusal('Use a Realms proposal link with the DAO address and proposal address, not a DAO nickname.')
 raise Refusal('This link format is not supported. No chain or impact was guessed.')

def record(d,chain,kind,title,state,detail='',**kw):
 return {**d,'chain':chain,'evidence':kind,'title':title,'state':state,'description':detail,'effect':'Not independently verified by this intake','checkedAt':datetime.now(timezone.utc).isoformat(),**kw}
def snapshot(d):
 query='query ($id: String!) { proposal(id: $id) { id title body state network space { id name } choices scores scores_state votes strategies { name network } snapshot } }'
 p=get('https://hub.snapshot.org/graphql',{'query':query,'variables':{'id':d['key']}}).get('data',{}).get('proposal')
 need(p and p.get('id')==d['key'] and p.get('space',{}).get('id')==d['space'],'Snapshot did not confirm this proposal in the linked space.')
 n=str(p.get('network') or '')
 name=NAMES.get(n,'Voting network '+n if n else 'Voting network not declared')
 scores=p.get('scores'); choices=p.get('choices',[])
 rows=[{'choice':c,'reported_score':scores[i] if isinstance(scores,list) and len(scores)==len(choices) else None} for i,c in enumerate(choices[:40])]
 return record(d,name,'Off-chain Snapshot vote',p['title'],p['state'],p.get('body','')[:16000],
  scope='Reference network for voting only. This vote is not proof of execution.',details={'DAO':p['space']['name'],'Network ID':n,'Snapshot block':str(p.get('snapshot','')),'Votes':p.get('votes'),'Score state':p.get('scores_state'),'Strategy networks':[x.get('network') for x in p.get('strategies',[])]},rows=rows)

def cosmos(d):
 name,network,api=COSMOS[d['network']]
 n=get(api+'/cosmos/base/tendermint/v1beta1/node_info')['default_node_info']['network'];need(n==network,'The endpoint did not report the expected chain.')
 p=get(api+'/cosmos/gov/v1/proposals/'+d['key'])['proposal'];need(str(p['id'])==d['key'])
 rows=[]
 for m in p.get('messages',[])[:40]:
  c=m.get('content',{}) if isinstance(m,dict) else {};c=c if isinstance(c,dict) else {}
  rows.append({'message':m.get('@type','Unknown'),'legacy_type':c.get('@type'),'authority':m.get('authority')})
 return record(d,name,'On-chain Cosmos governance record',p['title'],p['status'].removeprefix('PROPOSAL_STATUS_').replace('_',' ').title(),p.get('summary','')[:16000],scope='Proposal state and message types from the chain. Effects are not simulated.',details={'Network':network,'Voting ends':p.get('voting_end_time'),'Recorded tally (raw units)':p.get('final_tally_result')},rows=rows)

def gno(d):
 body='gno.land/r/gov/dao:'+d['key'];api='https://rpc.gno.land'
 q=urllib.parse.urlencode({'path':json.dumps('vm/qrender'),'data':'0x'+body.encode().hex(),'height':'0'})
 out=get(api+'/abci_query?'+q)['result']['response']['ResponseBase'];need(out.get('Error') is None and out.get('Data'))
 raw=base64.b64decode(out['Data'],validate=True).decode()
 header=re.search(r'^#{1,6}\s+Prop(?:osal)?\s*#'+re.escape(d['key'])+r'\s*-\s*(.{1,240})$',raw,re.I|re.M)
 need(header,'Gno.land did not return the requested proposal.')
 title=header[1]
 m=re.search(r'^- \*\*(Proposal is [^*\n]+)\*\*',raw,re.M)
 return record(d,'Gno.land','GovDAO chain-rendered record',title,m[1] if m else 'See proposal record',raw[:16000],scope='Use the existing Gno.land Inspector for supported validator and submission-gate checks.',details={'GovDAO proposal ID':d['key']},rows=[])

def event(data):
 need(full(r'0x[0-9a-fA-F]+',data) and len(data)%2==0 and len(data)<=200002)
 raw=bytes.fromhex(data[2:]);need(len(raw)>=288)
 def at(i):need(isinstance(i,int) and i>=0 and i+32<=len(raw));return int.from_bytes(raw[i:i+32],'big')
 def ptr(i):
  p=at(i);need(p>=288 and p%32==0 and p+32<=len(raw));return p
 def string(p,limit=20000):
  n=at(p);need(n<=limit and p+32+n<=len(raw));return raw[p+32:p+32+n]
 def arr(i,mode):
  p=ptr(i);n=at(p);b=p+32;need(n<=80 and b+32*n<=len(raw))
  out=[]
  for k in range(n):
   j=b+k*32;x=at(j)
   if mode=='address':
    need(x<2**160);out.append('0x'+format(x,'040x'))
   elif mode=='uint':out.append(str(x))
   else:
    need(x>=32*n and x%32==0)
    v=string(b+x,limit=40000)
    out.append(v.decode('utf8','strict') if mode=='text' else '0x'+v.hex())
  return out
 targets=arr(64,'address'); vals=arr(96,'uint'); sigs=arr(128,'text'); calldata=arr(160,'bytes')
 need(len(targets)==len(vals)==len(sigs)==len(calldata) and at(32)<2**160)
 desc=string(ptr(256)).decode('utf8','strict'); title=next((s.strip('# \t') for s in desc.splitlines() if s.strip()),'Untitled proposal')
 rows=[{'target':a,'native_value_raw':v,'stored_signature':s or None,'selector':c[:10] if len(c)>=10 else None,'calldata':c if len(c)<1500 else c[:130]+'…'} for a,v,s,c in zip(targets,vals,sigs,calldata)]
 return {'id':str(at(0)),'title':title[:240],'desc':desc,'proposer':'0x'+format(at(32),'040x'),'start':str(at(192)),'end':str(at(224)),'rows':rows}
def evm(d,host,tx):
 cid,name,api=EVM[host]
 r=evm_rpc(api,cid,'eth_getTransactionReceipt',[tx])
 need(r.get('transactionHash','').lower()==tx and r.get('status')=='0x1','The transaction is not a matching successful receipt.')
 logs=[x for x in r.get('logs',[]) if x.get('topics')==[CREATED] and not x.get('removed') and full(ADDR,x.get('address'))]
 need(len(logs)==1,'This transaction does not contain exactly one supported Governor ProposalCreated event.')
 log=logs[0];gov=log['address'].lower()
 p=event(log['data']); state='Created; current state not verified'
 if d['kind']=='bnb':need(gov==GOV and p['id']==d['key'],'The official governor and proposal ID did not match the receipt.')
 try:
  s=evm_rpc(api,cid,'eth_call',[{'to':gov,'data':'0x3e4f49e6'+format(int(p['id']),'064x')},'latest'])
  if full(r'0x[0-9a-fA-F]{64}',s) and int(s,16)<len(STATES):state=STATES[int(s,16)]
 except (ValueError,OSError,KeyError,TypeError): pass
 return record(d,name,'On-chain Governor creation event',p['title'],state,p['desc'],
  scope='The emitting contract and stored actions are shown. They do not prove the effects or the legitimacy of the DAO.',details={'Proposal ID':p['id'],'Governor':gov,'Proposer':p['proposer'],'Creation block':str(int(r['blockNumber'],16)),'Start (Governor clock)':p['start'],'End (Governor clock)':p['end'],'Official BNB Governor':cid==56 and gov==GOV},rows=p['rows'],receipt='https://'+host+'/tx/'+tx)
def bnb(d):
 cid,name,api=EVM['bscscan.com']
 ident=format(int(d['key']),'064x')
 if d['key']==BNB_ID:
  # Canonical link known from BNB Chain's announcement. The receipt still has to bind ID and governor.
  return evm(d,'bscscan.com',BNB_TX)
 raw=evm_rpc(api,cid,'eth_call',[{'to':GOV,'data':'0x3e4f49e6'+ident},'latest'])
 need(full(r'0x[0-9a-fA-F]{64}',raw) and int(raw,16)<len(STATES),'The official BNB Governor did not confirm this ID.')
 try:
  snap=evm_rpc(api,cid,'eth_call',[{'to':GOV,'data':'0x2d63f693'+ident},'latest'])
  block=evm_rpc(api,cid,'eth_getBlockByNumber',[hex(int(snap,16)),True])
  candidates=[x['hash'].lower() for x in block['transactions'] if isinstance(x,dict) and x.get('to','')==GOV and x.get('input','').startswith('0x7d5e81e2') and full(HASH,x.get('hash'))]
  # Snapshot can be later than creation. Match exact evidence or return state only.
  if len(candidates)<=4:
   for tx in candidates:
    try:return evm(d,'bscscan.com',tx)
    except (ValueError,OSError,KeyError,TypeError,AttributeError):pass
 except (ValueError,OSError,KeyError,TypeError,AttributeError):pass
 return record(d,name,'On-chain Governor state only','BNB proposal (title not loaded)',STATES[int(raw,16)],
  scope='To load the title and actions, paste the proposal creation transaction from BscScan.',details={'Proposal ID':d['key'],'Governor':GOV},rows=[])

B58='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
def b58(b):
 n=int.from_bytes(b,'big');o=''
 while n:n,r=divmod(n,58);o=B58[r]+o
 return '1'*(len(b)-len(b.lstrip(b'\0')))+o
def decode_sol(raw):
 i=0
 def rd(n):
  nonlocal i
  need(0<=n<=16000 and i+n<=len(raw),'Malformed SPL Governance proposal account.')
  v=raw[i:i+n];i+=n;return v
 def num(n):return int.from_bytes(rd(n),'little')
 def st():return rd(num(4)).decode('utf-8','strict')
 def opt(n):
  q=num(1);need(q in (0,1));return num(n) if q else None
 need(num(1)==14,'Only the SPL Governance ProposalV2 layout is supported.')
 gov=b58(rd(32)); mint=b58(rd(32)); state=num(1);need(state<10)
 rd(34)
 mode=num(1);need(mode in (0,1))
 if mode:rd(4)
 count=num(4);need(0<count<=32); rows=[]
 for _ in range(count):
  label=st(); votes=num(8); result=num(1); enacted=num(2); scheduled=num(2);rd(2)
  need(result<=2 and enacted<=scheduled)
  rows.append({'choice':label,'vote_weight_raw':str(votes),'transactions_recorded':scheduled,'transactions_executed':enacted})
 deny=opt(8);rd(1);opt(8);opt(8);rd(8)
 for _ in range(6):opt(8)
 rd(1);opt(8);opt(4)
 q=num(1); need(q in (0,1))
 if q:
  v=num(1);need(v<=2)
  if v<2:rd(1)
 rd(64);name=st(); desc=st();rd(8)
 need(name and len(name)<512)
 return dict(governance=gov,mint=mint,state=['Draft','Signing off','Voting','Succeeded','Executing','Completed','Canceled','Defeated','Executing with errors','Vetoed'][state],name=name,description=desc,rows=rows,deny=str(deny) if deny is not None else None)
def solana(d):
 api='https://api.mainnet-beta.solana.com'
 owner='GovMaiHfpVPw8BAM1mbdzgmSZYDw2tdP32J2fapoQoYs'
 def account(key):
  r=rpc(api,'getAccountInfo',[key,{'encoding':'base64','commitment':'finalized'}])
  o=r.get('value');need(o and o.get('owner')==owner and o['data'][1]=='base64','The proposal source is not the supported SPL Governance program.')
  return base64.b64decode(o['data'][0],validate=True),r['context']['slot']
 raw,slot=account(d['key']); p=decode_sol(raw)
 g,_=account(p['governance']);need(len(g)>=33 and b58(g[1:33])==d['realm'],'The proposal is not bound to the linked DAO account.')
 return record(d,'Solana','Finalized SPL Governance account',p['name'],p['state'],p['description'],scope='The account reports proposal and transaction counts. Individual execution effects were not verified.',details={'RPC slot':slot,'Governance':p['governance'],'Program':owner,'Governing token mint':p['mint'],'Deny vote weight (raw)':p['deny']},rows=p['rows'])
def inspect(raw):
 d=detect(raw);k=d['kind']
 if k=='evm':return evm(d,d['host'],d['key'])
 return {'snapshot':snapshot,'cosmos':cosmos,'gno':gno,'bnb':bnb,'solana':solana}[k](d)

