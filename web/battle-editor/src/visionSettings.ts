export type VisionConfig = {
  enabled:boolean;
  provider:'openai_compatible'|'opencode';
  endpoint:string;
  model:string;
  timeout_s:number;
  min_confidence:number;
  max_calls_per_turn:number;
  max_calls_per_battle:number;
  allow_remote:boolean;
  use_env_key:boolean;
};

export type VisionProfile = {id:string; model:string; network:'local'|'lan'|'https'};
export type VisionSettings = {config:VisionConfig; revision:string; keyAvailable:boolean; configured:boolean; profiles?:VisionProfile[]};
export type VisionTest = {
  ok:boolean; connected:boolean; parsed:boolean; latencyMs:number; matched:number; total:number;
  message?:string;
  usage?:{prompt_tokens?:number; completion_tokens?:number; total_tokens?:number};
};

export const visionLimits = [
  ['timeout_s','超时（秒）',.1,30,'any'],
  ['min_confidence','最低置信度',.90,1,'any'],
  ['max_calls_per_turn','每回合上限',1,4,1],
  ['max_calls_per_battle','每场上限',1,20,1],
] as const;

export function visionTarget(endpoint:string) {
  if(endpoint.length>2048||/[^\x21-\x7e]|[\\?#]/.test(endpoint))return null;
  // Check the entered host too. URL would normalize shortcuts such as 127.1 to 127.0.0.1.
  const authority = /^https?:\/\/([^/]+)/i.exec(endpoint)?.[1];
  if(!authority||/[@%]/.test(authority))return null;
  try {
    const url = new URL(endpoint);
    const local = /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/i.test(authority);
    if(url.port==='0'||authority.endsWith(':')||(!local&&url.protocol!=='https:'))return null;
    return {local,host:url.host};
  } catch {return null}
}

export function changeEndpoint(config:VisionConfig, endpoint:string):VisionConfig {
  return {...config,endpoint,allow_remote:false,use_env_key:false};
}

export function changeProfile(config:VisionConfig, profile?:VisionProfile):VisionConfig {
  return {...config,provider:profile?'opencode':'openai_compatible',endpoint:profile?.id??'',model:profile?.model??'',
    timeout_s:profile?12:config.timeout_s,allow_remote:false,use_env_key:false};
}

export function selectedProfile(config:VisionConfig, profiles:VisionProfile[] = []) {
  return config.provider==='opencode'?profiles.find(p=>p.id===config.endpoint&&p.model===config.model):undefined;
}

export function visionIssue(config:VisionConfig, profiles?:VisionProfile[]) {
  for(const [key,label,min,max,step] of visionLimits) {
    const value = config[key];
    if(!Number.isFinite(value)||value<min||value>max||(step===1&&!Number.isInteger(value))) {
      return label+'须为 '+min+' 至 '+max+(step===1?' 的整数。':' 之间的数值。');
    }
  }
  if(config.provider==='opencode') {
    const profile=selectedProfile(config,profiles);
    if(!profile||config.use_env_key)return '已保存的 OpenCode 连接失效。请重新选择模型或切换为手动填写。';
    if(profile.network!=='local'&&!config.allow_remote)return '请先确认允许向所选 OpenCode 服务发送图像。';
    return '';
  }
  if(!config.endpoint&&!config.model&&!config.enabled&&!config.use_env_key&&!config.allow_remote)return '';
  const target = visionTarget(config.endpoint);
  if(!target)return '请输入完整接口地址。本机支持 HTTP，远程只允许 HTTPS。请勿在地址中附加凭据、查询参数或片段。';
  if(!target.local&&!config.allow_remote)return '请确认允许向此远程地址发送图像，或改用本机地址。';
  if(!config.model.trim())return '请填写模型名称。';
  return '';
}

export function readVisionSettings(value:VisionSettings):VisionSettings {
  const {config,revision,keyAvailable,configured} = value;
  const {enabled,provider,endpoint,model,timeout_s,min_confidence,max_calls_per_turn,max_calls_per_battle,allow_remote,use_env_key} = config;
  if(typeof revision!=='string'||!['openai_compatible','opencode'].includes(provider)||typeof endpoint!=='string'||typeof model!=='string'||
    [keyAvailable,configured,enabled,allow_remote,use_env_key].some(v=>typeof v!=='boolean')||
    visionLimits.some(([key])=>!Number.isFinite(config[key]))||(provider==='openai_compatible'&&endpoint&&!visionTarget(endpoint)))throw new Error('invalid settings');
  const result:VisionSettings={revision,keyAvailable,configured,config:{enabled,provider,endpoint,model,timeout_s,min_confidence,max_calls_per_turn,max_calls_per_battle,allow_remote,use_env_key:provider==='openai_compatible'&&use_env_key}};
  if(Array.isArray(value.profiles)) {
    result.profiles=value.profiles.filter(p=>p&&typeof p.id==='string'&&p.id&&typeof p.model==='string'&&p.model.trim()&&
      ['local','lan','https'].includes(p.network)).map(({id,model,network})=>({id,model,network}));
  }
  return result;
}

export function visionTestIssue(config:VisionConfig, saved:VisionSettings) {
  if(config.provider==='opencode')return visionIssue(config,saved.profiles);
  if(!config.endpoint||!config.model.trim())return '填写接口地址和模型名称后即可测试。';
  if(config.use_env_key) {
    if(!saved.keyAvailable)return '工坊进程未读取到环境密钥，请配置后重启，或取消勾选。';
    if(saved.config.provider!==config.provider||!saved.config.use_env_key||config.endpoint!==saved.config.endpoint)return '使用环境密钥测试前，请先保存此地址及密钥授权。';
  }
  return '';
}

export function visionReport(value:VisionTest) {
  if(value.ok&&value.parsed&&value.connected&&value.matched===5&&value.total===5)return '连接成功，五张色卡全部匹配。';
  if(value.message==='视觉测试超时。')return '视觉测试超时。请检查服务状态或调高超时。';
  const status=typeof value.message==='string'&&/^视觉服务返回 HTTP ([1-5]\d\d)。$/.exec(value.message);
  if(status)return '视觉服务返回 HTTP '+status[1]+'，请核对所选模型和连接授权。';
  if(!value.connected)return '未连接到模型。请检查服务、接口地址、授权与超时设置。';
  if(!value.parsed)return '已连接，未能解析视觉结果。请检查模型是否支持图片和 JSON 输出。';
  if(value.matched===5&&value.total===5)return '五张色卡全部匹配，但置信度未达要求。';
  return '已解析结果，色卡匹配未通过。请核对所选模型的图像识别能力。';
}
