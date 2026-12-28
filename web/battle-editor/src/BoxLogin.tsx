import {useEffect,useRef,useState} from 'react';
import {Clipboard, ExternalLink, X} from 'lucide-react';
import {api} from './api';
import type {Preview} from './BoxImport';

type Props = {
  account?:string; revision:string; disabled:boolean; busy:boolean;
  setBusy:(busy:boolean)=>void; onStart:()=>void; onPreview:(preview:Preview)=>void;
  onUpdated:(receipt:{mode?:string;written:number;backupCreated?:boolean})=>Promise<void>;
};
type Info = {installed:boolean; version:string; method:'external'};
type Result = {status:'waiting'}|{status:'preview';preview:Preview}|
  {status:'updated';receipt:{mode:'snapshot';written:number;backupCreated:boolean}};

// Clipboard contains only the destination path, never the contents of the export.
const cancel = (loginId:string)=>api('/box/login-cancel','POST',{loginId}).catch(()=>{});

export function BoxLogin({account,revision,disabled,busy,setBusy,onStart,onPreview,onUpdated}:Props){
  const [info,configure]=useState<Info>(),[auto,automatic]=useState(true);
  const [error,fail]=useState(''),[loginId,track]=useState('');
  const [savePath,showPath]=useState(''),[copied,markCopied]=useState(false);
  const active=useRef(''),alive=useRef(false);
  useEffect(()=>{
    alive.current=true;
    api<Info>('/box/login-info').then(value=>{
      if(value.method!=='external')throw new Error();
      if(alive.current)configure(value);
    }).catch(()=>{if(alive.current)fail('无法确认外置抓包模块，请重启工坊服务。')});
    return ()=>{
      alive.current=false;
      if(active.current)void cancel(active.current);
      active.current='';
    };
  },[]);
  function finish(){
    active.current='';
    track('');
    showPath('');
    markCopied(false);
    setBusy(false);
  }
  async function copyPath(path:string){
    try{await navigator.clipboard.writeText(path);markCopied(true)}
    catch{markCopied(false)}
  }
  async function start(){
    onStart();fail('');setBusy(true);
    try{
      const reply=await api<{loginId:string;savePath:string}>('/box/login-start','POST',{revision,auto,method:'external'});
      if(!alive.current){void cancel(reply.loginId);return}
      active.current=reply.loginId;
      showPath(reply.savePath);
      await copyPath(reply.savePath);
      if(!alive.current)return;
      await api('/box/login-open','POST',{loginId:reply.loginId});
      if(!alive.current)return;
      track(reply.loginId);
    }catch(e:any){
      if(active.current)void cancel(active.current);
      if(alive.current){finish();fail(e.message)}
    }
  }
  useEffect(()=>{
    if(!loginId)return;
    let timer:number;
    async function poll(){
      if(active.current!==loginId)return;
      try{
        const result=await api<Result>('/box/login-status','POST',{loginId});
        if(active.current!==loginId)return;
        if(result.status==='waiting'){timer=window.setTimeout(poll,1200);return}
        finish();
        if(result.status==='preview')onPreview(result.preview);
        else await onUpdated(result.receipt);
      }catch(e:any){
        if(active.current!==loginId)return;
        void cancel(loginId);finish();fail(e.message);
      }
    }
    timer=window.setTimeout(poll,500);
    return ()=>window.clearTimeout(timer);
  },[loginId]);

  return <section className="bx-card bx-login">
    <div className="bx-export-instructions">
      <h3>外置抓包工具 {info?.installed&&<small>FGO Stat Exporter {info.version}</small>}</h3>
      <p>{!account?'请先在 Maa 核验好友 ID。':info&&!info.installed?
        '未找到原版 EXE。请按数据导入说明安装，或使用下方 JSON 导入。':
        busy?'在原版工具点「下载原始 JSON」，把接收路径粘贴到「文件名」并保存。':
        '在原版工具中取数，点「下载原始 JSON」，将复制的路径粘贴到文件名并保存。'}</p>
      {account&&info?.installed&&<label>
        <input type="checkbox" checked={auto} disabled={busy||disabled} onChange={e=>automatic(e.target.checked)}/>
        接收后自动更新 {account}，清单减少或练度缺失时先确认
      </label>}
      {error&&<p role="alert">{error}</p>}
    </div>
    {busy?<button className="button" disabled={!loginId} onClick={()=>{void cancel(loginId);finish()}}>
      <X size={15}/>停止接收</button>:
      <button className="button primary" disabled={!account||!info?.installed||disabled} onClick={()=>void start()}>
        <ExternalLink size={15}/>复制路径并打开工具</button>}
    {busy&&savePath&&<div className="bx-export-path">
      <div className="bx-tools">
        <input aria-label="本次接收路径" readOnly value={savePath} onFocus={e=>e.target.select()}/>
        <button className="button" onClick={()=>void copyPath(savePath)}><Clipboard size={15}/>重新复制</button>
      </div>
      <small role="status">{copied?'路径已复制。':'请手动复制上方路径。'}{loginId?'等待保存，接收路径 10 分钟内有效。':'正在打开工具…'}</small>
    </div>}
    <small>只接收本次指定文件，读取后删除临时 JSON。如需保留原件，请在工具里另存一份，勿转发。停止接收不会关闭原版工具。</small>
  </section>;
}
