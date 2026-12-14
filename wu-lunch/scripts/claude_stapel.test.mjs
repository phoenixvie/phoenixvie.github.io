// Übersetzung als Message Batch: Abschicken, Abholen, Kostenbuch, Tagesdeckel. API gemockt.
import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,readFileSync,existsSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {Store,StapelOffen,estimateUsd} from './claude_stapel.mjs';

function fakeClient(){
  const state={created:[],status:{},outcome:{},cancelled:[]};
  const batches={
    async create({requests}){const id='msgbatch_'+(state.created.length+1);state.created.push({id,requests});state.status[id]='in_progress';return {id};},
    async retrieve(id){return {id,processing_status:state.status[id],ended_at:state.ended?.[id]};},
    async results(id){
      const requests=state.created.find(x=>x.id===id).requests;
      return (async function*(){for(const r of requests){const kind=state.outcome[r.custom_id]||'succeeded';
        yield kind==='succeeded'?{custom_id:r.custom_id,result:{type:'succeeded',message:{model:r.params.model,stop_reason:'end_turn',usage:{input_tokens:1000,output_tokens:100},content:[{type:'text',text:'{"items":[]}'}]}}}
          :{custom_id:r.custom_id,result:{type:kind,error:{error:{message:'overloaded'}}}};}})();
    },
    async cancel(id){state.cancelled.push(id);}};
  return {state,client:{messages:{batches}}};
}
const params=text=>({model:'claude-haiku-5-5',max_tokens:100,system:[{type:'text',text:'Translate.',cache_control:{type:'ephemeral'}}],messages:[{role:'user',content:text}]});

test('translation requests are batched once, collected next run and booked in the cost ledger',async()=>{
  const dir=mkdtempSync(join(tmpdir(),'stapel-'));const path=join(dir,'state.json');
  process.env.CLAUDE_KOSTENBUCH=join(dir,'kosten.csv');
  let now=new Date('2026-12-14T09:00:00Z');const clock=()=>now;
  const {state,client}=fakeClient();
  let store=new Store({path,client,clock});
  await assert.rejects(()=>store.answer(params('Käse'),{schritt:'uebersetzung'}),StapelOffen);
  await assert.rejects(()=>store.answer(params('Käse'),{schritt:'uebersetzung'}),StapelOffen);
  await assert.rejects(()=>store.answer(params('Brot'),{schritt:'uebersetzung'}),StapelOffen);
  await store.flush();
  assert.equal(state.created.length,1);
  assert.equal(state.created[0].requests.length,2);
  assert.deepEqual(state.created[0].requests[0].params.system[0].cache_control,{type:'ephemeral',ttl:'1h'});
  state.status.msgbatch_1='ended';state.ended={msgbatch_1:'2026-12-14T09:30:00Z'};
  now=new Date('2026-12-14T10:00:00Z');
  store=new Store({path,client,clock});
  const message=await store.answer(params('Käse'),{schritt:'uebersetzung'});
  assert.equal(message.stop_reason,'end_turn');
  await store.flush();
  const saved=JSON.parse(readFileSync(path,'utf8'));
  assert.equal(saved.dauer.at(-1).minuten,30);
  const ledger=readFileSync(process.env.CLAUDE_KOSTENBUCH,'utf8').trim().split('\n');
  assert.equal(ledger.length,3);
  assert.match(ledger[1],/,uebersetzung,,claude-haiku-5-5,ja,1000,100,0,0,0\.000075$/);
  delete process.env.CLAUDE_KOSTENBUCH;
});

test('failed batch requests are retried at most twice a day',async()=>{
  const dir=mkdtempSync(join(tmpdir(),'stapel-'));const path=join(dir,'state.json');
  process.env.CLAUDE_KOSTENBUCH=join(dir,'kosten.csv');
  let now=new Date('2026-12-14T09:00:00Z');const clock=()=>now;
  const {state,client}=fakeClient();
  for(let attempt=1;attempt<=2;attempt++){
    const store=new Store({path,client,clock});
    await assert.rejects(()=>store.answer(params('Käse'),{schritt:'uebersetzung'}),StapelOffen);
    await store.flush();
    const {id,requests}=state.created.at(-1);
    state.outcome[requests[0].custom_id]='errored';state.status[id]='ended';
    now=new Date(now.getTime()+36e5);
  }
  const store=new Store({path,client,clock});
  await assert.rejects(()=>store.answer(params('Käse'),{schritt:'uebersetzung'}),/heute bereits 2-mal/);
  assert.equal(state.created.length,2);
  assert.equal(existsSync(process.env.CLAUDE_KOSTENBUCH),false);
  delete process.env.CLAUDE_KOSTENBUCH;
});

test('cost estimate uses list prices and the batch discount',()=>{
  assert.equal(estimateUsd('claude-sonnet-5-5',{input_tokens:1e6},false),2);
  assert.equal(estimateUsd('claude-sonnet-5-5',{input_tokens:1e6},true),1);
});

test('a batch sent late in the evening and collected after midnight is used, not paid twice',async()=>{
  const dir=mkdtempSync(join(tmpdir(),'stapel-'));const path=join(dir,'state.json');
  process.env.CLAUDE_KOSTENBUCH=join(dir,'kosten.csv');
  let now=new Date('2026-12-14T21:15:00Z');const clock=()=>now;
  const {state,client}=fakeClient();
  let store=new Store({path,client,clock});
  await assert.rejects(()=>store.answer(params('Käse'),{schritt:'uebersetzung'}),StapelOffen);
  await store.flush();
  state.status.msgbatch_1='ended';
  now=new Date('2026-12-15T03:15:00Z');
  store=new Store({path,client,clock});
  assert.equal((await store.answer(params('Käse'),{schritt:'uebersetzung'})).stop_reason,'end_turn');
  assert.equal(state.created.length,1);
  delete process.env.CLAUDE_KOSTENBUCH;
});

test('an interrupted result download leaves the batch open for the next run',async()=>{
  const dir=mkdtempSync(join(tmpdir(),'stapel-'));const path=join(dir,'state.json');
  process.env.CLAUDE_KOSTENBUCH=join(dir,'kosten.csv');
  let now=new Date('2026-12-14T09:00:00Z');const clock=()=>now;
  const {state,client}=fakeClient();
  let store=new Store({path,client,clock});
  await assert.rejects(()=>store.answer(params('Käse'),{schritt:'uebersetzung'}),StapelOffen);
  await store.flush();
  state.status.msgbatch_1='ended';
  const original=client.messages.batches.results;
  client.messages.batches.results=async()=>(async function*(){throw new Error('reset');})();
  now=new Date('2026-12-14T10:00:00Z');
  store=new Store({path,client,clock});
  await assert.rejects(()=>store.answer(params('Käse'),{schritt:'uebersetzung'}),StapelOffen);
  await store.flush();
  assert.equal(JSON.parse(readFileSync(path,'utf8')).stapel.msgbatch_1.status,'offen');
  client.messages.batches.results=original;
  store=new Store({path,client,clock});
  assert.equal((await store.answer(params('Käse'),{schritt:'uebersetzung'})).stop_reason,'end_turn');
  assert.equal(state.created.length,1);
  delete process.env.CLAUDE_KOSTENBUCH;
});
