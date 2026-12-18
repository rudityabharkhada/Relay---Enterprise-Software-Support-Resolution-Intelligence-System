const $ = s => document.querySelector(s);
const esc = v => String(v ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const shapes={Execution:'M6 4v16 M6 7h5 M6 17h5 M12 4h8v6h-8z M12 14h8v6h-8z',Pipeline:'M3 4h4v5H3z M10 9h4v5h-4z M17 14h4v5h-4z M5 9v3h5 M12 14v3h5',Overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',Tickets:'M3 6h18v4a2 2 0 0 0 0 4v4H3v-4a2 2 0 0 0 0-4z',Escalations:'M12 3 2 21h20z M12 9v5 M12 17v.1',Knowledge:'M3 4q5-2 9 1 4-3 9-1v15q-5-2-9 1-4-3-9-1z M12 5v15',Metrics:'M3 19h18 M6 15v-5 M12 15V4 M18 15V8',Resolved:'m4 12 5 5L20 6'};
function icon(k){return '<svg aria-hidden="true" class="ico" viewBox="0 0 24 24"><path d="'+shapes[k]+'"/></svg>'}
let state, section='Overview', isDemo=false, authMode=null, activeId=null;
const names=['Overview','Tickets','Pipeline','Execution','Escalations','Knowledge','Metrics'];
const label={Execution:'Execution Flow',Pipeline:'Live Resolution Pipeline',Overview:'Overview',Tickets:'Ticket queue',Active:'Active tickets',Resolved:'Resolved tickets',Escalations:'Escalations',Knowledge:'Knowledge base',Metrics:'Observability'};
const subtitles={Execution:'Inspect the recorded workflow for a support ticket.',Pipeline:'Follow cases from active support through escalation, review, and resolution.',Overview:'A live view of your support workspace.',Tickets:'Track, investigate, and resolve customer requests.',Active:'All tickets currently open or under review.',Resolved:'Tickets with a recorded resolution.',Escalations:'Priority cases awaiting human review.',Knowledge:'Product guides and policies used in support responses.',Metrics:'Measured workflow performance and service targets.'};
async function api(path,body,method=body===undefined?'GET':'POST'){
 const r=await fetch(path,body===undefined?{method}:{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 if(r.status===204)return;
 const data=await r.json();
 if(r.status===401 && state){if($('#modal').open)$('#modal').close();login()}
 if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'Check the entered values and try again.');
 return data;
}
function notify(msg){$('#toast').textContent=msg;setTimeout(()=>$('#toast').textContent='',3500)}
function modal(html){$('#dialogBody').innerHTML=html;if(!$('#modal').open)$('#modal').showModal()}
function title(text){return '<div class="row"><h2>'+esc(text)+'</h2><button class="close" aria-label="Close" data-act="close">×</button></div>'}
function login(){
 workspaceVersion++;
 state=null;
 section='Overview';
 $('#nav').innerHTML='';
 $('#crumb').textContent='Sign in';
 $('#identity').textContent='Signed out';
 if(authMode==='auth0'){
  $('#view').innerHTML='<div class="panel"><h1>Sign in to Relay</h1><a class="btn primary" href="/auth/login">Sign in with Auth0</a></div>';
  return;
 }
 $('#view').innerHTML='<div class="panel"><h1>Sign in to Relay</h1><form id="login"><label for="role">Workspace role</label><select id="role"><option>operator</option><option>viewer</option></select>'+(!isDemo?'<label for="pass">Password</label><input id="pass" type="password" required autocomplete="current-password">':'')+'<div class="actions"><button class="btn primary">Enter workspace</button></div></form></div>';
}
let workspaceVersion=0;
let workspacePollPending=false;
async function refresh(){
 const version=++workspaceVersion;
 const next=await api('/api/workspace');
 if(version!==workspaceVersion)return;
 if(!state){
  const view=new URL(location.href).searchParams.get('view');
  if(view==='pipeline')section='Pipeline';
  if(view==='execution')section='Execution';
 }
 state=next;
 render();
}
const livePage = () => section==='Overview' || section==='Pipeline';
async function syncLiveWorkspace(){
 if(!state||!livePage()||document.hidden||workspacePollPending)return;
 const version=workspaceVersion;
 workspacePollPending=true;
 try{
  const next=await api('/api/workspace');
  if(version!==workspaceVersion||!livePage()||!state)return;
  const changed=JSON.stringify(next.tickets)!==JSON.stringify(state.tickets);
  state=next;
  if(changed)render();
  if(section==='Pipeline')$('#pipelineSync').textContent='Updated '+new Date().toLocaleTimeString();
 }catch(err){
  if(version===workspaceVersion && section==='Pipeline' && state)
   $('#pipelineSync').textContent='Refresh delayed · retrying automatically';
 }finally{
  workspacePollPending=false;
 }
}
window.setInterval(syncLiveWorkspace,5000);
window.addEventListener('focus',syncLiveWorkspace);
document.addEventListener('visibilitychange',syncLiveWorkspace);
const isOperator=()=>state.role==='operator';
const active=t=>t.ticket_status!=='Resolved';
const escalated=t=>t.escalation_flag && active(t);
const ticketGroups = {
 Tickets: {name:'Total tickets',icon:'Tickets',description:'All recorded cases',matches:()=>true},
 Active: {name:'Active tickets',icon:'Overview',description:'Open or under review',matches:active},
 Escalations: {name:'Escalations',icon:'Escalations',description:'Require human review',matches:escalated},
 Resolved: {name:'Resolved',icon:'Resolved',description:'Completed cases',matches:t=>!active(t)}
};
function cards(){
 const buttons=Object.entries(ticketGroups).map(([page,group])=>{
  const count=state.tickets.filter(group.matches).length;
  return `<button type="button" class="card" data-page="${page}">
   <span class="row">${group.name}<span class="tile">${icon(group.icon)}</span></span>
   <span class="value">${count}</span><small>${group.description}</small>
  </button>`;
 });
 return '<div class="cards">'+buttons.join('')+'</div>';
}
function ticketRows(items){return items.map(t=>'<button class="ticket" data-ticket="'+t.ticket_id+'"><div class="row"><strong>'+esc(t.subject)+'</strong><span class="pill '+esc(t.severity_level)+'">'+esc(t.severity_level)+'</span></div><div class="meta">RLY-'+String(t.ticket_id).padStart(4,'0')+' &nbsp;·&nbsp; '+esc(t.company_name)+' &nbsp;·&nbsp; '+esc(t.ticket_status)+'</div></button>').join('')||'<p class="empty">No matching tickets.</p>'}
function overview(){
 const open=state.tickets.filter(active), critical=open.filter(t=>t.severity_level==='Critical').length;
 const levels=['Critical','High','Medium','Low'],colors=['#c67a6d','#dea764','#dbcb7d','#8db498'];
 const accountCount=new Set(open.map(t=>t.customer_id)).size;
 const distribution=levels.map((k,i)=>({k,color:colors[i],n:state.tickets.filter(t=>t.severity_level===k).length}));
 return '<div class="hero"><div class="eyebrow">QUEUE HEALTH</div><h2>'+critical+' critical '+(critical===1?'case':'cases')+' open</h2><p>'+open.length+' active '+(open.length===1?'ticket':'tickets')+' across '+accountCount+' customer '+(accountCount===1?'account':'accounts')+'.</p><svg class="signal" viewBox="0 0 300 150" preserveAspectRatio="none" aria-hidden="true">'+Array.from({length:8},(_,i)=>'<path d="M-5 '+(115+i*5)+' C55 '+(115+i*5)+' 65 '+(20+i*6)+' 115 '+(51+i*6)+' S183 '+(140+i*3)+' 221 '+(65+i*4)+' S260 '+(14+i*6)+' 310 '+(18+i*6)+'" fill="none" stroke="#b9d995" opacity="'+(.4+i*.05)+'"/>').join('')+'</svg></div>'+cards()+'<div class="grid"><div class="panel"><div class="panelTitle"><h2>Recent tickets</h2><button class="link" data-page="Tickets">View queue →</button></div>'+ticketRows(state.tickets.slice(0,6))+'</div><div class="panel"><h2>Severity breakdown</h2><p class="meta">All queue tickets by severity</p><div class="bar">'+distribution.map(x=>'<span style="background:'+x.color+';flex:'+x.n+'"></span>').join('')+'</div>'+distribution.map(x=>'<div class="legend"><i class="dot" style="background:'+x.color+'"></i>'+x.k+'<b>'+x.n+'</b></div>').join('')+'</div></div>';
}
function pipelineDiagram(stages){
 const fills=['#eaf1f3','#fbf1df','#f1edf7','#e5f2e5'];
 const nodes=stages.map(({name,tickets},i)=>{
  const count=tickets.length;
  return `<a href="#pipeline-stage-${i}" aria-label="${name}, ${count} tickets. Jump to column">
   <g transform="translate(${12+i*223} 66)">
    <rect width="154" height="70" rx="12" fill="${fills[i]}"/>
    <text x="15" y="25" class="flow-label">${name}</text>
    <text x="15" y="53" class="flow-count">${count}<tspan class="flow-unit"> ${count===1?'ticket':'tickets'}</tspan></text>
   </g></a>`;
 }).join('');
 return `<section class="panel pipeline-map"><h2>Resolution flow</h2>
  <div class="flow-scroll"><svg viewBox="0 0 850 190" aria-labelledby="flow-title flow-desc">
   <title id="flow-title">Ticket resolution flow</title>
   <desc id="flow-desc">Active cases can resolve directly or escalate to await review. Claimed cases enter review and can resolve or transfer back to the queue. Select a stage to view its tickets.</desc>
   <defs><marker id="flow-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0L10 5L0 10Z" fill="#657a70"/></marker></defs>
   <g class="flow-edges" marker-end="url(#flow-arrow)">
    <path d="M89 66V40Q89 32 97 32H750Q758 32 758 40V63"/>
    <path d="M166 101H232"/><path d="M389 101H455"/><path d="M612 101H678"/>
    <path d="M535 136V154Q535 162 527 162H320Q312 162 312 154V139"/>
   </g>
   <g class="flow-actions"><text x="423" y="24">Resolve directly</text><text x="200" y="91">Escalate</text>
    <text x="423" y="91">Claim</text><text x="646" y="91">Resolve</text><text x="423" y="181">Transfer for review</text></g>
   ${nodes}</svg></div></section>`;
}
function resolutionPipeline(){
 const stages=[
  {name:'Active support', tickets:[]},
  {name:'Awaiting review', tickets:[]},
  {name:'In review', tickets:[]},
  {name:'Resolved', tickets:[]}
 ];
 for(const ticket of state.tickets){
  let stage=0;
  if(ticket.ticket_status==='Resolved')stage=3;
  else if(ticket.ticket_status==='In review')stage=2;
  else if(ticket.escalation_flag || ticket.ticket_status==='Escalated')stage=1;
  stages[stage].tickets.push(ticket);
 }
 const lanes=stages.map(({name,tickets},i)=>`<section class="pipeline-lane" id="pipeline-stage-${i}" tabindex="-1">
  <div class="panelTitle"><h2>${name}</h2><span class="pill">${tickets.length}</span></div>
  ${tickets.length?ticketRows(tickets):'<p class="empty">No tickets in this stage.</p>'}
 </section>`).join('');
 return '<div class="pipeline-sync meta"><span>Refreshes every 5 seconds</span><span id="pipelineSync"></span></div>'+pipelineDiagram(stages)+'<div class="pipeline-board">'+lanes+'</div>';
}
function executionPicker(){
 if(!state.tickets.length)return '<p class="panel empty">No tickets are available for this account.</p>';
 const requested=new URL(location.href).searchParams.get('ticket');
 const options=state.tickets.map(t=>`<option value="${t.ticket_id}" ${String(t.ticket_id)===requested?'selected':''}>RLY-${String(t.ticket_id).padStart(4,'0')} · ${esc(t.company_name)} · ${esc(t.subject)}</option>`);
 return `<div class="panel exec-picker"><label for="flow-ticket">Select ticket</label><select id="flow-ticket">${options.join('')}</select></div><div id="ticket-flow"></div>`;
}
const flowIcons={
 terminal:'M5 12h14 M13 6l6 6-6 6', question:'M4 5h16v11H9l-5 4z',
 agent:'M6 6h12v12H6z M9 2v4m6-4v4M9 18v4m6-4v4M2 9h4m-4 6h4m12-6h4m-4 6h4',
 result:'M5 4h14v16H5z M8 9h8m-8 4h6', model:'M12 3l2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z',
 review:'M8 10a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M2 20v-2a6 6 0 0 1 12 0v2m2-11 2 2 4-5', gap:'M5 12h14'
};
function flowNode(kind,caption,name,detail='',anchor=''){
 return {kind,caption,name,detail,anchor};
}
function layoutStep(index,columns){
 const row=Math.floor(index/columns), offset=index%columns, reverse=row%2===1;
 return {row:row+1,col:reverse?columns-offset:offset+1,
  edge:offset===columns-1?'down':reverse?'left':'right'};
}
function drawExecutionGraph(nodes){
 return nodes.map(({kind,caption,name,anchor},i)=>{
  const wide=layoutStep(i,3), narrow=layoutStep(i,2);
  return `<li class="graph-step exec-${kind}" style="--row:${wide.row};--col:${wide.col};--small-row:${narrow.row};--small-col:${narrow.col};
   --in:${wide.row%2?0:100}%;--small-in:${narrow.row%2?0:100}%">
   <button type="button" class="graph-node" data-flow-step="${i}" aria-haspopup="dialog" ${anchor?`id="${anchor}"`:''}>
   <span class="graph-role"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="${flowIcons[kind]}"/></svg>${esc(caption)}</span>
   <strong>${esc(name)}</strong></button>
   ${i?'<i class="port port-in" aria-hidden="true"></i>':''}${i<nodes.length-1?'<i class="port port-out" aria-hidden="true"></i>':''}</li>`;
 }).join('');
}
function connectGraph(board){
 const canvas=board.parentElement, wireLayer=canvas.querySelector('.graph-wires');
 const ports=Array.from(board.children);
 const draw=()=>{
  const box=canvas.getBoundingClientRect();
  const center=port=>{
   const rect=port.getBoundingClientRect();
   return [rect.left+rect.width/2-box.left,rect.top+rect.height/2-box.top];
  };
  wireLayer.innerHTML=ports.slice(1).map((step,i)=>{
   const [x,y]=center(ports[i].querySelector('.port-out'));
   const [endX,endY]=center(step.querySelector('.port-in'));
   const sign=x>ports[i].getBoundingClientRect().left-box.left+ports[i].offsetWidth/2?1:-1;
   const bend=Math.abs(endY-y)>4?32:Math.abs(endX-x)/2;
   return `<path d="M${x} ${y} C${x+sign*bend} ${y},${endX+(Math.abs(endY-y)>4?sign:-sign)*bend} ${endY},${endX} ${endY}"/>`;
  }).join('');
 };
 draw();
 const observer=new ResizeObserver(()=>{if(canvas.isConnected)draw();else observer.disconnect()});
 observer.observe(canvas);
}
function attachGraph(target,nodes){
 const board=target.querySelector('.graph-board'), panel=target.querySelector('.node-inspector');
 connectGraph(board);
 function identity(n){
  if(n.kind==='agent'||n.kind==='model')return n.kind+'|'+n.name;
  if(n.kind==='review')return n.caption+'|'+n.name;
  return n.kind==='terminal'?n.caption:n.kind;
 }
 function inspect(button){
  const index=Number(button.dataset.flowStep), node=nodes[index];
  const visits=nodes.slice(0,index+1).map((n,i)=>({n,i})).filter(({n})=>identity(n)===identity(node));
  const from=nodes[index-1]?.name, to=nodes[index+1]?.name;
  panel.hidden=false;
  panel.innerHTML=`<span class="exec-caption">Step ${index+1} of ${nodes.length}</span><h3>${esc(node.name)}</h3>
    <p class="node-route">${[from,node.name,to].filter(Boolean).map(esc).join(' → ')}</p>
    <h4>Node history</h4><ol>${visits.map(({n,i})=>`<li><b>Step ${i+1}${n.turn?' · Turn '+n.turn:''} · ${esc(n.caption)}</b><div>${esc(n.detail||n.name)}</div></li>`).join('')}</ol>`;
  board.querySelectorAll('.graph-step').forEach((el,i)=>{el.classList.toggle('on-path',i<=index);el.classList.toggle('inspected',i===index)});
  target.querySelectorAll('.graph-wires path').forEach((el,i)=>el.classList.toggle('on-path',i<index));
 }
 function select(e){
  const button=e.target.closest('[data-flow-step]');
  if(button)inspect(button);
 }
 board.addEventListener('pointerover',select);
 board.addEventListener('focusin',select);
 board.addEventListener('click',e=>{
  const button=e.target.closest('[data-flow-step]');
  if(button){inspect(button);modal(title('Node details')+panel.innerHTML)}
 });
 inspect(board.querySelector('button'));
}
function executionTurn(turn,index){
 const r=turn.result||{};
 const nodes=[flowNode('question','Turn '+(index+1),turn.question,turn.created_at,'exec-turn-'+(index+1))];
 for(const e of r.agent_events||[])nodes.push(flowNode('agent',e.phase||'Agent',e.agent,e.detail));
 if(!r.agent_events?.length){
  for(const line of r.trace||[])nodes.push(flowNode('agent','Recorded decision','Decision trace',line));
  if(!r.trace?.length)nodes.push(flowNode('gap','History','No agent steps recorded'));
 }
 if(r.usage?.outcome)nodes.push(flowNode('model','Local inference',r.usage.model||'Local model',
  r.usage.outcome==='verified'?'Selected verified citations.':'Used the retrieved answer as fallback.'));
 const summary=[r.route,r.severity,r.confidence!=null?r.confidence+'% confidence':'',turn.elapsed_ms!=null?Math.round(turn.elapsed_ms)+' ms':''].filter(Boolean);
 nodes.push(flowNode('result','Turn result',summary.join(' · ')||'Result recorded',(r.steps||[]).join('\n')));
 if(r.handoff)nodes.push(flowNode('review','Human handoff',r.handoff.team||'Human review',(r.handoff.reasons||[]).join(' · ')));
 for(const n of nodes)n.turn=index+1;
 return nodes;
}
function showTicketDiagram(target,ticket){
 const turns=ticket.turns||[], audit=ticket.audit||[];
 const groups=turns.map((t,i)=>({at:t.created_at,nodes:executionTurn(t,i)}));
 const review=a=>({at:a.created_at,nodes:[flowNode('review','Human review',a.event,[a.created_at,a.actor,a.note].filter(Boolean).join(' · '))]});
 let history;
 if(audit.filter(a=>a.actor==='Workflow').length===turns.length){
  // Each saved turn writes one workflow audit entry in the same transaction.
  // The audit order also distinguishes actions sharing the same timestamp.
  let i=0;
  history=audit.map(a=>a.actor==='Workflow'?groups[i++]:review(a));
 }else{
  history=groups.concat(audit.filter(a=>a.actor!=='Workflow').map(review))
   .sort((a,b)=>Date.parse(a.at)-Date.parse(b.at));
 }
 const number='RLY-'+String(ticket.ticket_id).padStart(4,'0');
 const jumps=turns.map((turn,i)=>`<a href="#exec-turn-${i+1}"><b>Turn ${i+1}</b><span>${esc(turn.question)}</span></a>`).join('');
 const nodes=[flowNode('terminal','Ticket created',number,ticket.created_at)];
 if(!turns.length)nodes.push(flowNode('gap','History','No troubleshooting turns recorded'));
 for(const group of history)nodes.push(...group.nodes);
 nodes.push(flowNode('terminal','Current status',ticket.ticket_status,ticket.assigned_team));
 target.innerHTML=`<section class="exec-layout" aria-label="Ticket execution diagram">
  <div class="exec-summary"><div class="exec-ticket"><span>${number}</span><span class="exec-status">${esc(ticket.ticket_status)}</span></div>
  <h2>${esc(ticket.subject)}</h2><p>${esc(ticket.company_name)}</p>
  ${jumps?`<nav class="exec-turns" aria-label="Jump to turn">${jumps}</nav>`:''}<section class="node-inspector" aria-label="Selected node history" hidden></section></div>
  <div class="exec-diagram"><h2>Execution path</h2>
  <p class="meta">Hover or focus a node to trace its path. Select it for the full history.</p>
  <div class="graph-canvas"><svg class="graph-wires" aria-hidden="true"></svg><ol class="graph-board">${drawExecutionGraph(nodes)}</ol></div></div></section>`;
 attachGraph(target,nodes);
}
async function loadExecution(){
 const picker=$('#flow-ticket'), target=$('#ticket-flow');
 if(!picker||!target)return;
 const id=picker.value;
 target.textContent='Loading ticket history…';
 try{
  const ticket=await api('/api/tickets/'+encodeURIComponent(id));
  if(!target.isConnected||picker.value!==id)return;
  showTicketDiagram(target,ticket);
 }catch(err){if(target.isConnected&&picker.value===id)target.textContent=err.message}
}
function workbookScorecard(report){
 if(!report)return '<section class="panel"><h2>Tracker SLOs</h2><p>No benchmark has been recorded. Run workbook_slo.py to measure the 16 objectives.</p></section>';
 const rows=report.metrics.map(m=>`<tr><th scope="row">${esc(m.name)}</th><td>${esc(m.comparison)} ${esc(m.target)} ${esc(m.unit)}</td>
  <td>${m.value==null?'—':esc(Number(m.value.toFixed(3)))+' '+esc(m.unit)}</td><td>${esc(m.status)}</td></tr>`);
 return `<section class="panel slo-score"><h2>Tracker SLOs</h2><p class="meta">${esc(report.environment)} · ${esc(new Date(report.measured_at).toLocaleString())}</p>
  <table><thead><tr><th>Metric</th><th>Target</th><th>Measured</th><th>Status</th></tr></thead><tbody>${rows.join('')}</tbody></table></section>`;
}
function render(){
 $('#crumb').textContent=label[section];$('#identity').innerHTML=esc(state.role)+' · <button class="link" style="color:inherit;padding:0" data-act="logout">Sign out</button>';
 const navSection=['Active','Resolved'].includes(section)?'Tickets':section;
 $('#nav').innerHTML=names.map(k=>'<button data-page="'+k+'" class="'+(k===navSection?'active':'')+'">'+icon(k)+label[k]+'</button>').join('');
 let body='';
 if(section==='Overview'){
  const workflowLinks=['Pipeline','Execution'].map(page=>
   `<button type="button" class="btn" data-page="${page}">${icon(page)}${label[page]}</button>`).join('');
  body='<nav class="workspace-shortcuts" aria-label="Ticket workflows">'+workflowLinks+'</nav>'+overview();
 }
 if(section==='Pipeline')body=resolutionPipeline();
 if(section==='Execution')body=executionPicker();
 if(ticketGroups[section])body='<div class="panel"><div class="tools"><input aria-label="Search tickets" id="search" placeholder="Search tickets or accounts…"><select aria-label="Filter severity" id="filter"><option>All severities</option>'+['Critical','High','Medium','Low'].map(k=>'<option>'+k+'</option>').join('')+'</select></div><div id="items"></div></div>';
 if(section==='Knowledge')body='<div class="library">'+state.manuals.map(d=>'<article class="panel"><span class="tile">'+icon('Knowledge')+'</span><h3>'+esc(d.name)+'</h3><div class="meta">PDF manual · '+d.pages+' pages</div><a class="link" target="_blank" rel="noopener" href="/manuals/'+encodeURIComponent(d.file)+'">Open manual ↗</a></article>').join('')+'</div>';
 if(section==='Metrics')body='<div class="library">'+[['Processed turns',state.metrics.turns,'Persisted workflow executions'],['P95 workflow latency',state.metrics.p95===null?'—':state.metrics.p95+' ms','Target ≤ 3,000 ms'],['Local model calls',state.metrics.model_calls_today,'Today · workspace call ceiling '+state.metrics.daily_limit],['Estimated local inference','$'+Number(state.metrics.estimated_cost_today_usd).toFixed(7),'Today · token-based estimate'+(state.metrics.unmetered_calls_today?' · '+state.metrics.unmetered_calls_today+' unmetered calls':'')],['External model spend','$0','Local retrieval and inference']].map(([k,v,h])=>'<div class="panel"><h3>'+k+'</h3><div class="value">'+v+'</div><div class="meta">'+h+'</div></div>').join('')+'</div>'+cards();
 if(section==='Metrics')body+=workbookScorecard(state.workbook_slo);
 $('#view').innerHTML='<div class="heading"><div><h1>'+label[section]+'</h1><p class="sub">'+subtitles[section]+'</p></div>'+(isOperator()?'<button class="btn primary" data-act="new">＋ New ticket</button>':'')+'</div>'+body;
 filter();
 if(section==='Execution')void loadExecution();
}
function filter(){if(!$('#items'))return;const q=$('#search').value.toLowerCase(),s=$('#filter').value;$('#items').innerHTML=ticketRows(state.tickets.filter(t=>ticketGroups[section].matches(t)&&(s==='All severities'||s===t.severity_level)&&[t.subject,t.company_name,t.ticket_id,t.ticket_status,'RLY-'+String(t.ticket_id).padStart(4,'0')].join(' ').toLowerCase().includes(q)))}
function createForm(){modal(title('New support ticket')+'<form id="new"><label for="customer">Customer account</label><select id="customer">'+state.accounts.map(a=>'<option value="'+a.customer_id+'">'+esc(a.company_name)+'</option>').join('')+'</select><label for="question">Describe the issue</label><textarea id="question" minlength="3" maxlength="3000" required placeholder="Include the product, symptoms, and impact…"></textarea><div class="actions"><button class="btn primary">Create and triage</button></div></form>')}
function escalationControls(t){
 const transfer=Boolean(t.escalation_flag);
 const teams=['Engineering','Security','Support Management'].filter(team=>!transfer||team!==t.assigned_team);
 return '<details><summary>'+(transfer?'Transfer escalation':'Escalate to a team')+'</summary><label for="receiving-team">Receiving team</label><select id="receiving-team">'+teams.map(team=>'<option>'+esc(team)+'</option>').join('')+'</select><button class="btn" value="'+(transfer?'transfer':'escalate')+'">'+(transfer?'Transfer with note':'Escalate with note')+'</button></details>';
}
function display(t){
 activeId=t.ticket_id;
 const turns=t.turns.map(v=>{const r=v.result;return '<article class="turn"><div class="eyebrow" style="color:#577451">TROUBLESHOOTING TURN</div><h3>'+esc(v.question)+'</h3><p class="meta">'+esc(r.route)+' · '+esc(r.severity)+' · '+r.confidence+'% confidence</p><ol>'+r.steps.map(x=>{const citation=(r.answer_citations||[]).find(c=>c.text===x);const source=citation&&r.sources.find(s=>s.url===citation.url);return '<li>'+esc(x)+(source?' <a class="link" target="_blank" rel="noopener" href="'+esc(source.url)+'">'+esc(source.title)+' · p. '+esc(String(source.page))+'</a>':'')+'</li>'}).join('')+'</ol>'+r.sources.filter(s=>!(r.answer_citations||[]).some(c=>c.url===s.url)).map(s=>'<div><a class="link" target="_blank" rel="noopener" href="'+esc(s.url)+'">'+esc(s.title)+' · p. '+s.page+' ↗</a></div>').join('')+(r.references||[]).map(s=>'<div class="meta">Related policy · <a class="link" target="_blank" rel="noopener" href="'+esc(s.url)+'">'+esc(s.title)+' ↗</a></div>').join('')+(r.reasons.length?'<p><b>Handoff reasons</b> · '+esc(r.reasons.join(', '))+'</p>':'')+(r.validation?'<details><summary>Account and incident evidence</summary><pre>'+esc(JSON.stringify(r.validation,null,2))+'</pre></details>':'')+'<details><summary>Decision trace</summary><ol>'+r.trace.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ol></details></article>'}).join('');
 modal(title('Ticket RLY-'+String(t.ticket_id).padStart(4,'0'))+`<button class="link" data-page="Execution" data-flow-ticket="${t.ticket_id}">View execution flow →</button>`+'<h2 style="margin-top:18px">' +esc(t.subject)+'</h2><div class="meta">'+esc([t.company_name,t.ticket_status,t.assigned_team,t.severity_level].join(' · '))+'</div>'+(t.escalation?'<details><summary>Escalation handoff · '+esc(t.escalation.team||'Unassigned')+'</summary><pre>'+esc(JSON.stringify({account:t.escalation.account,regional_incidents:t.escalation.regional_incidents},null,2))+'</pre></details>':'')+turns+(t.audit.length?'<details><summary>Audit history</summary>'+t.audit.map(a=>'<p>'+esc([a.created_at,a.actor,a.event,a.note].join(' · '))+'</p>').join('')+'</details>':'')+(isOperator()&&active(t)?'<form id="follow"><label for="note">Follow-up or review note</label><textarea id="note" minlength="3" maxlength="3000" required></textarea><div class="actions"><button class="btn" value="'+(escalated(t)&&t.ticket_status!=='In review'?'claim':'resolve')+'">'+(escalated(t)&&t.ticket_status!=='In review'?'Claim escalation':'Resolve ticket')+'</button><button class="btn primary" value="reply">Send follow-up</button></div>'+escalationControls(t)+'</form>':''));
 if(isOperator())$('#dialogBody').insertAdjacentHTML('beforeend',
  `<div class="ticket-delete"><button type="button" class="btn danger" data-delete-ticket="${t.ticket_id}">Delete ticket</button></div>`);
}
function error(e){if($('#modal').open){let n=$('#dialogError');if(!n){n=document.createElement('p');n.id='dialogError';n.className='error';$('#dialogBody').append(n)}n.textContent=e.message}else notify(e.message)}
document.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;try{
 if(b.dataset.page){
  section=b.dataset.page;
  const url=new URL(location.href);
  if(section==='Pipeline')url.searchParams.set('view','pipeline');
  else if(section==='Execution')url.searchParams.set('view','execution');
  else url.searchParams.delete('view');
  if(b.dataset.flowTicket){url.searchParams.set('ticket',b.dataset.flowTicket);$('#modal').close()}
  else if(section!=='Execution')url.searchParams.delete('ticket');
  history.replaceState(null,'',url);
  render();
  if(livePage())void syncLiveWorkspace();
 }
 if(b.dataset.deleteTicket){
  const id=b.dataset.deleteTicket, number='RLY-'+id.padStart(4,'0');
  if(!window.confirm('Permanently delete '+number+' and its conversation and audit history? This cannot be undone.'))return;
  b.disabled=true;
  try{await api('/api/tickets/'+id,undefined,'DELETE')}finally{b.disabled=false}
  $('#modal').close();
  activeId=null;
  notify(number+' deleted.');
  await refresh();
  return;
 }
 if(b.dataset.ticket)display(await api('/api/tickets/'+b.dataset.ticket));
 if(b.dataset.act==='close')$('#modal').close();
 if(b.dataset.act==='new')createForm();
 if(b.dataset.act==='logout'){const result=await api('/api/logout',{});if(result.logout_url){location.assign(result.logout_url);return}login()}
}catch(err){error(err)}});
document.addEventListener('change',e=>{
 if(e.target.id!=='flow-ticket')return;
 const url=new URL(location.href);
 url.searchParams.set('ticket',e.target.value);
 history.replaceState(null,'',url);
 void loadExecution();
});
document.addEventListener('input',e=>{if(['filter','search'].includes(e.target.id))filter()});
document.addEventListener('submit',async e=>{e.preventDefault();const b=e.submitter;if(b)b.disabled=true;try{
 if(e.target.id==='login'){await api('/api/login',{role:$('#role').value,password:$('#pass')?.value||''});await refresh();return}
 let t;
 if(e.target.id==='new')t=await api('/api/tickets',{customer_id:Number($('#customer').value),question:$('#question').value});
 if(e.target.id==='follow'){const action=b?.value||'reply',question=$('#note').value;t=await api('/api/tickets/'+activeId+'/'+(action==='reply'?'turns':'review'),action==='reply'?{question}:{question,action,...(['transfer','escalate'].includes(action)?{team:$('#receiving-team').value}:{})})}
 if(t){display(t);await refresh()}
}catch(err){error(err)}finally{if(b)b.disabled=false}});
(async()=>{try{const config=await api('/api/config');isDemo=config.demo;authMode=config.auth_mode;try{await refresh()}catch(err){if(isDemo){await api('/api/login',{});await refresh()}else login()}}catch(err){error(err)}})();
