
import re
from urllib.parse import urlencode
from inspectors import get,evm_rpc,Refusal,need,full,HASH,ADDR
ARB='0x912ce59144191c1204e64559fe8253a0e49e6548'
TOPIC='0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'
ARB_SOURCE='https://arbitrum.gateway.tenderly.co'
def find_receipt(h):
 need(full(HASH,h),'Enter a canonical Arbitrum transaction hash.')
 h=h.lower()
 tx=evm_rpc(ARB_SOURCE,42161,'eth_getTransactionReceipt',[h])
 need(tx.get('transactionHash','').lower()==h and tx.get('status')=='0x1','Arbitrum did not return a matching successful receipt.')
 found=[]
 for r in tx.get('logs',[]):
  t=r.get('topics',[])
  if r.get('removed') or str(r.get('address','')).lower()!=ARB or len(t)!=3 or t[0]!=TOPIC:continue
  d=r.get('data'); n=r.get('logIndex')
  if not full(HASH,d) or not isinstance(n,str) or not re.fullmatch(r'0x[0-9a-fA-F]{1,8}',n):continue
  if any(not full(r'0x0{24}[0-9a-fA-F]{40}',s) for s in t[1:]):continue
  found.append(dict(log=int(n,16),token=ARB,baseUnits=str(int(d,16)),**{'from':'0x'+t[1][-40:].lower(),'to':'0x'+t[2][-40:].lower()}))
 return {'chain':42161,'transactionHash':h,'block':int(tx['blockNumber'],16),'logs':found}
def queue(safe):
 need(full(ADDR,safe),'Enter a public Arbitrum Safe address beginning with 0x.')
 safe=safe.lower()
 api='https://api.safe.global/queue/api/v1/multisig-transactions/queue'
 d=get(api+'?'+urlencode({'safes':safe+':42161','nonceOrder':'asc'}))
 count=d.get('count')
 need(isinstance(count,int) and not isinstance(count,bool) and count>=0 and isinstance(d.get('results'),list),'Safe did not return a readable queue. That does not mean the queue is empty.')
 out=[]
 for t in d['results'][:30]:
  chain=t.get('chainId'); who=str(t.get('safe','')).lower()
  need(str(chain)=='42161' and who==safe and full(HASH,t.get('safeTxHash')),'Safe returned a row that could not be tied to this account and chain.')
  out.append({k:t.get(k) for k in ('safeTxHash','to','value','data','operation','nonce')})
 need(count>=len(out) and not (count and not out),'Safe returned an incomplete queue response.')
 return {'safe':safe,'chain':42161,'count':count,'items':out}

