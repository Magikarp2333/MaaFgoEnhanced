import test from 'node:test';
import assert from 'node:assert/strict';
import {boxTransfer} from './boxTransfer';
import {changeEndpoint,changeProfile,readVisionSettings,selectedProfile,visionIssue,visionReport,visionTarget,visionTestIssue} from './visionSettings';
import type {VisionConfig,VisionProfile,VisionSettings} from './visionSettings';

const vision:VisionConfig={enabled:false,provider:'openai_compatible',endpoint:'http://127.0.0.1:8000/v1/chat/completions',
 model:'local-model',allow_remote:false,use_env_key:false,timeout_s:6,max_calls_per_turn:1,max_calls_per_battle:4,min_confidence:.95};
const savedVision:VisionSettings={config:vision,revision:'1',keyAvailable:true,configured:true};

test('OpenCode connections only send the selected opaque reference and reset grants on each change',()=>{
 const profiles:VisionProfile[]=[{id:'p1',model:'hy4-flash',network:'lan'},{id:'p2',model:'test',network:'https'},{id:'p3',model:'offline',network:'local'}];
 const saved=readVisionSettings({...savedVision,profiles});
 assert.equal(selectedProfile(saved.config,profiles),undefined);
 const lan=changeProfile({...vision,use_env_key:true,allow_remote:true},profiles[0]);
 assert.equal(lan.provider,'opencode');assert.equal(lan.endpoint,'p1');assert.equal(lan.model,'hy4-flash');
 assert.equal(lan.use_env_key,false);assert.equal(lan.allow_remote,false);assert.equal(lan.timeout_s,12);
 assert.ok(visionIssue(lan,profiles));assert.ok(visionTestIssue(lan,saved));
 const trusted={...lan,allow_remote:true};
 assert.equal(visionTestIssue(trusted,saved),'');
 const remote=changeProfile(trusted,profiles[1]);
 assert.equal(remote.allow_remote,false);assert.ok(visionTestIssue(remote,saved));
 assert.equal(visionTestIssue(changeProfile(trusted,profiles[2]),saved),'');
 const manual=changeProfile(trusted);
 assert.equal(manual.provider,'openai_compatible');assert.equal(manual.endpoint,'');assert.equal(manual.allow_remote,false);
});

test('missing or changed OpenCode references cannot silently switch to another connection',()=>{
 const profile:VisionProfile={id:'p1',model:'demo',network:'local'};
 const config=changeProfile(vision,profile);
 const saved=readVisionSettings({...savedVision,config,profiles:[]});
 assert.match(visionIssue(saved.config,saved.profiles),/重新选择/);
 assert.ok(visionTestIssue(config,{...saved,profiles:[{...profile,model:'other'}]}));
 assert.ok(visionIssue({...config,use_env_key:true},[profile]));
 const unsafe={...profile,url:'http://secret.test',api_key:'sensitive'};
 assert.deepEqual(readVisionSettings({...saved,profiles:[unsafe]}).profiles,[profile]);
});

test('vision endpoints require explicit remote HTTPS and lose both grants on edit',()=>{
 for(const value of ['http://localhost:3000/v1','https://127.0.0.1/chat','http://[::1]:5000/api'])assert.equal(visionTarget(value)?.local,true);
 for(const value of ['http://127.1/v1','http://remote.test/v1','https://u:p@remote.test/api','ftp://localhost/api','https://remote.test/path?key=test',
  'https://remote.test/api#frag','https://remote.test/a b','http://localhost:0/chat','https://remote.test:65536','http://localhost\\path']) {
  assert.equal(visionTarget(value),null,value);
 }
 const endpoint='https://remote.test/v1/chat/completions';
 assert.match(visionIssue({...vision,endpoint}),/允许/);
 const remote={...vision,endpoint,allow_remote:true,use_env_key:true};
 assert.equal(visionIssue(remote),'');
 assert.deepEqual(changeEndpoint(remote,vision.endpoint),vision);
});

test('vision drafts allow disabled tests, and require an already bound address for environment credentials',()=>{
 assert.equal(visionIssue({...vision,endpoint:'',model:''}),'');
 assert.equal(visionTestIssue(vision,savedVision),'');
 const key={...vision,use_env_key:true};
 assert.match(visionTestIssue(key,savedVision),/先保存/);
 assert.match(visionTestIssue(key,{...savedVision,config:key,keyAvailable:false}),/环境密钥/);
 assert.match(visionTestIssue({...key,endpoint:key.endpoint+'/different'},{...savedVision,config:key}),/先保存/);
 assert.equal(visionTestIssue(key,{...savedVision,config:key}),'');
 const extra={...savedVision,config:{...vision,api_key:'sensitive'}};
 assert.deepEqual(readVisionSettings(extra),savedVision);
});

test('vision numerical limits and test diagnostics reject unreliable input',()=>{
 for(const invalid of [{timeout_s:0},{timeout_s:31},{min_confidence:.89},{min_confidence:NaN},
   {max_calls_per_turn:1.5},{max_calls_per_turn:5},{max_calls_per_battle:0},{max_calls_per_battle:21}]) {
   assert.ok(visionIssue({...vision,...invalid}));
 }
 assert.equal(visionIssue({...vision,timeout_s:.1,min_confidence:1,max_calls_per_turn:4,max_calls_per_battle:20}),'');
 const report={ok:true,connected:true,parsed:true,matched:5,total:5,latencyMs:20,message:'sensitive'};
 assert.match(visionReport(report),/全部匹配/);
 assert.match(visionReport({...report,ok:false}),/置信度/);
 assert.match(visionReport({...report,ok:false,message:'视觉服务返回 HTTP 401。'}),/HTTP 401/);
 assert.match(visionReport({...report,ok:false,message:'视觉测试超时。'}),/超时/);
 assert.match(visionReport({...report,matched:4}),/未通过/);
 assert.doesNotMatch(visionReport({...report,ok:false,connected:false}),/sensitive/);
});

type ApiModule=typeof import('./api');
const firstProject='a'.repeat(64),secondProject='b'.repeat(64);
const health=(changes:Record<string,unknown>={})=>({service:'maafgo-battle-editor',protocolVersion:1,projectId:firstProject,...changes});
const json=(value:unknown,status=200)=>new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json'}});
let moduleNumber=0;

async function withAPI(search:string|undefined,run:(api:ApiModule)=>Promise<void>){
 const originalFetch=globalThis.fetch,originalWindow=Object.getOwnPropertyDescriptor(globalThis,'window');
 if(search===undefined)Reflect.deleteProperty(globalThis,'window');
 else Object.defineProperty(globalThis,'window',{configurable:true,value:{location:{search}}});
 try{await run(await import(new URL(`./api.ts?project-binding-test=${++moduleNumber}`,import.meta.url).href));}
 finally{globalThis.fetch=originalFetch;if(originalWindow)Object.defineProperty(globalThis,'window',originalWindow);else Reflect.deleteProperty(globalThis,'window');}
}

test('Box paste passes original JSON bytes to preview and never opens text paths',async()=>{
 const text='  { "name":"模拟账号", "n":1, "n":2 }\n';
 const paste=(value:string)=>boxTransfer({files:[],getData:type=>type==='text/plain'?value:''});
 const blob=paste(text);
 assert.equal(blob.type,'application/json');
 assert.equal(await blob.text(),text); // Duplicate keys must still reach the strict server parser.
 for(const invalid of ['','password','C:\\Downloads\\Box.json','https://example.org/export.json']){
  assert.throws(()=>paste(invalid),/完整的 JSON/);
 }
});

test('Box paste and drop take one exported file in preference to clipboard text',()=>{
 const file=new File(['fixture'],'Box.JSON.GZ',{type:'application/gzip'});
 const read=(...files:File[])=>boxTransfer({files,getData:()=>assert.fail('unexpected read')});
 assert.equal(read(file),file);
 assert.throws(()=>read(file,file),/一个文件/);
 assert.throws(()=>read(new File(['fixture'],'shot.png')),/JSON、TXT/);
});

test('Box JSON previews keep the file on the bound editor and separate replacement from fill',async()=>{
 await withAPI(`?project=${firstProject}`,async api=>{
  const uploads:string[]=[];
  const sample=new Blob(['fixture'],{type:'application/x-gzip'});
  globalThis.fetch=async(path,options)=>{
   if(path==='/health')return json(health());
   if(path==='/api/session')return json({token:'first-token',projectId:firstProject});
   assert.equal(options?.body,sample);
   assert.equal(options?.redirect,'error');
   assert.equal(options?.credentials,'same-origin');
   const headers=options?.headers as Record<string,string>;
   assert.equal(headers['Content-Type'],'application/gzip');
   assert.equal(headers['X-Editor-Project'],firstProject);
   assert.equal(headers['X-Editor-Token'],'first-token');
   uploads.push(String(path));
   return json({previewId:'fixture'});
  };
  await api.session();
  await api.previewBoxLogin(sample,'snapshot');
  await api.previewBoxLogin(sample);
  await assert.rejects(api.previewBoxLogin(new Blob([]),'snapshot'),/64 MiB/);
  assert.deepEqual(uploads,['/api/box/snapshot-preview','/api/box/import-preview']);
 });
});

test('launcher project binding is carried by session, JSON, image and PNG requests',async()=>{
 await withAPI(`?project=${firstProject}`,async api=>{
  const requests:{path:string;options:RequestInit|undefined}[]=[];
  const controller=new AbortController(),image=new Blob(['image'],{type:'image/png'});
  globalThis.fetch=async(path,options)=>{
   requests.push({path:String(path),options});
   if(path==='/health'){assert.equal(options?.cache,'no-store');return json(health());}
   const headers=options?.headers as Record<string,string>;
   assert.equal(headers['X-Editor-Project'],firstProject);
   assert.equal(options?.credentials,'same-origin');
   if(path==='/api/session'){assert.equal(headers['X-Editor-Token'],undefined);return json({token:'first-token',projectId:firstProject});}
   assert.equal(headers['X-Editor-Token'],'first-token');
   assert.equal(options?.signal,controller.signal);
   if(path==='/api/import-image'){assert.equal(options?.body,image);assert.equal(headers['Content-Type'],'image/png');return json({imported:true});}
   if(path==='/api/np-card?svtId=100100')return new Response('png',{headers:{'Content-Type':'image/png','X-Editor-Card-Portrait-Source':'preview-default'}});
   assert.equal(path,'/api/drafts/test');assert.equal(options?.method,'PUT');
   assert.deepEqual(JSON.parse(String(options?.body)),{data:{keep:null}});
   return json({saved:true});
  };
  await api.session();
  assert.deepEqual(await api.api('/drafts/test','PUT',{data:{keep:null}},controller.signal),{saved:true});
  assert.deepEqual(await api.apiImage(image,'image/png',controller.signal),{imported:true});
  const preview=await api.apiPNG('/api/np-card?svtId=100100',controller.signal);
  assert.equal(preview.blob.size,3);assert.equal(preview.portraitSource,'preview-default');
  assert.deepEqual(requests.map(r=>r.path),['/health','/api/session','/api/drafts/test','/api/import-image','/api/np-card?svtId=100100']);
 });
});

test('deletion submits the displayed file and version once and verifies the reply',async()=>{
 await withAPI('',async api=>{
  const name='中文 方案.json',expectedHash='e'.repeat(64);
  const calls:RequestInit[]=[];
  let reply=()=>json({name,libraryWarning:'收藏记录未更新'});
  globalThis.fetch=async(path,options)=>{
   assert.equal(path,'/api/library/delete');
   calls.push(options!);
   return reply();
  };
  assert.deepEqual(await api.apiDeleteBattle(name,expectedHash),{name,libraryWarning:'收藏记录未更新'});
  assert.equal(calls[0].method,'POST');
  assert.deepEqual(JSON.parse(String(calls[0].body)),{name,expectedHash});
  reply=()=>json({name:'同名队伍.json'});
  await assert.rejects(api.apiDeleteBattle(name,expectedHash),/无法确认删除结果/);
  reply=()=>json({error:{code:'file_conflict',message:'文件已变化'}},409);
  await assert.rejects(api.apiDeleteBattle(name,expectedHash),/文件已变化/);
  reply=()=>json({error:{code:'not_found'}},404);
  await assert.rejects(api.apiDeleteBattle(name,expectedHash),/不支持删除方案/);
  reply=()=>{throw new TypeError('Failed to fetch');};
  await assert.rejects(api.apiDeleteBattle(name,expectedHash),/无法确认删除结果/);
  assert.equal(calls.length,5,'a lost response must not trigger a second deletion');
 });
});

test('draft deletion only targets the selected draft ID and hash and checks the response ID',async()=>{
 await withAPI('',async api=>{
  const id='window-a',expectedHash='b'.repeat(64);
  let reply=()=>json({id});
  globalThis.fetch=async(path,options)=>{
   assert.equal(path,'/api/library/delete-draft');
   assert.equal(options?.method,'POST');
   assert.deepEqual(JSON.parse(String(options?.body)),{id,expectedHash});
   return reply();
  };
  assert.deepEqual(await api.apiDeleteDraft(id,expectedHash),{id});
  reply=()=>json({name:id});
  await assert.rejects(api.apiDeleteDraft(id,expectedHash),/无法确认删除结果/);
  reply=()=>json({id:'window-b'});
  await assert.rejects(api.apiDeleteDraft(id,expectedHash),/无法确认删除结果/);
  reply=()=>json({error:{code:'file_conflict',message:'草稿已更新'}},409);
  await assert.rejects(api.apiDeleteDraft(id,expectedHash),/草稿已更新/);
 });
});

test('direct opening pins first health identity and reconnects only to the same installation',async()=>{
 await withAPI('',async api=>{
  let currentProject=firstProject,sessionCount=0;
  globalThis.fetch=async(path,options)=>{
   if(path==='/health')return json(health({projectId:currentProject}));
   const headers=options?.headers as Record<string,string>;
   assert.equal(headers['X-Editor-Project'],firstProject);
   if(path==='/api/session'){sessionCount++;assert.equal(headers['X-Editor-Token'],undefined);return json({token:`token-${sessionCount}`});}
   assert.equal(path,'/api/heartbeat');assert.equal(headers['X-Editor-Token'],undefined);return json({ok:true});
  };
  // Old compatible backends need not include projectId in their session response.
  assert.equal((await api.session()).token,'token-1');
  assert.equal((await api.session()).token,'token-2');
  currentProject=secondProject;
  await assert.rejects(api.session(),error=>error instanceof api.ApiError&&error.code==='project_mismatch'&&error.status===409);
  assert.equal(sessionCount,2,'cross-project reconnect must never acquire a new session');
  await api.api('/heartbeat','POST',{});
  currentProject=firstProject;
  assert.equal((await api.session()).token,'token-3');
 });
});

test('launcher URL rejects a different installation before requesting its token',async()=>{
 await withAPI(`?project=${firstProject}`,async api=>{
  const paths:string[]=[];
  globalThis.fetch=async path=>{paths.push(String(path));return json(health({projectId:secondProject}));};
  await assert.rejects(api.session(),error=>error instanceof api.ApiError&&error.code==='project_mismatch'&&/旧页面/.test(error.message));
  assert.deepEqual(paths,['/health']);
 });
});

test('invalid or ambiguous project parameters never contact a backend',async()=>{
 for(const search of ['?project=','?project=wrong',`?project=${firstProject.toUpperCase()}`,`?project=${firstProject}&project=${secondProject}`]){
  await withAPI(search,async api=>{
   let requests=0;globalThis.fetch=async()=>{requests++;throw new Error('must not fetch');};
   await assert.rejects(api.session(),error=>error instanceof api.ApiError&&error.code==='invalid_project');
   assert.equal(requests,0);
  });
 }
});

test('unrelated, incompatible or malformed health responses cannot establish a session',async()=>{
 for(const value of [health({service:'other'}),health({protocolVersion:2}),health({projectId:undefined}),health({projectId:'wrong'}),null]){
  await withAPI('',async api=>{
   const paths:string[]=[];globalThis.fetch=async path=>{paths.push(String(path));return json(value);};
   await assert.rejects(api.session(),error=>error instanceof api.ApiError&&error.code==='invalid_health');
   assert.deepEqual(paths,['/health']);
  });
 }
 await withAPI('',async api=>{
  globalThis.fetch=async()=>new Response('<html>unrelated</html>');
  await assert.rejects(api.session(),error=>error instanceof api.ApiError&&error.code==='invalid_health');
 });
});

test('a failed session response never installs its token or changes the pinned project',async()=>{
 await withAPI('',async api=>{
  let response:unknown={token:'wrong-project-token',projectId:secondProject};
  globalThis.fetch=async(path,options)=>{
   if(path==='/health')return json(health());
   assert.equal((options?.headers as Record<string,string>)['X-Editor-Project'],firstProject);
   assert.equal((options?.headers as Record<string,string>)['X-Editor-Token'],undefined);
   if(path==='/api/session')return json(response);
   return json({ok:true});
  };
  await assert.rejects(api.session(),error=>error instanceof api.ApiError&&error.code==='project_mismatch');
  await api.api('/heartbeat','POST',{});
  for(const invalid of [null,[],{token:''},{token:123}]){
   response=invalid;
   await assert.rejects(api.session(),error=>error instanceof api.ApiError&&error.code==='invalid_session');
   await api.api('/heartbeat','POST',{});
  }
 });
});

test('session handshake also works without a browser window global',async()=>{
 await withAPI(undefined,async api=>{
  globalThis.fetch=async path=>path==='/health'?json(health()):json({token:'node-test'});
  assert.equal((await api.session()).token,'node-test');
 });
});

test('support extension upload sends ZIP bytes to the bound authenticated installation',async()=>{
 await withAPI(`?project=${firstProject}`,async api=>{
  const archive=new Blob(['PK archive bytes'],{type:'application/octet-stream'}),controller=new AbortController();
  const paths:string[]=[];
  globalThis.fetch=async(path,options)=>{
   paths.push(String(path));
   if(path==='/health')return json(health());
   if(path==='/api/session')return json({token:'extension-token',projectId:firstProject});
   if(path==='/api/heartbeat'){
    assert.equal(options?.method,'POST');assert.equal(options?.body,'{}');assert.equal(options?.signal,controller.signal);
    assert.deepEqual(options?.headers,{'Content-Type':'application/json','X-Editor-Project':firstProject,'X-Editor-Token':'extension-token'});
    return json({ok:true});
   }
   assert.equal(path,'/api/support-ce/install');
   assert.equal(options?.method,'POST');assert.equal(options?.credentials,'same-origin');
   assert.equal(options?.body,archive);assert.equal(options?.signal,controller.signal);
   assert.deepEqual(options?.headers,{'Content-Type':'application/zip','X-Editor-Project':firstProject,'X-Editor-Token':'extension-token'});
   return json({installed:1110,name:'助战礼装扩展',version:'2026-11-06'});
  };
  await api.session();
  assert.deepEqual(await api.apiSupportCE(archive,controller.signal),{installed:1110,name:'助战礼装扩展',version:'2026-11-06'});
  assert.deepEqual(paths,['/health','/api/session','/api/heartbeat','/api/support-ce/install']);
 });
});

test('capture import sends the raw file to the bound session and rejects redirects',async()=>{
 await withAPI(`?project=${firstProject}`,async api=>{
  const capture=new File([new Uint8Array([0x1f,0x8b,0x08,0])],'response_body.txt',{type:'text/plain'}),controller=new AbortController(),paths:string[]=[];
  const response={inventory:{servants:{available:true,count:2},equips:{available:true,count:3}},imported:{region:'JP',servants:2,equips:3,bondKnown:2}};
  globalThis.fetch=async(path,options)=>{
   paths.push(String(path));
   if(path==='/health')return json(health());
   if(path==='/api/session')return json({token:'inventory-token',projectId:firstProject});
   assert.deepEqual(options?.headers,{'Content-Type':'application/json','X-Editor-Project':firstProject,'X-Editor-Token':'inventory-token'});
   assert.equal(options?.method,'POST');assert.equal(options?.credentials,'same-origin');assert.equal(options?.signal,controller.signal);
   if(path==='/api/heartbeat'){assert.equal(options?.body,'{}');return json({ok:true,bondInventoryImport:true});}
   assert.equal(path,'/api/bond/import-inventory');assert.equal(options?.body,capture);assert.equal(options?.redirect,'error');
   return json(response);
  };
  await api.session();
  assert.deepEqual(await api.apiBondInventory(capture,controller.signal),response);
  assert.deepEqual(paths,['/health','/api/session','/api/heartbeat','/api/bond/import-inventory']);
 });
});

test('TXT and Gzip captures are uploaded byte-for-byte with the bound session',async()=>{
 await withAPI('',async api=>{
  for(const type of ['text/plain','application/gzip','application/x-gzip']){
   const file=new Blob([new Uint8Array([31,139,0,255])],{type});
   let received=false;
   globalThis.fetch=async(path,options)=>{
    if(path==='/health')return json(health());
    if(path==='/api/session')return json({token:'fixture',projectId:firstProject});
    if(path==='/api/heartbeat')return json({ok:true,bondInventoryImport:true});
    assert.equal(path,'/api/bond/import-inventory');
    assert.equal(new Headers(options?.headers).get('Content-Type'),type==='text/plain'?'application/json':'application/gzip');
    assert.equal(options?.body,file);
    received=true;
    return json({inventory:{servants:{available:true},equips:{available:true}},imported:{servants:1,equips:1,bondKnown:1}});
   };
   await api.session();await api.apiBondInventory(file);assert.ok(received);
  }
 });
});

test('failed capture preflight never transfers the file, and invalid responses cannot claim success',async()=>{
 await withAPI('',async api=>{
  const capture=new Blob(['{}']);
  const paths:string[]=[];
  globalThis.fetch=async path=>{paths.push(String(path));return json({error:{code:'invalid_token',message:'old session'}},403);};
  await assert.rejects(api.apiBondInventory(capture),/抓包尚未导入/);
  assert.deepEqual(paths,['/api/heartbeat']);
  const message='请选择完整的登录抓包 JSON 后重试。';
  globalThis.fetch=async path=>path==='/api/heartbeat'?json({ok:true,bondInventoryImport:true}):json({error:{code:'invalid_capture',message}},422);
  await assert.rejects(api.apiBondInventory(capture),error=>error instanceof api.ApiError&&error.message===message);
  globalThis.fetch=async path=>path==='/api/heartbeat'?json({ok:true,bondInventoryImport:true}):json({ok:true});
  await assert.rejects(api.apiBondInventory(capture),/无法确认抓包导入结果/);
 });
});

test('capture import detects a still-running old service before uploading a large file',async()=>{
 await withAPI('',async api=>{
  const capture=new Blob([new Uint8Array(5*1024*1024)]);
  const paths:string[]=[];
  globalThis.fetch=async path=>{paths.push(String(path));return json({ok:true,mode:'standalone'});};
  await assert.rejects(api.apiBondInventory(capture),/文件尚未上传.*打开编队编辑器\.cmd/);
  assert.deepEqual(paths,['/api/heartbeat']);
 });
});

test('support extension errors preserve the actionable backend message',async()=>{
 await withAPI('',async api=>{
  const message='压缩包中没有礼装清单，无法安装。请选择从 MaaFGO 下载的礼装扩展 ZIP 文件重试。';
  globalThis.fetch=async path=>path==='/api/heartbeat'?json({ok:true}):json({error:{code:'support_ce_manifest',message}},422);
  await assert.rejects(api.apiSupportCE(new Blob(['invalid'])),error=>error instanceof api.ApiError&&error.code==='support_ce_manifest'&&error.message===message&&error.status===422);
 });
});

test('support extension malformed responses cannot report an unconfirmed installation as success',async()=>{
 await withAPI('',async api=>{
  for(const response of [new Response('unreadable'),json({installed:-1,name:'扩展',version:'1'}),json({installed:1,name:'扩展'}),json(null)]){
   globalThis.fetch=async path=>path==='/api/heartbeat'?json({ok:true}):response;
   await assert.rejects(api.apiSupportCE(new Blob(['zip'])),/重新打开编队编辑器/);
  }
 });
});

test('support extension expired session is explained in Chinese before any ZIP is uploaded',async()=>{
 await withAPI('',async api=>{
  const paths:string[]=[];
  globalThis.fetch=async path=>{paths.push(String(path));return json({error:{code:'invalid_token',message:'old session'}},403);};
  await assert.rejects(api.apiSupportCE(new Blob(['zip'])),error=>error instanceof api.ApiError&&error.code==='invalid_token'&&error.status===403&&/会话已失效/.test(error.message)&&/重新连接/.test(error.message)&&/尚未安装/.test(error.message));
  assert.deepEqual(paths,['/api/heartbeat'],'must not upload a ZIP or silently acquire another session');
 });
});

test('support extension session expiring between the check and upload keeps the same clear error',async()=>{
 await withAPI('',async api=>{
  globalThis.fetch=async path=>path==='/api/heartbeat'?json({ok:true}):json({error:{code:'invalid_token',message:'old session'}},403);
  await assert.rejects(api.apiSupportCE(new Blob(['zip'])),error=>error instanceof api.ApiError&&error.code==='invalid_token'&&/会话已失效/.test(error.message)&&/重新连接/.test(error.message));
 });
});

test('support extension network failures never expose raw fetch errors or retry the upload',async()=>{
 for(const duringUpload of [false,true]){
  await withAPI('',async api=>{
   const paths:string[]=[];
   globalThis.fetch=async path=>{
    paths.push(String(path));
    if(duringUpload&&path==='/api/heartbeat')return json({ok:true});
    throw new TypeError('Failed to fetch');
   };
   await assert.rejects(api.apiSupportCE(new Blob(['zip'])),error=>error instanceof api.ApiError&&error.code==='support_ce_connection'&&/重新连接/.test(error.message)&&!error.message.includes('fetch')&&(duringUpload?/无法确认安装结果/.test(error.message):/尚未上传/.test(error.message)));
   assert.deepEqual(paths,duringUpload?['/api/heartbeat','/api/support-ce/install']:['/api/heartbeat']);
  });
 }
});

test('support extension rejects empty and oversized archives locally',async()=>{
 await withAPI('',async api=>{
  let requests=0;globalThis.fetch=async()=>{requests++;throw new Error('must not fetch');};
  for(const archive of [new Blob(),new Blob([new Uint8Array(64*1024*1024+1)])]){
   await assert.rejects(api.apiSupportCE(archive),error=>error instanceof api.ApiError&&error.code==='support_ce_size'&&/64 MiB/.test(error.message));
  }
  assert.equal(requests,0);
 });
});

test('support extension preserves explicit aborts and cross-project rejection',async()=>{
 await withAPI('',async api=>{
  const controller=new AbortController();controller.abort();
  globalThis.fetch=async(_path,options)=>{assert.equal(options?.signal,controller.signal);throw controller.signal.reason;};
  await assert.rejects(api.apiSupportCE(new Blob(['zip']),controller.signal),error=>error===controller.signal.reason);
  const message='当前端口已切换到另一份 MaaFGO，请从启动器打开新页面。';
  globalThis.fetch=async()=>json({error:{code:'project_mismatch',message}},409);
  await assert.rejects(api.apiSupportCE(new Blob(['zip'])),error=>error instanceof api.ApiError&&error.code==='project_mismatch'&&error.message===message);
 });
});
