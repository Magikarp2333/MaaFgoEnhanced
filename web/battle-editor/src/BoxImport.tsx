import {useEffect,useState} from 'react';
import {Check,Clipboard,FileUp,Monitor,RefreshCw} from 'lucide-react';
import {api,previewBoxLogin} from './api';
import {SnapshotDetails,SnapshotSummary,type SnapshotInfo} from './SnapshotDetails';
import {BoxLogin} from './BoxLogin';

type Step={key:string;name:string;active:boolean;done:boolean;written:number;pages:number;review:number;issue?:string};
type Scope={key:string;label:string};
export type Preview={previewId:string;account:string;capturedAt:string|null;skipped:number;count:number;fields:Record<string,number>;notes:string[]} &
  (SnapshotInfo|{mode?:'fill'});
const labels:Record<string,string>={lv:'等级',limitCount:'再临',skillLvs:'主动技能',appendLvs:'追加技能',tdLv:'宝具',
  atkFou:'攻击芙芙',hpFou:'生命芙芙',limitBreak:'满破',mysticCodes:'御主礼装',state:'已通关任务',phase:'任务进度'};
const status:Record<string,string>={complete:'已完成',partial:'已结束，有缺项',running:'导入中',interrupted:'已中断',invalid:'无法读取'};
const instructions:Record<string,string>={
  main:'依次读取从者、宝具、双芙芙、概念礼装、主动与追加技能和御主礼装。读完一轮后停止。',
  append:'只打开追加技能列表，读取五个技能。按牵绊排序也能导入，不改已确认的从者等级。',
  resume:'从该账号上次中断的导入阶段开始。高级扫描的进度另行保存。',
  bind:'通过好友搜索页核验自己的用户 ID，切换到对应账号库。',
  bind_legacy:'仅首次绑定时可接续本机旧库。请先确认旧库存确实属于当前账号。'
};

export function BoxImport({data,refresh}:{data:any;refresh:()=>Promise<void>}){
  const [scope,choose]=useState('main'),[message,tell]=useState(''),[error,fail]=useState('');
  const [loading,lock]=useState(false),[preview,setPreview]=useState<Preview>(),[fallback,copyText]=useState('');
  const [mode,setMode]=useState<'fill'|'snapshot'>('snapshot');
  const [loggingIn,setLoggingIn]=useState(false);
  const run=data.dataImport?.last, scopes:Scope[]=data.dataImport?.scopes??[];
  const known=data.coverage.servants,total=data.servants.length;
  const metrics=[['等级',known.lv,total],['宝具',known.tdLv,total],['主动技能',known.skillLvs,total],
    ['追加技能',known.appendLvs,total],['礼装等级',data.coverage.equips.lv,data.equips.length]];
  useEffect(()=>{
    if(run?.status!=='running'||loading||preview||loggingIn)return;
    const timer=setTimeout(()=>{void refresh()},10000);
    return()=>clearTimeout(timer);
  },[data,loading,preview,loggingIn]);
  async function request(action:()=>Promise<void>){
    lock(true);fail('');tell('');copyText('');
    try{await action()}catch(e:any){fail(e.message)}finally{lock(false)}
  }
  async function copy(){
    const plan=await api('/box/import-plan','POST',{scope});
    try{
      await navigator.clipboard.writeText(plan.text);
      tell('已复制。请在 Maa 新建空白标签页，从剪贴板导入并核对后手动启动。');
    }catch{copyText(plan.text)}
  }
  async function fileSelected(file:File){
    setPreview(undefined);
    const reply=await previewBoxLogin(file,mode);
    if((reply.mode??'fill')!==mode)throw new Error('导入模式不一致，请重新打开工坊并预览。');
    setPreview(reply);
  }
  async function confirm(){
    if(!preview)return;
    const receipt=await api('/box/import-confirm','POST',{previewId:preview.previewId});
    await updated(receipt);
  }
  async function updated(receipt:{mode?:string;written:number;backupCreated?:boolean}){
    setPreview(undefined);
    await refresh();
    tell(receipt.mode==='snapshot'
      ?'已导入账号快照，更新 '+receipt.written+' 项练度。'+(receipt.backupCreated?'旧库存已备份到 capture_backups。':'')
      :'已补录 '+receipt.written+' 项，原有读数和手动修正均已保留。');
  }
  return <section className="bx-import">
    <div className="bx-metrics">{metrics.map(([label,count,limit])=><div key={label}>
      <small>{label}</small><strong>{count} <small>/ {limit}</small></strong>
      <progress value={count} max={limit||1}/><small>{limit?'缺 '+(limit-count)+' 项':'尚无清单'}</small>
    </div>)}</div>
    <BoxLogin account={data.account?.label} revision={data.revision} disabled={loading||!!preview}
      busy={loggingIn} setBusy={setLoggingIn} onStart={()=>{fail('');tell('');copyText('')}}
      onPreview={setPreview} onUpdated={updated}/>
    {message&&<p role="status">{message}</p>}
    {error&&<p role="alert">{error}</p>}
    <div className="bx-sources">
      <div className="bx-card">
        <h3><Monitor size={17}/> 从模拟器导入</h3>
        <p>国服终端首页 → Maa「数据导入」→「国服 Box 数据导入」。首次使用会核验好友 ID。</p>
        <select aria-label="导入范围" value={scope} disabled={loading} onChange={e=>{choose(e.target.value);tell('');copyText('')}}>
          {scopes.map(s=><option key={s.key} value={s.key}>{s.label}</option>)}
        </select>
        <p>{instructions[scope]??'只读取选中的项目，结束后返回终端首页。'}</p>
        <button className="button primary" disabled={loading||!scopes.length} onClick={()=>request(copy)}>
          <Clipboard size={15}/>复制 Maa 任务配置
        </button>
        {fallback&&<textarea readOnly aria-label="Maa 任务配置" value={fallback} onFocus={e=>e.target.select()}/>}
        <small>导入会调整列表筛选及排序。不会自动出击、补扫或进入强化任务。</small>
      </div>
      <div className="bx-card">
        <h3><FileUp size={17}/> 导入本地 JSON</h3>
        <p>选择 FGO Stat Exporter 导出的国服 JSON 或 toplogin 文件。支持 JSON、TXT 和 Gzip，最大 64 MiB。</p>
        <select aria-label="本地 JSON 导入模式" value={mode} disabled={loading}
          onChange={e=>{setMode(e.target.value==='fill'?'fill':'snapshot');setPreview(undefined);fail('');tell('')}}>
          <option value="snapshot">导入完整快照 · 建立或更新 Box</option>
          <option value="fill">仅补缺 · 保留已有读数</option>
        </select>
        <p>{mode==='snapshot'?'无需先扫描。确认后按快照重建手持清单和练度，保留手动修正。':'仅补充已持有且能唯一匹配的练度和未登记的御主礼装。'}</p>
        <label className="bx-file">选择文件预览
          <input type="file" accept=".json,.txt,.gz,.gzip,application/json,application/gzip" disabled={loading||loggingIn||!data.account||(mode==='fill'&&!total)}
            onChange={e=>{const f=e.target.files?.[0];e.target.value='';if(f)void request(()=>fileSelected(f))}}/>
        </label>
        {!data.account?<p className="bx-warn">请先在 Maa「数据导入」中核验好友 ID。</p>:
          !total&&mode==='fill'&&<p className="bx-warn">还没有可补录的从者，请先导入完整快照。</p>}
        <small>仅在本机解析并核验好友 ID。预览 5 分钟有效，工坊不保存原文件。原件可能含登录凭据，请勿转发。</small>
      </div>
    </div>
    {preview&&<div className="bx-card bx-import">
          <div className="bx-line"><h3>{preview.account} · {preview.mode==='snapshot'?'完整快照预览':'可补录 '+preview.count+' 项'}</h3>
          {preview.capturedAt&&<small>记录时间 {new Date(preview.capturedAt).toLocaleString()}</small>}</div>
          {preview.mode==='snapshot'&&<SnapshotSummary info={preview}/>}
          <p>{Object.entries(preview.fields).map(([k,n])=>(labels[k]??k)+' '+n).join(' · ')||'未发现可补充的字段。'}</p>
          {!!preview.skipped&&<small>跳过 {preview.skipped} 个{preview.mode==='snapshot'?'图鉴未匹配的条目（含种火等素材）':'未持有、重复或等级较低的条目'}。</small>}
          {preview.notes.map((note,i)=><small key={i}>{note}</small>)}
          <div className="bx-tools"><button className="button primary" disabled={loading||(preview.mode!=='snapshot'&&!preview.count)} onClick={()=>request(confirm)}><Check size={15}/>{preview.mode==='snapshot'?'确认导入完整快照':'确认补录'}</button>
          <button className="button" disabled={loading} onClick={()=>setPreview(undefined)}>取消</button></div>
    </div>}
    {loading&&<p role="status">正在处理…</p>}
    {!preview&&data.account&&<SnapshotDetails key={data.revision} tag={data.account.tag}/>}
    {run&&<div className="bx-card">
      <div className="bx-line"><h3>最近一次模拟器导入</h3><button className="icon" aria-label="更新导入进度" onClick={()=>void refresh()}><RefreshCw size={15}/></button></div>
      <span>{run.label} · {status[run.status]??run.status} {run.updated&&new Date(run.updated).toLocaleString()}</span>
      {run.steps.map((s:Step)=><div key={s.key} className="bx-line">
        <b>{s.name}</b><span>{s.issue??(s.done?s.pages+' 屏 · 更新 '+s.written+' 项 · 待核对 '+s.review+' 个字段':s.active?'读取中':'等待')}</span>
      </div>)}
    </div>}
    <small>「国服推定」按开放进度用于试算。导入不会将推定结果写成已通关。</small>
  </section>
}
