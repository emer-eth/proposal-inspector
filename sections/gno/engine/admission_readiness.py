
"""Single-observation GovDAO admission/gate review. Read-only."""
import json,sys
import submission_access as access
from admission_preflight import candidate_address,verified_baseline
from api_v1 import Unknown,need

MAX_ID=999_999_999
def permit(address,entries):
 return not entries or address in entries

def compare(candidate, members, current, proposed=None):
 c=set(current)
 p=None if proposed is None else set(proposed)
 m=set(members)
 admitted=candidate in m
 result={
  'already_t1':admitted,
  'covered_now':permit(candidate,c),
  'minimum_from_current':[] if permit(candidate,c) else [candidate],
  'compare':None,
 }
 if p is None:return result
 listed_removed=sorted(c-p)
 listed_added=sorted(p-c)
 blocked=[a for a in sorted(m|c|{candidate}) if permit(a,c) and not permit(a,p)]
 new=permit(candidate,p)
 result['compare']={
  'candidate_would_pass':new,
  'other_list_additions':[a for a in listed_added if a!=candidate],
  'listed_removals':listed_removed,
  'would_lose_access':blocked,
  'opens_gate_to_everyone':bool(c) and not p,
  'restricts_open_gate':not c and bool(p),
  'also_add_candidate':not new,
 }
 return result

def load(candidate, proposal=None):
 try:
  candidate=candidate_address(candidate)
  need(proposal is None or type(proposal) is int and 1<=proposal<=MAX_ID,'Use one supported GovDAO proposal ID.')
  d=access.inspect(proposal)
  need(d.get('status')==('observed' if proposal is None else 'scenario'),
       'No fresh supported '+('gate observation' if proposal is None else 'pending allowlist replacement')+' could be verified.')
  if proposal is not None:
   need(d.get('proposal_id')==proposal,'The proposal ID did not match.')
  current_data={k:v for k,v in d.items() if k not in ('proposal_id','projected','added','removed')}
  current_data['status']='observed'
  members, current=verified_baseline(current_data)
  future=None
  if proposal is not None:
   future=access.norm_addresses(d['projected']['allowlist'])
   need(d['projected']==access.coverage(members,future) and d['added']==sorted(set(future)-set(current)) and d['removed']==sorted(set(current)-set(future)),
        'The recorded action and computed address changes disagree.')
   need('https://gno.land/r/gov/dao:'+str(proposal) in {v['url'] for v in d['sources']},
        'The pending action is missing its source.')
  out=compare(candidate,members,current,future)
  if out['compare'] is not None:out['compare']['proposal_id']=proposal
  return dict(out,subject=candidate,status='verified',chain='gnoland-1',
              snapshot_height=d['snapshot_height'],state_window=d['state_window'],
              checked_at=d['checked_at'],sources=d['sources'])
 except Unknown as e:return {'status':'unknown','reason':str(e)}
 except (ValueError,OSError,TypeError,KeyError,AttributeError,IndexError):
  return {'status':'unknown','reason':'Could not verify matching roster and submission-gate evidence.'}
if __name__=='__main__':
 p=json.load(sys.stdin)
 print(json.dumps(load(p['candidate'],p.get('proposal')),allow_nan=False))

