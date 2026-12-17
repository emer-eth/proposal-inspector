'use strict';
const get = (id) => document.getElementById(id);
const form = get('inspect-form');
const input = get('proposal-url');
const report = get('report');
const notice = get('notice');
const submit = get('submit');
let serial = 0, active;

const integer = (n) => Number.isSafeInteger(n) && n >= 0;
const nonempty = (s) => typeof s === 'string' && s.trim().length > 0;
const amount = (n) => new Intl.NumberFormat('en-US').format(n);
function percentageHundredths(part, total) {
  const n = 10000n * BigInt(part);
  const d = BigInt(total);
  let q = n / d;
  const remainder = n % d;
  if (2n * remainder > d || (2n * remainder === d && q % 2n === 1n)) q += 1n;
  return Number(q);
}
const percent = (part, total) =>
  (percentageHundredths(part, total) / 100).toLocaleString('en-US', {maximumFractionDigits: 2}) + '%';

function utcMillis(s) {
  if (typeof s !== 'string') return NaN;
  const m = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(?:Z|\+00:00)$/.exec(s);
  if (!m) return NaN;
  const timestamp = Date.parse(m[1] + '.' + (m[2] ?? '').padEnd(3, '0').slice(0, 3) + 'Z');
  return Number.isFinite(timestamp) && new Date(timestamp).toISOString().slice(0,19) === m[1]
    ? timestamp : NaN;
}
function currentEvidence(data, requestedHeight, now) {
  if (data.chain_id !== 'gnoland-1') return false;
  const checkedAt = utcMillis(data.checked_at);
  const snapshotAt = utcMillis(data.snapshot_time);
  if (!Number.isFinite(checkedAt) || !Number.isFinite(snapshotAt) ||
      checkedAt < now - 90000 || checkedAt > now + 2000 || snapshotAt > checkedAt + 2000) return false;
  const window = data.state_window;
  if (!Array.isArray(window) || window.length !== 2 || !window.every(h => integer(h) && h > 0) ||
      window[0] > window[1] || window[1] - window[0] > 120) return false;
  if (requestedHeight === null) return data.snapshot_kind === 'near-live' &&
    data.snapshot_height === window[0] && snapshotAt >= now - 300000;
  return integer(requestedHeight) && requestedHeight > 0 &&
    data.snapshot_kind === 'pinned-comparison' && data.snapshot_height === requestedHeight;
}

function proposalFromLink(value) {
  const match = /^https:\/\/gno\.land\/r\/gov\/dao:([1-9]\d{0,8})$/.exec(value.trim());
  return match ? Number(match[1]) : null;
}
function node(tag, text = '', className = '') {
  const item = document.createElement(tag);
  item.textContent = text;
  if (className) item.className = className;
  return item;
}
function directSources(list) {
  if (!Array.isArray(list)) return [];
  const result = [];
  for (const item of list.slice(0, 20)) {
    if (!nonempty(item?.label) || !nonempty(item.url)) continue;
    try {
      const url = new URL(item.url);
      if (url.protocol === 'https:' && !url.username && !url.password && !url.port &&
          ['gno.land', 'rpc.gno.land'].includes(url.hostname)) {
        result.push({label:item.label.slice(0, 140), url:url.href});
      }
    } catch { /* Discard malformed evidence URLs. */ }
  }
  return result;
}
const groupInput = get('group');
const thresholdInput = get('threshold');
const signerInput = get('signers');
const groupNames = {
  affected:'Validators in this proposal',
  'govdao-20':'Validators added by #20',
  custom:'Your chosen validators'
};
function validSigner(s) {
  // Gno consensus addresses encode 20 bytes with a bech32 checksum.
  if (typeof s !== 'string' || !/^g1[02-9ac-hj-np-z]{38}$/.test(s)) return false;
  const alphabet = 'qpzry9x8gf2tvdw0s3jn54khce6mua7l';
  const generator = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3];
  let check = 1;
  for (const word of [3, 0, 7, ...Array.from(s.slice(2), c => alphabet.indexOf(c))]) {
    const top = check >>> 25;
    check = ((check & 0x1ffffff) << 5) ^ word;
    for (let i=0; i<5; i++) if ((top >>> i) & 1) check ^= generator[i];
  }
  return check === 1;
}
const sameList = (a, b) => Array.isArray(a) && a.length === b.length && a.every((v,i) => v === b[i]);
const typedSigners = () => signerInput.value.trim().split(/[\s,]+/).filter(Boolean);
function thresholdFraction(text) {
  if (typeof text !== 'string') return null;
  const fraction = /^([1-9]\d{0,8})\/([1-9]\d{0,8})$/.exec(text);
  const percentage = /^(0|[1-9]\d{0,2})(?:\.(\d{1,6}))?%$/.exec(text);
  let n, d;
  if (fraction) {
    n = BigInt(fraction[1]); d = BigInt(fraction[2]);
  } else if (percentage) {
    const digits = percentage[2] || '';
    n = BigInt(percentage[1] + digits); d = 100n * (10n ** BigInt(digits.length));
  } else return null;
  if (n <= 0n || n > d) return null;
  let a = n, b = d;
  while (b) [a,b] = [b,a%b];
  return String(n/a) + '/' + String(d/a);
}
function expectedDecision(data, threshold) {
  if (data.effect === 'already-reflected') return 'no_change';
  const [n,d] = threshold.split('/').map(BigInt);
  const hit = (part,total) => BigInt(part) * d >= BigInt(total) * n;
  const then = hit(data.target_before, data.aggregate_before);
  const now = hit(data.target_after, data.aggregate_after);
  return then ? (now ? 'already_above' : 'crosses_down') : (now ? 'crosses_up' : 'stays_below');
}
function verifiedRule(data, request) {
  const rule = data.rule;
  if (data.schema_version !== '1.0' || !rule || rule.owner !== 'voter' ||
      rule.comparison !== 'at_or_above' || rule.group !== request.group ||
      !Object.hasOwn(groupNames, request.group) || rule.threshold !== request.threshold ||
      !request.threshold || thresholdFraction(request.threshold) !== request.threshold ||
      !Array.isArray(data.cohort) || !data.cohort.length || data.cohort.length > 32 ||
      data.decision !== expectedDecision(data, request.threshold)) return false;
  const rows = new Map(data.selected.map(x => [x.signer,x]));
  const addresses = [];
  let before = 0n, after = 0n;
  for (const row of data.cohort) {
    if (!validSigner(row?.signer) || !integer(row.power_before) || !integer(row.power_after) ||
        row.power !== row.power_before || (row.power_before === 0 && rule.group !== 'affected') ||
        addresses.includes(row.signer)) return false;
    const changed = rows.get(row.signer);
    if (changed) {
      if (row.power_before !== changed.power_before || row.power_after !== changed.power_after ||
          row.operator !== changed.operator) return false;
    } else if (row.power_before !== row.power_after) return false;
    before += BigInt(row.power_before);
    after += BigInt(row.power_after);
    addresses.push(row.signer);
  }
  addresses.sort();
  if (before !== BigInt(data.target_before) || after !== BigInt(data.target_after) ||
      !sameList(rule.signers, addresses)) return false;
  if (rule.group === 'govdao-20') return data.cohort_proposal_id === 20 && addresses.length === 10;
  if (data.cohort_proposal_id !== null) return false;
  if (rule.group === 'custom') return addresses.length <= 20 && sameList(request.signers,addresses);
  return sameList([...rows.keys()].sort(),addresses);
}
function ruleText(data, thresholdText) {
  const states = {
    crosses_up:'The group would reach or exceed your threshold.',
    crosses_down:'The group would drop below your threshold.',
    already_above:'The group would stay at or above your threshold.',
    stays_below:'The group would stay below your threshold.',
    no_change:'Already reflected. No additional change.'
  };
  const {target_before:a, target_after:b, aggregate_before:c, aggregate_after:d} = data;
  const proof = data.effect === 'already-reflected'
    ? 'Observed share: ' + percent(a,c) + ' (' + a + '/' + c + ').'
    : percent(a,c) + ' (' + a + '/' + c + ') → ' + percent(b,d) + ' (' + b + '/' + d + ').';
  const why = a === b && c !== d ? 'The group would keep ' + String(a) + ' voting power, while the total would ' + (c > d ? 'fall' : 'rise') + ' from ' + String(c) + ' to ' + String(d) + '. ' : '';
  get('decision-kicker').textContent = 'YOUR RULE · ' + groupNames[data.rule.group] + ' · ≥ ' + thresholdText;
  get('decision-title').textContent = states[data.decision];
  get('decision-detail').textContent = why + proof + ' This is your comparison, not a protocol rule or voting advice.';
}

function signerKind(before, after) {
  if (before === after) return 'unchanged';
  if (before === 0) return 'add';
  if (after === 0) return 'remove';
  return 'update';
}
function evidenceState(data, id, request, requestedHeight = null, now = Date.now()) {
  if (!data || data.proposal_id !== id || data.status !== 'scenario' ||
      data.stale || data.freshness === 'stale' || data.mode !== 'recorded hypothetical' ||
      data.verified_in_gno !== true || data.action_trust !== 'stored-action' ||
      !currentEvidence(data, requestedHeight, now) ||
      !['changed', 'already-reflected'].includes(data.effect) ||
      !['active', 'accepted'].includes(data.lifecycle) ||
      (data.lifecycle === 'accepted' && data.effect !== 'already-reflected') ||
      ![null, 20].includes(data.cohort_proposal_id) ||
      !integer(data.snapshot_height) || !data.snapshot_height ||
      !nonempty(data.title) ||
      ![data.aggregate_before, data.aggregate_after, data.target_before, data.target_after,
        data.validator_count_before, data.validator_count_after].every(integer) ||
      !data.aggregate_before || !data.aggregate_after ||
      !data.validator_count_before || !data.validator_count_after ||
      data.target_before > data.aggregate_before || data.target_after > data.aggregate_after ||
      !Array.isArray(data.selected) || !data.selected.length || data.selected.length > 32 ||
      !data.selected.every(s => validSigner(s?.operator) && validSigner(s?.signer) &&
                               integer(s.power_before) && integer(s.power_after) &&
                               s.kind === signerKind(s.power_before, s.power_after))) return null;
  if (data.percent_before !== percentageHundredths(data.target_before, data.aggregate_before) / 100 ||
      data.percent_after !== percentageHundredths(data.target_after, data.aggregate_after) / 100) return null;
  const names = new Set();
  let activeDelta = 0, targetedBefore = 0n, targetedAfter = 0n, anyChange = false;
  for (const item of data.selected) {
    if (names.has(item.signer)) return null;
    names.add(item.signer);
    activeDelta += Number(item.power_after > 0) - Number(item.power_before > 0);
    targetedBefore += BigInt(item.power_before);
    targetedAfter += BigInt(item.power_after);
    anyChange ||= item.kind !== 'unchanged';
  }
  if (data.validator_count_after - data.validator_count_before !== activeDelta ||
      BigInt(data.aggregate_after) - BigInt(data.aggregate_before) !== targetedAfter - targetedBefore ||
      anyChange !== (data.effect === 'changed')) return null;
  if (request.group === 'affected' &&
      (BigInt(data.target_before) !== targetedBefore || BigInt(data.target_after) !== targetedAfter)) return null;
  if (!anyChange && data.target_before !== data.target_after) return null;
  if (!verifiedRule(data,request)) return null;
  const sources = directSources(data.sources);
  if (!sources.some(s => s.url === 'https://rpc.gno.land/block?height=' + data.snapshot_height) ||
      !sources.some(s => s.url === 'https://rpc.gno.land/validators?height=' + data.snapshot_height) ||
      (request.group === 'govdao-20' &&
       !sources.some(s => s.url === 'https://rpc.gno.land/block_results?height=1742450'))) return null;
  if (!sources.some(s => s.url === 'https://gno.land/r/gov/dao:' + id) ||
      !sources.some(s => {
        const url = new URL(s.url);
        return url.hostname === 'rpc.gno.land' && url.pathname === '/validators' &&
               url.searchParams.get('height') === String(data.snapshot_height);
      }) ||
      (data.cohort_proposal_id === 20 && !sources.some(s => s.url === 'https://gno.land/r/gov/dao:20'))) return null;
  return { ...data, sources };
}
function clearReport() {
  report.hidden = true;
  for (const id of ['decision-title','decision-kicker','decision-detail','report-kicker', 'report-title', 'report-height', 'report-summary', 'report-limit'])
    get(id).textContent = '';
  get('report-data').replaceChildren();
  get('source-list').replaceChildren();
}
function setNotice(kicker, title, message) {
  clearReport();
  notice.hidden = false;
  get('notice-kicker').textContent = kicker;
  get('notice-title').textContent = title;
  get('notice-body').textContent = message;
  if (kicker !== 'INPUT') notice.scrollIntoView?.({block:'nearest'});
}
function metric(label, value) {
  const row = node('div', '', 'metric');
  row.append(node('dt', label), node('dd', value));
  return row;
}
function scoreCard(name, count, all, targeted, group, caption) {
  const card = node('section', '', 'result');
  const dl = node('dl');
  const powerLabel = group === 'govdao-20' ? '#20 group power' : group === 'custom' ? 'Your group’s power' : 'Affected signers’ power';
  const shareLabel = group === 'govdao-20' ? '#20 group share' : group === 'custom' ? 'Your group’s share' : 'Affected signers’ share';
  dl.append(metric('Active validators', amount(count)), metric('Total voting power', amount(all)),
            metric(powerLabel, amount(targeted)), metric(shareLabel, percent(targeted, all)));
  card.append(node('h3', name), dl, node('p', caption, 'caveat'));
  return card;
}
function sourceLink({label, url}) {
  const item = node('li');
  const link = node('a', label);
  link.href = url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  item.append(link);
  return item;
}
function render(data, thresholdText) {
  ruleText(data,thresholdText);
  const {
    title, proposal_id: id, snapshot_height: height, snapshot_time: time,
    aggregate_before: before, aggregate_after: after, target_before: targetBefore,
    target_after: targetAfter,
    validator_count_before: countBefore, validator_count_after: countAfter,
    effect, lifecycle, cohort_proposal_id: cohortId, selected, sources
  } = data;
  const reflected = effect === 'already-reflected';
  const phase = lifecycle === 'accepted' ? 'Accepted' : 'Active proposal';
  get('report-kicker').textContent = 'GovDAO #' + id + ' · ' + phase +
    (reflected ? ' · Already reflected in this snapshot' : ' · Hypothetical comparison');
  get('report-title').textContent = title;
  get('report-height').textContent = 'Block ' + amount(height);
  get('report-summary').textContent = 'Pinned snapshot: ' + new Date(utcMillis(time)).toISOString().replace('T',' ').slice(0,19) +
    (reflected
      ? ' UTC. The requested state matches this snapshot. This doesn’t show whether or when the proposal executed.'
      : ' UTC. The model applies the decoded action to this snapshot. It does not show actual execution or predict a future block.');
  get('report-summary').hidden = false;
  const output = get('report-data');
  const baseline = scoreCard('Observed baseline', countBefore, before, targetBefore, data.rule.group,
    'Read from the public validator set at the pinned block.');
  if (reflected) {
    baseline.className += ' detail';
    output.replaceChildren(baseline);
  } else {
    const scenario = scoreCard('Hypothetical result', countAfter, after, targetAfter, data.rule.group,
      'Projected from the decoded proposal action and checked in Gno.');
    output.replaceChildren(baseline, scenario);
  }
  const detail = node('section', '', 'result detail');
  const names = node('ul', '', 'signers');
  const verbs = {add:'Add', remove:'Remove', update:'Update', unchanged:'No additional change'};
  for (const signer of selected) {
    const item = node('li');
    const power = reflected ? amount(signer.power_before) : amount(signer.power_before) + ' → ' + amount(signer.power_after);
    item.append(node('span', verbs[signer.kind] + ' · ' + power + ' voting power', 'signer-power'),
                node('span', 'Operator: ' + signer.operator),
                node('span', 'Signing address: ' + signer.signer));
    names.append(item);
  }
  detail.append(node('h3', 'Signers targeted by this action'), names);
  output.append(detail);
  if (data.rule.group !== 'affected') {
    const context = node('details', '', 'result detail');
    context.append(node('summary', 'Check group members (' + data.cohort.length + ')'));
    const members = node('ul', '', 'signers');
    for (const item of data.cohort) {
      const row = node('li');
      const power = amount(item.power_before) +
        (reflected ? '' : ' → ' + amount(item.power_after)) + ' voting power';
      row.append(node('span', item.signer), node('span', power, 'signer-power'));
      members.append(row);
    }
    context.append(members);
    if (cohortId === 20) context.append(node('p', 'The author of #20 aimed to keep this group below one-third. Your chosen threshold is separate from that historical target.', 'caveat'));
    output.append(context);
  }
  get('source-list').replaceChildren(...sources.map(sourceLink));
  const currentRead = Array.isArray(data.state_window) && data.state_window.length === 2 &&
    data.state_window.every(n => integer(n) && n > 0) && data.state_window[0] <= data.state_window[1]
    ? ' Current contract reads were bracketed by blocks ' + amount(data.state_window[0]) + '–' + amount(data.state_window[1]) + '.'
    : '';
  get('report-limit').textContent = 'Not a guarantee of transaction success or network liveness.' + currentRead;
  get('report-limit').hidden = false;
  notice.hidden = true;
  report.hidden = false;
  report.scrollIntoView?.({block:'start'});
}
function invalidate() {
  serial += 1;
  active?.abort();
  clearReport();
  notice.hidden = true;
  input.removeAttribute('aria-invalid');
  thresholdInput.removeAttribute('aria-invalid');
  signerInput.removeAttribute('aria-invalid');
  submit.disabled = false;
  form.removeAttribute('aria-busy');
}
async function inspect() {
  invalidate();
  const id = proposalFromLink(input.value);
  if (id === null) {
    input.setAttribute('aria-invalid', 'true');
    setNotice('INPUT', 'Use an official proposal link', 'For example, https://gno.land/r/gov/dao:10. No lookup was made.');
    input.focus();
    return;
  }
  const group = groupInput.value;
  const thresholdText = thresholdInput.value.trim();
  const threshold = thresholdFraction(thresholdText);
  if (!threshold) {
    thresholdInput.setAttribute('aria-invalid', 'true');
    setNotice('INPUT','Check your threshold','Enter a positive fraction or percentage, up to 100%. For example, 1/3 or 40%.');
    thresholdInput.focus();
    return;
  }
  const signers = group === 'custom' ? typedSigners().sort() : [];
  if (group === 'custom' && (signers.length < 1 || signers.length > 20 ||
      !signers.every(validSigner) || new Set(signers).size !== signers.length)) {
    signerInput.setAttribute('aria-invalid','true');
    setNotice('INPUT','Check your signing addresses','Use 1–20 unique mainnet signing addresses from the list. Do not use operator addresses.');
    signerInput.focus();
    return;
  }
  if (!Object.hasOwn(groupNames,group)) {
    setNotice('INPUT','Choose a group','Select a supported validator group.');
    return;
  }
  const request = {group, threshold, signers};
  const query = new URLSearchParams({proposal:String(id), group, threshold});
  for (const signer of signers) query.append('signer', signer);
  const ticket = serial;
  const controller = new AbortController();
  active = controller;
  submit.disabled = true;
  form.setAttribute('aria-busy', 'true');
  const timeout = setTimeout(() => controller.abort(), 76000);
  setNotice('CHECKING EVIDENCE', 'Reading proposal #' + id, 'Waiting for the proposal’s action and the pinned validator set.');
  const slower = setTimeout(() => {
    if (ticket === serial) get('notice-body').textContent =
      'Still checking public Gno.land records. The inspector will leave the result blank if the sources cannot be matched.';
  }, 11000);
  try {
    const response = await fetch('/v1/inspect?' + query, {
      signal: controller.signal, cache: 'no-store', redirect: 'error', headers:{Accept:'application/json'}
    });
    let data;
    try { data = await response.json(); } catch { data = null; }
    if (ticket !== serial) return;
    const evidence = response.ok && evidenceState(data, id, request);
    if (evidence) render(evidence,thresholdText);
    else if (data?.status === 'unsupported' && data.proposal_id === id) {
      setNotice('NO VERIFIED RESULT', 'This action is not supported', 'Only validator changes with sufficient evidence can be inspected here. No impact numbers are shown.');
    } else {
      let why = 'The source may be missing, stale, or incomplete.';
      const reason = data?.proposal_id === id && typeof data.reason === 'string' ? data.reason : '';
      if (/Effective and consensus|Consensus changed|validator set has changed/i.test(reason))
        why = 'The chain sources did not agree on the validator set.';
      else if (/stale|freshness window/i.test(reason))
        why = 'The chain sources were not fresh enough to compare.';
      else if (/reapplication is not a pending proposal/i.test(reason))
        why = 'This proposal is no longer pending, and its requested state could not be confirmed in this snapshot.';
      else if (/custom|signing address|unknown signer|not active|signer is not|membership/i.test(reason))
        why = 'We could not confirm all selected signing addresses in the current validator set. Refresh the list and try again.';
      else if (/timed out|unavailable|timeout/i.test(reason))
        why = 'Some evidence was unavailable. Try the check again.';
      else if (/unsupported-case|prototype supports/i.test(reason))
        why = 'Impact checks aren’t available for this proposal type.';
      setNotice('NO VERIFIED RESULT', 'Can’t verify this rule', why + ' No impact numbers are shown.');
    }
  } catch {
    if (ticket === serial) setNotice('NO VERIFIED RESULT', 'The inspector is unavailable',
      'The evidence could not be retrieved. No impact numbers are shown.');
  } finally {
    clearTimeout(timeout);
    clearTimeout(slower);
    if (ticket === serial) {
      submit.disabled = false;
      form.removeAttribute('aria-busy');
      active = undefined;
    }
  }
}

form.addEventListener('submit', (e) => { e.preventDefault(); inspect(); });
input.addEventListener('input', invalidate);
get('example').addEventListener('click', () => {
  input.value = 'https://gno.land/r/gov/dao:10';
  inspect();
});
let catalogRun = 0;
let catalogFetch;
let boxes = [];
function syncChoices() {
  const selected = typedSigners();
  get('signer-count').textContent = ' · ' + selected.length + ' selected';
  for (const box of boxes) {
    box.checked = selected.includes(box.value);
    box.disabled = !box.checked && selected.length >= 20;
  }
}
function validCatalog(data, now = Date.now()) {
  if (!data || data.status !== 'available' || data.schema_version !== '1.0' ||
      data.chain_id !== 'gnoland-1' || !integer(data.snapshot_height) || !data.snapshot_height ||
      data.stale || data.freshness === 'stale' || !Array.isArray(data.validators) ||
      data.validators.length < 1 || data.validators.length > 128 ||
      !data.validators.every(r => validSigner(r?.signer) && integer(r.power) && r.power > 0) ||
      new Set(data.validators.map(r => r.signer)).size !== data.validators.length) return false;
  const t = utcMillis(data.checked_at), s = utcMillis(data.snapshot_time);
  return t >= now - 90000 && t <= now + 2000 && s >= now - 300000 && s <= t + 2000 &&
    directSources(data.sources).some(x => x.url === 'https://rpc.gno.land/validators?height=' + data.snapshot_height);
}
async function loadCatalog() {
  if (groupInput.value !== 'custom') return;
  const id = ++catalogRun;
  catalogFetch?.abort();
  const controller = new AbortController();
  catalogFetch = controller;
  const timeout = setTimeout(() => controller.abort(), 44000);
  const list = get('validator-list');
  const status = get('validator-status');
  list.hidden = true;
  list.replaceChildren();
  boxes = [];
  syncChoices();
  status.textContent = 'Loading the mainnet signer list…';
  try {
    const response = await fetch('/v1/validators', {
      signal:controller.signal, cache:'no-store', redirect:'error', headers:{Accept:'application/json'}
    });
    const data = await response.json();
    if (id !== catalogRun || groupInput.value !== 'custom') return;
    if (!response.ok || !validCatalog(data)) throw Error('unavailable');
    for (const row of data.validators) {
      const box = node('input');
      box.type = 'checkbox';
      box.value = row.signer;
      box.addEventListener('change', () => {
        invalidate();
        const values = typedSigners().filter(s => s !== row.signer);
        if (box.checked) values.push(row.signer);
        signerInput.value = values.join('\n');
        syncChoices();
      });
      boxes.push(box);
      const label = node('label');
      label.append(box, node('span', row.signer), node('small',amount(row.power) + ' power'));
      list.append(label);
    }
    syncChoices();
    status.textContent = 'Mainnet signing addresses at block ' + amount(data.snapshot_height);
    list.hidden = false;
  } catch {
    if (id === catalogRun && groupInput.value === 'custom')
      status.textContent = 'List unavailable. Refresh or paste addresses below to check them.';
  } finally { clearTimeout(timeout); }
}
function groupChanged() {
  invalidate();
  catalogRun += 1;
  catalogFetch?.abort();
  const custom = groupInput.value === 'custom';
  get('custom-group').hidden = !custom;
  get('group-help').textContent = {
    affected:'Signing addresses that the proposal would change or confirm.',
    'govdao-20':'The ten signing addresses added by proposal #20.',
    custom:'Select active signing addresses or paste your own list.'
  }[groupInput.value] || '';
  if (custom) return loadCatalog();
}
groupInput.addEventListener('change', groupChanged);
thresholdInput.addEventListener('input', invalidate);
signerInput.addEventListener('input', () => { invalidate(); syncChoices(); });
get('reload').addEventListener('click', loadCatalog);

// Separate tool: read the current T1 roster/MsgRun gate, optionally compare a proposal.
(() => {
  const form = get('access-form');
  const input = get('access-proposal');
  const submit = get('access-submit');
  const notice = get('access-notice');
  const report = get('access-report');
  let run = 0, running;

  function freshAccess(data, now) {
    const checked = utcMillis(data.checked_at), block = utcMillis(data.snapshot_time);
    const window = data.state_window;
    return data.chain_id === 'gnoland-1' && integer(data.snapshot_height) && data.snapshot_height > 0 &&
      Array.isArray(window) && window.length === 2 && window[0] === data.snapshot_height && integer(window[1]) &&
      window[1] >= window[0] && window[1] - window[0] <= 120 &&
      checked >= now - 90000 && checked <= now + 2000 && block >= now - 300000 &&
      block <= now + 2000 && block <= checked + 2000;
  }
  function accessAddresses(rows) {
    // Require an unambiguous, sorted, duplicate-free list of checksummed addresses.
    return Array.isArray(rows) && rows.length <= 4096 && rows.every((address, i) =>
      validSigner(address) && (!i || rows[i - 1] < address));
  }
  const difference = (left, right) => {
    const set = new Set(right);
    return left.filter(address => !set.has(address));
  };
  function validSide(side, roster) {
    if (!side || !accessAddresses(side.allowlist) || !accessAddresses(side.missing_members) ||
        !accessAddresses(side.allowlist_outside_t1) || side.member_count !== roster.length) return false;
    const list = side.allowlist, open = list.length === 0;
    const missing = open ? [] : difference(roster, list);
    return side.mode === (open ? 'open' : 'allowlist') &&
      sameList(side.missing_members, missing) && side.covered_count === roster.length - missing.length &&
      sameList(side.allowlist_outside_t1, difference(list, roster));
  }
  function accessSources(data, id) {
    const sources = directSources(data.sources);
    const urls = new Set(sources.map(source => source.url));
    if (!urls.has('https://rpc.gno.land/block?height=' + data.snapshot_height) ||
        !urls.has('https://gno.land/r/gov/dao/memberstore/v0:members?filter=T1') ||
        !urls.has('https://gno.land/r/sys/params$source&file=run_submitters.gno') ||
        !urls.has('https://rpc.gno.land/abci_query?path=%22params%2Fvm%3Ap%3Arun_submitters%22&height=0') ||
        (id !== null && !urls.has('https://gno.land/r/gov/dao:' + id))) return null;
    return sources;
  }
  function verifiedAccess(data, id, now = Date.now()) {
    if (!data || data.schema_version !== '1.0' || !freshAccess(data, now) ||
        !accessAddresses(data.t1_members) || !validSide(data.current, data.t1_members)) return null;
    if (id === null) {
      if (data.status !== 'observed' || ['proposal_id','projected','added','removed'].some(k => Object.hasOwn(data,k))) return null;
    } else if (data.status !== 'scenario' || data.proposal_id !== id ||
               !validSide(data.projected, data.t1_members) ||
               !sameList(data.added, difference(data.projected.allowlist, data.current.allowlist)) ||
               !sameList(data.removed, difference(data.current.allowlist, data.projected.allowlist))) return null;
    return accessSources(data, id);
  }
  const buttonText = () => input.value.trim() ? 'Compare submission access' : 'Check submission access now';
  function setButton(disabled = false) {
    submit.disabled = disabled;
    const arrow = node('span','→');
    arrow.setAttribute('aria-hidden','true');
    submit.replaceChildren(buttonText() + ' ', arrow);
  }
  function resetReport() {
    report.hidden = true;
    for (const id of ['access-result-kicker','access-result-title','access-result-detail','access-result-height','access-time'])
      get(id).textContent = '';
    get('access-data').replaceChildren();
    get('access-sources').replaceChildren();
  }
  function showNotice(kicker,title,message) {
    resetReport();
    get('access-notice-kicker').textContent = kicker;
    get('access-notice-title').textContent = title;
    get('access-notice-body').textContent = message;
    notice.hidden = false;
  }
  function changed() {
    run += 1;
    running?.abort();
    resetReport();
    notice.hidden = true;
    input.removeAttribute('aria-invalid');
    setButton();
  }
  function addressesList(addresses) {
    const list = node('ul', '', 'signers');
    for (const address of addresses) list.append(node('li',address));
    return list;
  }
  function addressesDetails(label, addresses) {
    const details = node('details', '', 'access-addresses');
    details.append(node('summary', label + ' (' + amount(addresses.length) + ')'), addressesList(addresses));
    return details;
  }
  function accessSide(title, side) {
    const card = node('article','','result');
    const list = node('dl');
    for (const [label,value] of [
      ['MsgRun gate',side.mode === 'open' ? 'Open (empty list)' : 'Restricted to list'],
      ['T1 members meeting this gate',amount(side.covered_count) + ' / ' + amount(side.member_count)],
      ['T1 members outside this gate',amount(side.missing_members.length)],
      ['List entries outside T1',amount(side.allowlist_outside_t1.length)],
    ]) {
      const row = node('div','','metric');
      row.append(node('dt',label),node('dd',value));
      list.append(row);
    }
    card.append(node('h4',title),list);
    if (side.mode === 'open') card.append(node('p','An empty list means MsgRun does not restrict by address. Other checks can still apply.','caveat'));
    if (side.missing_members.length) card.append(addressesDetails('T1 addresses not on the list',side.missing_members));
    if (side.allowlist_outside_t1.length) card.append(addressesDetails('Listed addresses outside T1',side.allowlist_outside_t1));
    return card;
  }
  function renderAccess(data, sources, id) {
    notice.hidden = true;
    const current = accessSide('Current during this check',data.current), projected = id !== null;
    const ratio = side => amount(side.covered_count) + ' of ' + amount(side.member_count);
    const [start,end] = data.state_window;
    get('access-result-height').textContent = start === end
      ? 'Observed during block ' + amount(start)
      : 'Observed during blocks ' + amount(start) + '–' + amount(end);
    get('access-result-kicker').textContent = projected ? 'PROPOSAL #' + id + ' · WHAT-IF' : 'CURRENT MSGRUN GATE';
    get('access-result-title').textContent = projected
      ? 'T1 coverage: ' + ratio(data.current) + ' → ' + ratio(data.projected)
      : ratio(data.current) + ' T1 members meet this gate';
    get('access-result-detail').textContent = projected
      ? 'This assumes the proposal passes and is executed against the state observed during this check, with the T1 roster unchanged. It is not an execution receipt or a check of voting rights.'
      : 'This compares Tier 1 with the MsgRun gate during the mainnet window shown, not voting rights. Listed addresses outside T1 could hold another tier or meet other requirements.';
    if (projected) {
      const diff = node('div','','result access-diff wide-diff');
      diff.append(node('h4','Allowlist entries'));
      if (!data.added.length && !data.removed.length) diff.append(node('p','No list entries would change.','caveat'));
      else {
        if (data.added.length) diff.append(addressesDetails('Entries added',data.added));
        if (data.removed.length) diff.append(addressesDetails('Entries removed',data.removed));
        diff.append(node('p','These are changes to the list itself. If the gate switches between open and restricted, the access change is not the same as the list change.','caveat'));
      }
      get('access-data').replaceChildren(current, accessSide('If executed',data.projected), diff);
    } else get('access-data').replaceChildren(current);
    for (const source of sources) {
      const li = node('li'), a = node('a',source.label + ' ↗');
      a.href = source.url;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      li.append(a);
      get('access-sources').append(li);
    }
    get('access-time').textContent = 'Window start time: ' + new Date(utcMillis(data.snapshot_time)).toISOString() +
      ' · Checked: ' + new Date(utcMillis(data.checked_at)).toISOString();
    report.hidden = false;
  }
  async function checkAccess(event) {
    event?.preventDefault();
    changed();
    const raw = input.value.trim();
    const id = raw ? proposalFromLink(raw) : null;
    if (id === null && raw) {
      input.setAttribute('aria-invalid','true');
      showNotice('CHECK THE LINK','Use a GovDAO proposal link','Paste a link in the form https://gno.land/r/gov/dao:21, or leave the field blank to check current access.');
      input.focus();
      return;
    }
    const token = run;
    const controller = new AbortController();
    running = controller;
    const timeout = setTimeout(() => controller.abort(), 71000);
    setButton(true);
    showNotice('CHECKING MAINNET', id === null ? 'Reading the current gate…' : 'Checking the proposed gate…',
      'Checking the Tier 1 roster and the MsgRun list against recent mainnet evidence.');
    try {
      const response = await fetch('/v1/submission-access' + (id === null ? '' : '?proposal=' + id), {
        signal:controller.signal, cache:'no-store', redirect:'error', headers:{Accept:'application/json'}
      });
      const data = await response.json();
      if (token !== run) return;
      if (response.ok && data?.schema_version === '1.0' && id !== null && data.proposal_id === id && data.status === 'unsupported') {
        showNotice('NO VERIFIED RESULT','This proposal can’t be compared','Only a supported active proposal that changes the MsgRun allowlist can be compared. Clear the link to check current submission access instead.');
        return;
      }
      const sources = response.ok ? verifiedAccess(data,id) : null;
      if (!sources) throw Error('unavailable');
      renderAccess(data,sources,id);
    } catch {
      if (token === run) showNotice('NO VERIFIED RESULT','Submission access couldn’t be verified',
        'The required chain evidence was unavailable, stale, or inconsistent. No counts are shown. Try again shortly.');
    } finally {
      clearTimeout(timeout);
      if (token === run) { running = undefined; setButton(); }
    }
  }
  form.addEventListener('submit', checkAccess);
  input.addEventListener('input', changed);
  get('access-example').addEventListener('click', () => {
    input.value = 'https://gno.land/r/gov/dao:21';
    changed();
    input.focus();
  });

  // Independent admission what-if: reuse the v5 chain evidence and set checks.
  (() => {
    const input = get('preflight-candidate'), submit = get('preflight-submit');
    const notice = get('preflight-notice'), report = get('preflight-report');
    let run = 0, running;

    function verifyPreflight(data, candidate, now = Date.now()) {
      if (!data || data.schema_version !== '1.0' || data.status !== 'scenario' ||
          data.hypothesis !== 'admit_to_t1_keep_allowlist' || data.candidate !== candidate ||
          !validSigner(candidate) || !freshAccess(data, now) || !accessAddresses(data.t1_members) ||
          !validSide(data.current,data.t1_members)) return null;
      const already = data.t1_members.includes(candidate);
      const after = already ? data.t1_members : [...data.t1_members,candidate].sort();
      const covered = data.current.mode === 'open' || data.current.allowlist.includes(candidate);
      if (!validSide(data.projected, after) || !sameList(data.projected.allowlist, data.current.allowlist) ||
          data.candidate_covered !== covered ||
          data.candidate_gate !== (already ? 'already_t1' : covered ? 'would_pass' : 'would_be_blocked') ||
          ['proposal_id','added','removed'].some(key => Object.hasOwn(data,key))) return null;
      return accessSources(data,null);
    }
    function clearPreflight() {
      report.hidden = true;
      for (const id of ['preflight-result-kicker','preflight-result-title','preflight-window','preflight-detail','preflight-address','preflight-time'])
        get(id).textContent = '';
      get('preflight-data').replaceChildren();
      get('preflight-sources').replaceChildren();
    }
    function announce(kicker,title,detail) {
      clearPreflight();
      get('preflight-notice-kicker').textContent = kicker;
      get('preflight-notice-title').textContent = title;
      get('preflight-notice-body').textContent = detail;
      notice.hidden = false;
    }
    function preflightChanged() {
      run += 1;
      running?.abort();
      clearPreflight();
      notice.hidden = true;
      submit.disabled = false;
      input.removeAttribute('aria-invalid');
    }
    function admissionSide(title, side, member, covered) {
      const card = node('article','','result');
      const list = node('dl');
      for (const [label,value] of [
        ['Candidate on T1 roster', member ? 'Yes' : 'No'],
        ['Candidate meets MsgRun gate', covered ? 'Yes' : 'No'],
        ['T1 members meeting this gate', amount(side.covered_count) + ' / ' + amount(side.member_count)],
        ['MsgRun gate', side.mode === 'open' ? 'Open (empty list)' : 'Restricted to list']
      ]) {
        const row = node('div','','metric');
        row.append(node('dt',label),node('dd',value));
        list.append(row);
      }
      card.append(node('h5',title),list);
      return card;
    }
    function renderPreflight(data,sources) {
      notice.hidden = true;
      const already = data.candidate_gate === 'already_t1';
      const covered = data.candidate_covered;
      const [start,end] = data.state_window;
      get('preflight-result-kicker').textContent = already ? 'OBSERVED TIER 1 MEMBER' : 'WHAT-IF · MSGRUN ONLY';
      get('preflight-result-title').textContent = already ? 'This address is already on the T1 roster.' : covered
        ? 'This candidate would meet the MsgRun gate.'
        : 'Admission alone would leave a submission gap.';
      const gateWhy = data.current.mode === 'open' ? 'The gate is open because its list is empty.' : covered
        ? 'The address is already on the MsgRun allowlist.' : 'The address is not on the restricted MsgRun allowlist.';
      get('preflight-detail').textContent = gateWhy + (already
        ? ' There is no T1 admission change to model.'
        : ' This what-if adds the candidate to the T1 roster only. The gate itself stays unchanged.');
      get('preflight-address').textContent = data.candidate;
      get('preflight-window').textContent = start === end ? 'Observed during block ' + amount(start)
        : 'Observed during blocks ' + amount(start) + '–' + amount(end);
      const current = admissionSide('Current during this check',data.current,already,covered);
      if (already) get('preflight-data').replaceChildren(current);
      else get('preflight-data').replaceChildren(current,admissionSide('If admitted to T1',data.projected,true,covered));
      for (const source of sources) {
        const li = node('li'), a = node('a',source.label + ' ↗');
        a.href = source.url;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        li.append(a);
        get('preflight-sources').append(li);
      }
      get('preflight-time').textContent = 'Window start time: ' + new Date(utcMillis(data.snapshot_time)).toISOString() +
        ' · Checked: ' + new Date(utcMillis(data.checked_at)).toISOString();
      report.hidden = false;
    }
    async function checkPreflight(event) {
      event?.preventDefault();
      preflightChanged();
      const candidate = input.value.trim();
      if (!validSigner(candidate)) {
        input.setAttribute('aria-invalid','true');
        announce('CHECK THE ADDRESS','Enter a valid public Gno address','Use the full, lowercase address starting with g1.');
        input.focus();
        return;
      }
      const token = run, controller = new AbortController();
      running = controller;
      submit.disabled = true;
      const timeout = setTimeout(() => controller.abort(), 71000);
      announce('CHECKING MAINNET','Checking the candidate…','Reading the Tier 1 roster and current MsgRun gate.');
      try {
        const response = await fetch('/v1/admission-preflight?' + new URLSearchParams({candidate}), {
          signal:controller.signal, cache:'no-store', redirect:'error', headers:{Accept:'application/json'}
        });
        const data = await response.json();
        if (token !== run) return;
        const sources = response.ok ? verifyPreflight(data,candidate) : null;
        if (!sources) throw Error('unavailable');
        renderPreflight(data,sources);
      } catch {
        if (token === run) announce('NO VERIFIED RESULT','Admission preflight couldn’t be verified',
          'The required mainnet evidence was unavailable, stale, or inconsistent. No counts are shown. Try again shortly.');
      } finally {
        clearTimeout(timeout);
        if (token === run) { running = undefined; submit.disabled = false; }
      }
    }
    get('preflight-form').addEventListener('submit',checkPreflight);
    input.addEventListener('input',preflightChanged);
  })();
})();

{ const linked = new URLSearchParams(location.search).get('proposal'); if(linked && /^[1-9][0-9]{0,8}$/.test(linked)) document.getElementById('proposal-url').value='https://gno.land/r/gov/dao:'+linked; }

{ const linkedAccess = new URLSearchParams(location.search).get('access'); if(linkedAccess && /^[1-9][0-9]{0,8}$/.test(linkedAccess)) document.getElementById('access-proposal').value='https://gno.land/r/gov/dao:'+linkedAccess; }
