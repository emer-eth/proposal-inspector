
const address=/^0x[0-9a-f]{40}$/i, hash=/^0x[0-9a-f]{64}$/i, id=/^[a-z0-9][a-z0-9 ._:-]{0,79}$/i;
const token=/^(?:0x[0-9a-f]{40})$/i;
const ARB="0x912ce59144191c1204e64559fe8253a0e49e6548";
export function units(s) {
 if(typeof s!=='string'||!/^(?:0|[1-9]\d{0,23})(?:\.\d{1,18})?$/.test(s)) throw Error('Use an exact nonnegative decimal string, up to 18 decimals.');
 const [a,b='']=s.split('.');return BigInt(a)*10n**18n+BigInt(b.padEnd(18,'0'));
}
export function amount(n) {
 const a=n<0n?-n:n, whole=a/10n**18n, frac=(a%10n**18n).toString().padStart(18,'0').replace(/0+$/,'');
 return (n<0n?'-':'')+whole.toString()+(frac?'.'+frac:'');
}
export function detect(value) {
 if(typeof value!=='string'||value.length>600)return null;
 let u;try{u=new URL(value.trim());}catch{return null;}
 if(u.protocol!=='https:'||u.username||u.password||u.port)return null;
 if(u.hostname==='gno.land'&&/^\/r\/gov\/dao:[1-9][0-9]*\/?$/.test(u.pathname))return {chain:'Gno.land',kind:'proposal',url:u.origin+u.pathname};
 for(const [host,chain] of [['arbiscan.io','Arbitrum One'],['etherscan.io','Ethereum']]){
  if(u.hostname===host&&/^\/tx\/0x[0-9a-f]{64}\/?$/i.test(u.pathname))return {chain,kind:'transaction',url:u.origin+u.pathname};
 }
 return null;
}
export function review(A,L,stage) {
 if(!A||!L||A.version!==1||L.version!==1||A.chain!=='arbitrum-one'||L.chain!==A.chain||!address.test(A.treasury??'')||!Array.isArray(A.approvals)||!A.approvals.length||A.approvals.length>1000||!Array.isArray(L.entries)||L.entries.length>4000)throw Error('Use the supplied Arbitrum One v1 approval and receipt file formats.');
 if(!Number.isSafeInteger(stage)||stage<0||stage>4)throw Error('Invalid replay step.');
 const approved=new Map(), results=new Map(), missing=new Set(), unidentified=[];
 const treasury=A.treasury.toLowerCase();
 for(const a of A.approvals){
  if(!id.test(a?.id??'')||approved.has(a.id)||!token.test(a.token??'')||!(a.recipient===null||address.test(a.recipient??'')))throw Error('Invalid approval or duplicate approval ID.');
  if(a.token.toLowerCase()!==ARB)throw Error('This draft reviews the canonical ARB token only.');
  const value=units(a.amount); if(value<=0n)throw Error('Approval amount must be positive.');
  approved.set(a.id,{...a,expected:value});
  results.set(a.id,{paid:0n,refunded:0n,evidence:[],peak:0n});
 }
 const prior=new Map();
 for(const e of L.entries){
  if(!e||!(e.id===null||id.test(e.id??''))||!hash.test(e.tx??'')||!address.test(e.from??'')||!address.test(e.to??'')||!token.test(e.token??'')||!Number.isSafeInteger(e.log)||e.log<0||!Number.isSafeInteger(e.stage)||e.stage<1||e.stage>4)throw Error('Invalid receipt row.');
  const value=units(e.amount);if(value<=0n)throw Error('Receipt amount must be positive.');
  const x={id:e.id,tx:e.tx.toLowerCase(),log:e.log,stage:e.stage,from:e.from.toLowerCase(),to:e.to.toLowerCase(),token:e.token.toLowerCase(),amount:amount(value)};
  const key=x.tx+':'+x.log, normalized=JSON.stringify(x);
  if(prior.has(key)){if(prior.get(key)!==normalized)throw Error('Conflicting copies of the same receipt.');continue;}
  prior.set(key,normalized);
  if(e.stage>stage)continue;
  const a=approved.get(x.id);
  if(!a||!a.recipient){unidentified.push({tx:x.tx,log:x.log});continue;}
  const who=a.recipient.toLowerCase(), row=results.get(x.id);
  if(x.token!==a.token.toLowerCase()||!((x.from===treasury&&x.to===who)||(x.to===treasury&&x.from===who))){missing.add(x.id);continue;}
  const outgoing=x.from===treasury; if(outgoing)row.paid+=value;else row.refunded+=value;
  if(row.paid>row.peak)row.peak=row.paid;
  row.evidence.push({tx:x.tx,log:x.log});
 }
 return {unidentified,rows:[...approved.values()].map(a=>{
  const r=results.get(a.id), net=r.paid-r.refunded;
  const unknown=!a.recipient||missing.has(a.id)||L.historyThrough!==true||unidentified.length>0||net<0n;
  const status=unknown?'Can’t verify':net>a.expected?'Overpaid':net===a.expected?(r.peak>a.expected?'Reconciled':'Matched'):net===0n?'No payment in this history':'Partially paid';
  return {id:a.id,status,approved:amount(a.expected),paid:unknown?null:amount(r.paid),refunded:unknown?null:amount(r.refunded),remaining:unknown?null:amount(a.expected-net),evidence:unknown?[]:r.evidence};
 })};
}

