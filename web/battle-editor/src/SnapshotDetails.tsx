import {useEffect, useState} from 'react';
import {api} from './api';

const names = {items:'道具', coins:'从者硬币', clears:'关卡通关', storage:'保管室', copies:'同名从者'};
type Category = keyof typeof names;
type Delta = {total:number; added:number; removed:number};
type Weekly = {weekId:number; remaining:Record<string,number>; total:number};
export type SnapshotInfo = {
  mode:'snapshot'; roster:{servants:Delta; equips:Delta}; bonds:number;
  qp:number|null; counts:Record<Category,number|null>; weekly?:Weekly|null;
};
type Card = {lv?:number; tdLv?:number; skillLvs?:number[]; appendLvs?:number[]; atkFou?:number; hpFou?:number};
type Details = {
  capturedAt:string; qp:number|null; weekly?:Weekly|null;
  items:Record<string,number>|null; coins:Record<string,number>|null; clears:Record<string,number>|null;
  storage:{id:number; lv:number|null}[]|null;
  copies:{id:number; name:string; bond:number|null; cards:Card[]}[];
};

function counts(data:SnapshotInfo['counts']){
  return (Object.keys(names) as Category[]).map(k=>names[k]+' '+(data[k]??'未知')).join(' · ');
}

function WeeklyCoverage({weekly}:{weekly?:Weekly|null}){
  if(!weekly?.total)return <small>快照没有可用的周常进度，自动周常会从游戏画面补读。</small>;
  const known=Object.keys(weekly.remaining).length;
  return <small>快照包含 {known} / {weekly.total} 项周常进度，仅同周有效。
    {known<weekly.total&&'启动自动周常时，缺项由 OCR 补读。'}</small>;
}

export function SnapshotSummary({info}:{info:SnapshotInfo}){
  const delta=(row:Delta)=>row.total+' 种（新增 '+row.added+'，移出 '+row.removed+'）';
  return <>
    <div className="bx-tools"><b>手持从者 {delta(info.roster.servants)}</b><b>概念礼装 {delta(info.roster.equips)}</b>已知羁绊 {info.bonds} 种</div>
    <small>QP {info.qp?.toLocaleString()??'未知'} · {counts(info.counts)}</small>
    <WeeklyCoverage weekly={info.weekly}/>
    <div className="bx-warn">确认后会备份并替换已有清单和练度，文件中缺少的条目也会移出。保管室和同名从者仅供查看。</div>
  </>;
}

function detailRows(data:Details, category:Category){
  if(category==='copies')return data.copies.flatMap(group=>group.cards.map((card,i)=>[
    String(group.id),group.name+' #'+(i+1)+' · 绊 '+(group.bond??'—'),
    'Lv.'+(card.lv??'—')+' · 宝具 '+(card.tdLv??'—')+' · 技能 '+(card.skillLvs?.join('/')??'—')
      +' · 追加 '+(card.appendLvs?.join('/')??'—')+' · 芙芙 攻 '+(card.atkFou??'—')+' / 血 '+(card.hpFou??'—')
  ]));
  if(category==='storage')return data.storage?.map(row=>[String(row.id),'保管室','Lv.'+(row.lv??'—')]);
  const table=data[category];
  return table && Object.entries(table).map(([id,n])=>[id,names[category],n.toLocaleString()+(category==='clears'?' 次':'')]);
}

export function SnapshotDetails({tag}:{tag:string}){
  const [data,setData]=useState<Details>(),[error,fail]=useState('');
  const [category,select]=useState<Category>('items'),[query,search]=useState(''),[limit,show]=useState(50);
  useEffect(()=>{
    let alive=true;
    api('/box/snapshot').then(reply=>{
      if(alive&&reply.tag===tag&&reply.details)setData(reply.details);
    }).catch(e=>{if(alive)fail(e.message)});
    return ()=>{alive=false};
  },[tag]);
  if(error)return <p role="alert">{error}</p>;
  if(!data)return null;
  const rows=detailRows(data,category)?.filter(([id,label])=>(id+' '+label).includes(query.trim()));
  return <section className="bx-card bx-import">
    <div className="bx-line"><h3>最近导入的 JSON 快照</h3><span>{new Date(data.capturedAt).toLocaleString()}</span></div>
    <WeeklyCoverage weekly={data.weekly}/>
    <div className="bx-tools">
      <b>QP {data.qp?.toLocaleString()??'未知'}</b>
      <select aria-label="快照明细类型" value={category} onChange={e=>{select(e.target.value as Category);search('');show(50)}}>
        {(Object.keys(names) as Category[]).map(k=><option key={k} value={k}>{names[k]}</option>)}
      </select>
      <input aria-label="筛选快照" placeholder="搜索游戏 ID 或同名从者名称" value={query} onChange={e=>{search(e.target.value);show(50)}}/>
      {rows&&<small>共 {rows.length} 条</small>}
    </div>
    <small>明细仅反映导出时的数据。关卡按通关次数统计。保管室和同名从者不参与自动配队。</small>
    {!rows?<p>文件未包含此表。</p>:!rows.length?<p>没有匹配的记录。</p>:
      <div className="bx-list"><table><thead><tr><th>游戏 ID</th><th>条目</th><th>记录</th></tr></thead>
        <tbody>{rows.slice(0,limit).map(([id,label,value],index)=>
          <tr key={index}><td>{id}</td><td>{label}</td><td>{value}</td></tr>)}</tbody></table>
        {rows.length>limit&&<button className="button" onClick={()=>show(limit+50)}>显示更多</button>}
      </div>}
  </section>;
}
