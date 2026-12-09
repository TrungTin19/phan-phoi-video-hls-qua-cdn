'use strict';
const el = id => document.getElementById(id);
const fmt = v => typeof v === 'number' ? v.toLocaleString('vi-VN',{maximumFractionDigits:2}) : v ?? '—';
const node = (tag,text) => {const n=document.createElement(tag); n.textContent=fmt(text); return n;};
let data, selectedCode, version=0;
function row(table, values, heading=false) {
  const tr=table.insertRow();
  for(const value of values) {
    const cell=document.createElement(heading?'th':'td');
    if(value instanceof Node) cell.append(value); else cell.textContent=fmt(value);
    tr.append(cell);
  }
}
function button(label,action) {
  const b=node('button',label); b.onclick=action; return b;
}
function state(r) {
  if(r.end_reason==='withdrawn') return 'Đã dừng';
  if(r.ended) return r.final?'Đã lưu điểm':'Chờ điểm';
  if(r.final) return 'Kết thúc · '+r.end_reason;
  return 'Có tiến độ';
}
function details(code,trial,records) {
  el('detailTitle').textContent=code+' · Lượt '+trial;
  const box=el('history'); box.replaceChildren();
  for(const r of records) {
    const item=document.createElement('details'); item.open=records.length===1;
    item.append(node('summary',r.configuration+' · '+state(r)+' · '+r.id.slice(0,8)));
    const dl=document.createElement('dl');
    const fields={'Mã phiên':r.id,'Nguồn':r.evidence??r.snapshot,'Ghi nhận cuối':r.modified,'Nhà mạng':r.carrier,'Khởi phát (ms)':r.ms,'Hit / miss':fmt(r.hit)+' / '+fmt(r.miss),'Điểm phục vụ':r.pop,'Số lần dừng đệm':r.stalls,'Tỷ lệ dừng đệm (%)':r.stall_percent,'Byte quan sát':r.observed_transfer_bytes,'Mượt / rõ chữ':fmt(r.rating)+' / '+fmt(r.clarity_rating),'Vị trí cuối (s)':r.position,'Cache':r.cache_status,'Trạng thái phát':r.playback_status,'Hợp lệ theo tiêu chí':r.valid==null?'Chưa phân loại':r.valid?'Có':'Không','Lý do kết thúc':r.end_reason};
    for(const [k,v] of Object.entries(fields)) dl.append(node('dt',k),node('dd',v));
    if(r.raw_bytes!=null && r.observed_transfer_bytes==null) dl.append(node('dt','Byte trình duyệt ghi nhận'),node('dd',r.raw_bytes));
    item.append(dl);
    if(r.events?.length) {
      const timeline=document.createElement('details'); timeline.append(node('summary','Dòng thời gian'));
      const list=document.createElement('ol');
      r.events.forEach(e=>list.append(node('li',fmt(e.elapsed_ms/1000)+' s · '+e.type)));
      timeline.append(list); item.append(timeline);
    }
    box.append(item);
  }
  el('detail').showModal();
}
function issue(code) {
  selectedCode=code; el('person').textContent=code+' · '+data.orders[code];
  el('seed').value=''; el('invite').value=''; el('invite').hidden=el('copy').hidden=true;
  el('issueStatus').textContent=''; el('issue').showModal();
}
async function post(path,body) {
  const res=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Study-Token':document.querySelector('meta[name=csrf]').content},body:JSON.stringify(body)});
  const value=await res.json(); if(!res.ok) throw Error(value.error); return value;
}
function render(phase) {
  const study=data.report, tech=phase==='technical';
  const label=data.updated?'Đồng bộ S3 · '+new Date(data.updated).toLocaleString('vi-VN'):tech?'Hồ sơ kỹ thuật đã đối chiếu ngày 07/12/2026':'Chưa có bản đồng bộ trên máy này';
  el('stamp').textContent=label;
  el('csv').href='/export?phase='+phase; el('summary').href='/summary?phase='+phase;
  el('summary').hidden=tech;
  el('report').hidden=tech;
  el('report').href='/report?phase='+phase;
  el('report').download='bao-cao-'+phase+'.md';
  el('paired').href='/paired?phase='+phase; el('paired').hidden=tech;
  const cards=tech?[['Phiên kỹ thuật',data.rows.length],['Xem hết',data.rows.filter(r=>r.ended).length],['Đã chấm điểm',data.rows.filter(r=>r.rating!=null && r.clarity_rating!=null).length],['Dừng trước khi hết',data.rows.filter(r=>!r.ended).length]]:
    [['Đã thử',study.attempted+' / '+study.scheduled],['Đã xem hết',study.completed],['Hợp lệ',phase==='official'?study.valid+' / 50':study.valid],['Tổng lần thử',data.rows.length]];
  el('stats').replaceChildren();
  for(const [k,v] of cards){const a=document.createElement('article');a.append(node('span',k),node('strong',v));el('stats').append(a);}
  const comp=el('compare');comp.replaceChildren();
  if(tech){
    row(comp,['Người','Cấu hình','Khởi phát (ms)','Hit / miss','Mượt / rõ chữ'],true);
    data.rows.filter(r=>r.ended).sort((a,b)=>a.code.localeCompare(b.code)||a.trial-b.trial).forEach(r=>row(comp,[r.code,r.configuration,r.ms,fmt(r.hit)+' / '+fmt(r.miss),fmt(r.rating)+' / '+fmt(r.clarity_rating)]));
    el('pairs').textContent='Số đo của từng lượt kiểm tra kỹ thuật.';
  }else{
    row(comp,['Cấu hình','Hợp lệ','Khởi phát¹ (ms)','Dừng đệm (%)','Mượt','Rõ chữ'],true);
    for(const c of 'ABC'){const m=study.by_configuration[c];row(comp,[c,study.counts_by_configuration[c].valid,...['startup_first_frame_ms','stall_percent','smoothness','clarity'].map(k=>fmt(m[k].median)+' (n='+m[k].n+')')]);}
    const paired=study.paired.stall_percent;
    el('pairs').textContent='¹ Khung hình đầu tiên. Trung vị chênh lệch dừng đệm · '+Object.entries(paired).map(([k,v])=>k+' '+fmt(v.median_difference)+' điểm % ('+v.pairs+' cặp)').join(' · ');
  }
  const roster=el('roster');roster.replaceChildren();row(roster,['Mã','Lượt 1','Lượt 2','Lượt 3',tech?'':'Truy cập'],true);
  for(const [code,order] of Object.entries(data.orders)){
    const cells=Array.from(order,(c,i)=>{
      const rr=data.rows.filter(r=>r.code===code&&r.trial===i+1);
      return rr.length?button(c+' · '+(rr.length===1?state(rr[0]):rr.length+' lần thử'),()=>details(code,i+1,rr)):c+' · Chưa ghi nhận';
    });
    row(roster,[code,...cells,tech?'':button('Lấy mã',()=>issue(code))]);
  }
}
async function load(){
  const ticket=++version, phase=el('phase').value;
  try {const res=await fetch('/data?phase='+phase);const value=await res.json();if(!res.ok)throw Error(value.error);if(ticket===version){data=value;render(phase);}}
  catch(e){el('message').textContent=e.message;}
}
el('phase').onchange=()=>{el('message').textContent='';load();};
el('sync').onclick=async()=>{
  const b=el('sync');b.disabled=true;el('phase').disabled=true;el('message').textContent='Đang đọc S3…';
  try{await post('/sync',{phase:el('phase').value==='technical'?'pilot':el('phase').value});el('message').textContent='Đã lưu bản đồng bộ trên máy.';await load();}
  catch(e){el('message').textContent=e.message;}finally{b.disabled=false;el('phase').disabled=false;}
};
el('codeForm').onsubmit=async e=>{
  e.preventDefault();
  const code=selectedCode, phase=el('phase').value, form=el('codeForm');
  const submit=form.querySelector('button');
  if(submit.disabled)return;
  submit.disabled=true;
  el('invite').value=''; el('invite').hidden=el('copy').hidden=true;
  try{const r=await post('/issue',{phase,code,seed:el('seed').value});
    if(!el('issue').open || selectedCode!==code || el('phase').value!==phase)return;
    el('invite').value='https://d206b3vvc8ma7e.cloudfront.net/study.html\nMã tham gia: '+r.code+'\nMã truy cập: '+r.token;
    el('invite').hidden=el('copy').hidden=false;el('issueStatus').textContent='Đã tính mã cho '+r.code;
  }catch(err){if(selectedCode===code)el('issueStatus').textContent=err.message;}finally{submit.disabled=false;if(selectedCode===code)el('seed').value='';}
};
el('copy').onclick=async()=>{try{await navigator.clipboard.writeText(el('invite').value);el('issueStatus').textContent='Đã sao chép.';}catch{el('invite').select();el('issueStatus').textContent='Nhấn Ctrl+C để sao chép.';}};
document.querySelectorAll('.close').forEach(b=>b.onclick=()=>b.closest('dialog').close());
el('issue').onclose=()=>{el('seed').value='';el('invite').value='';};
load();
