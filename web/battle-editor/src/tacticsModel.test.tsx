import test from 'node:test';
import assert from 'node:assert/strict';
import {renderToStaticMarkup} from 'react-dom/server';
import {TurnRule} from './TacticsRules';
import {editRule,editTactics,limitsOf,policyOf,setTactics} from './tacticsModel';
import {remapSlots,type Json} from './model';

function fixture():Json {
 return {team:{name:'旧方案'},delegate:{replaceMemberIndexes:[[1,4]],future:{options:[null,1]}},actions:[{type:'attack',attacks:[]}],future:42};
}

test('project resource editing preserves existing stock floors without introducing new grants',()=>{
 const floors={gold:100,silver:100};
 const draft=limitsOf({refills:{gold:8},refillReserves:floors});
 const cfg=policyOf(draft);
 assert.deepEqual(cfg.refillReserves,floors);
 assert.deepEqual(cfg.refills,{gold:8});
 assert.equal('refillReserves' in policyOf(limitsOf(null)),false);
});

test('set and remove tactics leave unrelated fields and old plans intact',()=>{
 const doc=fixture(),rules={waves:[1],turns:[{cards:[{slots:[[{}],[{}],[{}]]}]}]};
 setTactics(doc,rules);
 assert.deepEqual(doc.delegate.maaTactics,rules);
 assert.throws(()=>remapSlots(doc,0,1));
 assert.notEqual(doc.delegate.maaTactics,rules);
 setTactics(doc,null);
 assert.deepEqual(doc,fixture());
 const legacy={delegate:null};
 setTactics(legacy,null);
 assert.deepEqual(legacy,{delegate:null});
});

test('main turns move with rules and copies keep independent nested branches',()=>{
 const doc=fixture();
 setTactics(doc,{waves:[1,1],turns:[{blocks:[{steps:[{skill:1}]}]},{mode:'grand'}],extra:[{}]});
 editTactics(doc,{kind:'move',at:{parent:0,extra:null},to:{parent:1,extra:null}},2);
 const rules=doc.delegate.maaTactics;
 assert.equal(rules.turns[0].mode,'grand');
 editTactics(doc,{kind:'duplicate',at:{parent:1,extra:null}},2);
 assert.deepEqual(rules.waves,[1,2]);
 rules.turns[2].blocks[0].steps[0].skill=7;
 assert.equal(rules.turns[1].blocks[0].steps[0].skill,1);
 editTactics(doc,{kind:'delete',at:{parent:0,extra:null}},3);
 assert.deepEqual(rules.waves,[0,2]);
 editTactics(doc,{kind:'add'},2);
 assert.deepEqual(rules.waves,[0,3]);
 assert.throws(()=>editTactics(doc,{kind:'addExtra',at:{parent:0,extra:null}},3));
 assert.deepEqual(rules.extra,[{}]);
 const changed=editRule(rules,'extra',1,{mode:'grand'});
 assert.deepEqual(changed.extra,[{},{mode:'grand'}]);
 assert.deepEqual(rules.extra,[{}]);
});

test('policy keeps refill order, does not copy binding, rejects silent key collisions',()=>{
 const limits={refills:{blue:3,gold:1,colorful:0},seals:0,flames:{123:12},flameLimits:{4:1},drops:{ce5:1},recovery:{layer:'jp',launcher:true}};
 const draft=limitsOf({...limits,sha256:'local-only'});
 assert.deepEqual(policyOf(draft),limits);
 assert.deepEqual(Object.keys(policyOf(draft).refills),['blue','gold','colorful']);
 assert.throws(()=>policyOf({...draft,flames:[['123',11],['123',14]]}));
 assert.throws(()=>policyOf({...draft,flames:[['0123',11]]}));
 assert.throws(()=>policyOf({...draft,drops:[['ce5',1],['ce5',2]]}));
 assert.deepEqual(policyOf(limitsOf(null)),{refills:{},seals:0,flames:{},flameLimits:{},drops:{}});
});

test('native rules show waiting, conditions, nested branches and card selectors',()=>{
 const value={wait:{when:{np:[[1,'>=',100]]},limit:2,controls:[[{master:1}]]},
  blocks:[{when:{statuses:[[3,'sleep',true]]},steps:[{when:{ready:[[1,'gauge',true]]},steps:[{skill:2,target:1}]}]}],
  cards:[{slots:[[{kind:'np',role:'main'}],[{code:'star',color:'B'}],[{}]]}]};
 const before=structuredClone(value);
 const html=renderToStaticMarkup(<TurnRule value={value} onChange={()=>assert.fail()}/>);
 for(const word of ['等待回合动作组','sleep','嵌套条件组','宝具就绪条件','star','前排技能序号','出卡方案'])assert.ok(html.includes(word),word);
 assert.deepEqual(value,before);
});
