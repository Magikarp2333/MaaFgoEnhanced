import {useEffect,useRef,useState} from 'react';
import {CheckCircle2,Eye,FlaskConical,RefreshCw,Save,ShieldCheck,TriangleAlert} from 'lucide-react';
import {api,ApiError} from './api';
import {Modal} from './EditorModal';
import {changeEndpoint,changeProfile,readVisionSettings,selectedProfile,visionIssue,visionLimits,visionReport,visionTarget,visionTestIssue} from './visionSettings';
import type {VisionConfig,VisionSettings,VisionTest} from './visionSettings';
import './visionDialog.css';

type Action='load'|'save'|'test';
const networks={local:'本机',lan:'局域网 HTTP',https:'远程 HTTPS'};

function failure(action:Action,error:unknown) {
  if(error instanceof ApiError) {
    if(error.code==='project_mismatch'||error.status===403)return '会话或安装目录已改变。请关闭对话框，从当前工坊重新连接。';
    if(error.status===409)return '设置已在其他窗口更改，请重新读取后核对。';
    if(error.status===404)return '当前工坊服务暂不支持 AI 视觉，请更新并重启工坊。';
    if(error.status===429)return '测试请求过于频繁，请稍后重试。';
    if(error.status===422||error.status===400)return '请核对接口地址、模型名称、授权和调用限制。';
  }
  if(action==='test')return '无法确认测试结果，请检查工坊连接和模型服务。';
  return action==='save'?'无法确认保存结果，请重新读取设置。':'无法读取本机视觉配置，请检查工坊连接或配置文件。';
}

function Result({result}:{result:VisionTest}) {
  const tokens=result.usage?.total_tokens;
  const ok=result.ok&&result.connected&&result.parsed&&result.matched===5&&result.total===5;
  return <div role="status" className={'vision-result '+(ok?'pass':'fail')}>
    {ok?<CheckCircle2 size={18}/>:<TriangleAlert size={18}/>}
    <div>{visionReport(result)}
      <small>{result.parsed&&Number.isInteger(result.matched)&&result.total===5&&
        <span>匹配 {result.matched} / 5</span>}
        {Number.isFinite(result.latencyMs)&&<span>耗时 {Math.round(result.latencyMs)} ms</span>}
        {typeof tokens==='number'&&Number.isSafeInteger(tokens)&&<span>{tokens} tokens</span>}
      </small>
    </div>
  </div>
}

export function VisionDialog({onClose}:{onClose:()=>void}) {
  const [saved,setSaved]=useState<VisionSettings>();
  const [config,setConfig]=useState<VisionConfig>();
  const [active,setActive]=useState<Action|null>('load');
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const [result,setResult]=useState<VisionTest>();
  const current=useRef<AbortController|null>(null);

  async function request(action:Action) {
    current.current?.abort();
    const controller=current.current=new AbortController();
    setActive(action);setError('');setNotice('');setResult(undefined);
    const timeout=window.setTimeout(()=>controller.abort(),action==='test'?35000:12000);
    try {
      const response=await api(action==='test'?'/vision/test':'/vision',action==='load'?'GET':'POST',
        action==='load'?undefined:{revision:saved?.revision,config},controller.signal);
      if(current.current!==controller)return;
      if(action==='test') {
        if(typeof response?.ok!=='boolean'||typeof response?.connected!=='boolean'||typeof response?.parsed!=='boolean')throw new Error();
        setResult(response);
      } else {
        const settings=readVisionSettings(response);
        setSaved(settings);setConfig(settings.config);
        if(action==='save')setNotice(settings.config.enabled?'已保存，从下一场普通战斗开始生效。':'设置已保存，实战兜底已关闭。');
      }
    } catch(e) {
      if(current.current===controller)setError(failure(action,e));
    } finally {
      window.clearTimeout(timeout);
      if(current.current===controller){current.current=null;setActive(null)}
    }
  }
  useEffect(()=>{
    void request('load');
    return ()=>{current.current?.abort();current.current=null};
  },[]);
  function edit(patch:Partial<VisionConfig>) {
    setConfig(c=>c&&{...c,...patch});setResult(undefined);setError('');setNotice('');
  }

  const busy=active!==null;
  const dirty=config&&saved&&JSON.stringify(config)!==JSON.stringify(saved.config);
  const profiles=saved?.profiles??[];
  const opencode=config?.provider==='opencode';
  const profile=config&&selectedProfile(config,profiles);
  const target=config&&!opencode&&visionTarget(config.endpoint);
  const needsKey=config?.use_env_key&&!saved?.keyAvailable;
  const issue=config&&(visionIssue(config,profiles)||(config.enabled&&needsKey?'未检测到环境密钥。请先关闭实战兜底以保存草稿，或配置密钥并重启工坊。':''));
  const testIssue=config&&saved&&visionTestIssue(config,saved);

  return <Modal title="AI 视觉兜底" onClose={onClose} closeDisabled={active==='save'}>
    <div className="vision-body" aria-busy={busy}>
      {active==='load'&&<div role="status">正在读取本机设置…</div>}
      {error&&<div role="alert" className="vision-error">{error}
        <button className="button" disabled={busy} onClick={()=>void request('load')}><RefreshCw size={14}/>重新读取</button>
      </div>}
      {config&&saved&&<fieldset className="vision-form" disabled={busy}>
        <div className="vision-head">
          <div><strong><Eye size={17}/>实战视觉兜底</strong>
            <p>仅用于桌面端普通战斗。启用后，识别不确定时会把游戏画面发给所选模型。严格 BOX 周回不调用。</p></div>
          <label className="vision-toggle">
            <input type="checkbox" role="switch" aria-label="实战视觉兜底" checked={config.enabled} onChange={e=>edit({enabled:e.target.checked})}/>
            <span>{config.enabled?'开启':'关闭'}</span>
          </label>
        </div>
        <div className="vision-section">
          <div className="vision-title"><strong>模型连接</strong><small>{opencode?'OpenCode 已有连接':'OpenAI 兼容接口'}</small></div>
          {(saved.profiles||opencode)&&<select className="vision-profile" aria-label="选择模型连接"
            value={opencode?(profile?String(profiles.indexOf(profile)):'missing'):'manual'}
            onChange={e=>edit(changeProfile(config,e.target.value==='manual'?undefined:profiles[Number(e.target.value)]))}>
            <option value="manual">手动填写接口和模型</option>
            {opencode&&!profile&&<option value="missing" disabled>原 OpenCode 连接不可用</option>}
            {profiles.length>0?<optgroup label="OpenCode 已有连接">
              {profiles.map((item,i)=><option key={item.id} value={String(i)}>OpenCode · {item.model} · {networks[item.network]}</option>)}
            </optgroup>:<option disabled>未发现可用的 OpenCode 连接</option>}
          </select>}
          {opencode?profile&&<>
            <p className="vision-key"><ShieldCheck size={15}/><span>仅使用此模型在 OpenCode 中已有的地址和认证。首次响应较慢时可调高超时。</span></p>
            {profile.network==='lan'&&<p className="vision-warning">局域网 HTTP，传输未加密，仅信任的网络使用。</p>}
            {profile.network!=='local'&&<label className="vision-check remote">
              <input type="checkbox" checked={config.allow_remote} onChange={e=>edit({allow_remote:e.target.checked})}/>
              <span>允许向 OpenCode 的 <b>{profile.model}</b> 服务发送图像，可能产生费用</span>
            </label>}
          </>:<>
          <div className="vision-fields">
            <label>接口地址<input type="url" spellCheck={false} autoComplete="off" autoCapitalize="off" placeholder="http://127.0.0.1:8000/v1/chat/completions"
              value={config.endpoint} onChange={e=>edit(changeEndpoint(config,e.target.value))}/></label>
            <label>模型名称<input spellCheck={false} autoComplete="off" autoCapitalize="off" placeholder="服务中的模型 ID"
              value={config.model} onChange={e=>edit({model:e.target.value})}/></label>
          </div>
          {target&&!target.local&&<label className="vision-check remote">
            <input type="checkbox" checked={config.allow_remote} onChange={e=>edit({allow_remote:e.target.checked})}/>
            <span>允许向远程服务 <b>{target.host}</b> 发送图像，可能产生费用</span>
          </label>}
          <label className="vision-check">
            <input type="checkbox" checked={config.use_env_key} disabled={!target} onChange={e=>edit({use_env_key:e.target.checked})}/>
            <span>向{target?<b> {target.host} </b>:'此接口'}发送环境密钥</span>
          </label>
          <p className="vision-key"><ShieldCheck size={15}/><span>工坊进程{saved.keyAvailable?'已':'未'}检测到 <code>MAAFGO_VISION_API_KEY</code>。更改地址会清除远程和密钥授权。</span></p>
          </>}
        </div>
        <div className="vision-section">
          <div className="vision-title"><strong>实战调用限制</strong><small>仅对当前安装目录生效</small></div>
          <div className="vision-limits">{visionLimits.map(([key,label,min,max,step])=>
            <label key={key}>{label}
              <input type="number" min={min} max={max} step={step} value={Number.isFinite(config[key])?config[key]:''}
                onChange={e=>edit({[key]:e.target.valueAsNumber})}/>
              <small>{min} – {max}</small>
            </label>)}</div>
        </div>
        <div className="vision-test">
          <div><strong>合成图试连</strong><p>只发送随机生成的五张色卡，不读取游戏截图。测试不会保存设置或启用实战。</p></div>
          <button className="button" disabled={!!issue||!!testIssue} onClick={()=>void request('test')}>
            <FlaskConical size={16}/>{active==='test'?'正在测试…':'测试连接'}
          </button>
        </div>
        {issue?<p className="vision-warning" role="alert">{issue}</p>:testIssue&&<p className="vision-hint">{testIssue}</p>}
        {active==='test'&&<p role="status" className="vision-hint">正在等待模型识别色卡…</p>}
        {result&&<Result result={result}/>}
        {notice&&<p role="status" className="vision-saved">{notice}</p>}
      </fieldset>}
    </div>
    <div className="vision-footer">
      <small>{dirty?'有未保存的更改':saved?.config.enabled?'实战兜底已开启':saved?'实战兜底已关闭':''}</small>
      <button className="button" disabled={active==='save'} onClick={onClose}>{dirty?'放弃更改':'关闭'}</button>
      <button className="button primary" disabled={!dirty||!!issue||busy} onClick={()=>void request('save')}>
        <Save size={16}/>{active==='save'?'正在保存…':'保存设置'}
      </button>
    </div>
  </Modal>
}
