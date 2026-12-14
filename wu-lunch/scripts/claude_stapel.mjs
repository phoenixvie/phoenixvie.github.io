// Claude-Anfragen der Übersetzung als Message Batch (halber Preis) – Gegenstück zu ai_stapel.py.
//
// Ein Lauf legt fehlende Antworten in einen Stapel und speichert Stapel-ID und Eingabe-Hash in der
// Zustandsdatei (Standard wu-lunch/data/ai_batches_english.json, CLAUDE_STAPEL_DATEI). Der nächste Lauf holt
// fertige Stapel ab; dieselbe Eingabe (gleicher Hash) bekommt dann die
// gespeicherte Antwort und durchläuft dieselben Prüfungen wie früher eine Direktantwort. Jede abgeschlossene
// Anfrage ergibt eine Zeile im Kostenbuch wu-lunch/data/metrics/api_kosten.csv.
import {readFileSync,writeFileSync,mkdirSync,existsSync,appendFileSync,statSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const here=new URL('.',import.meta.url);
export const DEFAULT_STATE=fileURLToPath(new URL('../data/ai_batches_english.json',here));
export const DEFAULT_LEDGER=fileURLToPath(new URL('../data/metrics/api_kosten.csv',here));
export const LEDGER_FIELDS=['zeit','workflow','schritt','lokal','modell','batch','input_tokens','output_tokens','cache_read','cache_creation','usd_geschaetzt'];
export const MAX_PRO_TAG=2, MAX_JE_PLATZ=200, STALE_HOURS=24, KEEP_DAYS=3;

export class StapelOffen extends Error{constructor(message){super(message);this.name='StapelOffen';}}
export const enabled=(env=process.env)=>['an','1','ja','true'].includes(String(env.CLAUDE_STAPEL||'').trim().toLowerCase());

const prices=()=>JSON.parse(readFileSync(new URL('./ai-models.json',here),'utf8')).preise_usd_je_mio_token||{};
export function estimateUsd(model,usage,batch){
  const t=prices()[model];if(!t)return 0;
  const write=batch?t.cache_write_1h:t.cache_write_5m;
  const total=((usage.input_tokens||0)*t.input+(usage.output_tokens||0)*t.output+(usage.cache_read_input_tokens||0)*t.cache_read+(usage.cache_creation_input_tokens||0)*write)/1e6;
  return Math.round(total*(batch?0.5:1)*1e6)/1e6;
}
const iso=d=>new Date(d).toISOString().replace(/\.\d{3}Z$/,'+00:00');
export function recordCost({schritt,lokal='',model,usage={},batch,when=new Date(),workflow=process.env.GITHUB_WORKFLOW||'lokal',path=process.env.CLAUDE_KOSTENBUCH||DEFAULT_LEDGER}){
  mkdirSync(dirname(path),{recursive:true});
  const fresh=!existsSync(path)||statSync(path).size===0;
  const row=[iso(when),workflow,schritt,lokal,model,batch?'ja':'nein',usage.input_tokens||0,usage.output_tokens||0,usage.cache_read_input_tokens||0,usage.cache_creation_input_tokens||0,estimateUsd(model,usage,batch).toFixed(6)];
  const csv=v=>/[",\n]/.test(String(v))?'"'+String(v).replace(/"/g,'""')+'"':String(v);
  appendFileSync(path,(fresh?LEDGER_FIELDS.join(',')+'\n':'')+row.map(csv).join(',')+'\n');
}
// Schlüssel sortiert, damit derselbe Inhalt immer denselben Hash ergibt.
export const stable=value=>Array.isArray(value)?'['+value.map(stable).join(',')+']':value&&typeof value==='object'?'{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+stable(value[k])).join(',')+'}':JSON.stringify(value);
const viennaDay=d=>new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Vienna',year:'numeric',month:'2-digit',day:'2-digit'}).format(d);
export function batchParams(params){
  const out=structuredClone(params);delete out.stream;delete out.betas;delete out.fallbacks;
  const walk=n=>{if(Array.isArray(n))n.forEach(walk);else if(n&&typeof n==='object'){if(n.cache_control)n.cache_control={type:'ephemeral',ttl:'1h'};Object.values(n).forEach(walk);}};
  walk(out);return out;
}

export class Store{
  constructor({path=process.env.CLAUDE_STAPEL_DATEI||DEFAULT_STATE,client,clock=()=>new Date()}={}){
    this.path=path;this.client=client;this.clock=clock;this.queue=[];this.collected=false;this.dirty=false;
    try{this.data=JSON.parse(readFileSync(path,'utf8'));}catch{this.data={};}
    this.data={version:1,anfragen:{},stapel:{},versuche:{},dauer:[],...this.data};
    this.prune();
  }
  today(){return viennaDay(this.clock());}
  // Ohne Datum: ein abends abgeschickter, nach Mitternacht abgeholter Stapel wird nicht noch einmal bezahlt.
  digest(params,variante=''){return createHash('sha256').update(stable(params)+'|'+variante+'||').digest('hex');}
  // Fertige Antwort gilt am Tag ihrer ersten Nutzung; wurde sie an einem früheren Tag genutzt und wird erneut
  // gefragt, hat sie eine Prüfung nicht bestanden → am neuen Tag ein neuer Versuch (im Tagesdeckel).
  usable(entry){return !entry.genutzt_tag||entry.genutzt_tag===this.today();}
  save(){mkdirSync(dirname(this.path),{recursive:true});writeFileSync(this.path,JSON.stringify(sortDeep(this.data),null,1)+'\n');}
  prune(){
    const cutoff=this.clock().getTime()-KEEP_DAYS*864e5;
    for(const [d,e] of Object.entries(this.data.anfragen)){const last=Date.parse(e.zuletzt_genutzt||e.fertig_am||e.gesendet_am||'');if(e.status!=='offen'&&last<cutoff)delete this.data.anfragen[d];}
    for(const [id,e] of Object.entries(this.data.stapel)){if(e.status!=='offen'&&Date.parse(e.fertig_am||'')<cutoff)delete this.data.stapel[id];}
    const today=this.today();this.data.versuche=Object.fromEntries(Object.entries(this.data.versuche).filter(([,v])=>v.tag===today));
    this.data.dauer=this.data.dauer.slice(-200);
  }
  count(id){const e=this.data.versuche[id];return e&&e.tag===this.today()?e.anzahl||0:0;}
  bump(id){this.data.versuche[id]={tag:this.today(),anzahl:this.count(id)+1};}
  async collect(){
    if(this.collected)return;this.collected=true;let changed=false;
    for(const [id,info] of Object.entries(this.data.stapel)){
      if(info.status!=='offen')continue;
      let batch;
      try{batch=await this.client.messages.batches.retrieve(id);}catch(error){console.log(`::warning::Stapel ${id}: Abfrage gescheitert (${error?.name||'Fehler'})`);continue;}
      const sent=Date.parse(info.gesendet_am)||this.clock().getTime();
      if(batch.processing_status!=='ended'){
        if((this.clock().getTime()-sent)/36e5>=STALE_HOURS+1){
          info.status='abgelaufen';info.fertig_am=iso(this.clock());
          for(const e of Object.values(this.data.anfragen))if(e.stapel===id&&e.status==='offen')Object.assign(e,{status:'fehler',fehler:'Claude-Stapel nicht innerhalb von 24 Stunden fertig',fertig_am:info.fertig_am});
          try{await this.client.messages.batches.cancel(id);}catch{}
          changed=true;
        }
        continue;
      }
      const ended=batch.ended_at?new Date(batch.ended_at):this.clock();
      const minutes=Math.round((ended.getTime()-sent)/6e3)/10;
      // Erst alle Ergebnisse laden, dann übernehmen: bricht der Abruf ab, bleibt der Stapel offen.
      const items=[];
      try{for await(const item of await this.client.messages.batches.results(id))items.push(item);}
      catch(error){console.log(`::warning::Stapel ${id}: Ergebnisse nicht abrufbar (${error?.name||'Fehler'}); nächster Lauf versucht es erneut`);continue;}
      Object.assign(info,{status:'fertig',fertig_am:iso(ended),dauer_min:minutes});
      this.data.dauer.push({stapel:id,gesendet_am:info.gesendet_am,fertig_am:iso(ended),minuten:minutes,anfragen:info.anzahl});
      console.log(`::notice::Claude-Stapel ${id} fertig nach ${minutes} Minuten (${info.anzahl} Anfragen)`);
      const byCustom=new Map(Object.values(this.data.anfragen).filter(e=>e.stapel===id).map(e=>[e.custom_id,e]));
      for(const item of items){
        const entry=byCustom.get(item.custom_id);if(!entry)continue;byCustom.delete(item.custom_id);
        if(item.result?.type==='succeeded'){
          const message=item.result.message;
          Object.assign(entry,{status:'fertig',antwort:message,fertig_am:iso(ended),fehler:null});
          recordCost({schritt:entry.schritt,lokal:entry.lokal,model:message.model||entry.modell,usage:message.usage||{},batch:true,when:ended,workflow:entry.workflow});
        }else Object.assign(entry,{status:'fehler',fehler:'Claude-Stapel: Anfrage '+(item.result?.type||'unbekannt')+(item.result?.error?.error?.message?': '+String(item.result.error.error.message).slice(0,200):''),fertig_am:iso(ended)});
      }
      for(const entry of byCustom.values())Object.assign(entry,{status:'fehler',fehler:'Claude-Stapel: Ergebnis fehlt',fertig_am:iso(ended)});
      changed=true;
    }
    if(changed)this.save();
  }
  // Fertige Antwort oder StapelOffen; Error bei Störung/Tagesdeckel.
  async answer(params,{schritt,lokal='',variante='',maxProTag=MAX_PRO_TAG}={}){
    await this.collect();
    const digest=this.digest(params,variante);const entry=this.data.anfragen[digest];
    const label=[schritt,lokal,variante].filter(Boolean).join('/');
    if(entry?.status==='fertig'&&this.usable(entry)){entry.zuletzt_genutzt=iso(this.clock());entry.genutzt_tag??=this.today();this.dirty=true;return entry.antwort;}
    if(entry?.status==='offen'||this.queue.some(q=>q.digest===digest))throw new StapelOffen(`${label}: Claude-Stapel läuft`);
    const counter='eingabe|'+digest;
    if(this.count(counter)>=maxProTag)throw new Error(`${label}: heute bereits ${this.count(counter)}-mal an Claude geschickt (${entry?.fehler||'keine Antwort'}); neuer Versuch erst morgen`);
    if(this.count('platz|'+schritt)>=MAX_JE_PLATZ)throw new Error(`${label}: Tagesgrenze von ${MAX_JE_PLATZ} Stapel-Anfragen erreicht`);
    this.bump(counter);this.bump('platz|'+schritt);
    const custom_id='h'+digest.slice(0,40);
    this.data.anfragen[digest]={status:'eingereiht',custom_id,schritt,lokal,variante,modell:params.model,workflow:process.env.GITHUB_WORKFLOW||'lokal'};
    this.queue.push({digest,custom_id,params:batchParams(params)});
    throw new StapelOffen(`${label}: Anfrage in den Claude-Stapel gelegt; Ergebnis im nächsten Lauf`);
  }
  discard(params,{variante='',reason=''}={}){
    const entry=this.data.anfragen[this.digest(params,variante)];
    if(entry?.status==='fertig'){Object.assign(entry,{status:'fehler',fehler:String(reason).slice(0,200),antwort:null});this.dirty=true;}
  }
  async flush(){
    if(!this.queue.length){if(this.dirty)this.save();return null;}
    const queue=this.queue;this.queue=[];
    let batch;
    try{batch=await this.client.messages.batches.create({requests:queue.map(q=>({custom_id:q.custom_id,params:q.params}))});}
    catch(error){
      for(const q of queue)Object.assign(this.data.anfragen[q.digest],{status:'fehler',fehler:'Stapel nicht angenommen: '+(error?.name||'Fehler'),fertig_am:iso(this.clock())});
      this.save();console.log(`::warning::Claude-Stapel nicht angenommen (${error?.name||'Fehler'}); nächster Lauf versucht es erneut`);return null;
    }
    const sent=iso(this.clock());
    this.data.stapel[batch.id]={status:'offen',gesendet_am:sent,anzahl:queue.length};
    for(const q of queue)Object.assign(this.data.anfragen[q.digest],{status:'offen',stapel:batch.id,gesendet_am:sent});
    this.save();console.log(`::notice::Claude-Stapel ${batch.id} mit ${queue.length} Anfrage(n) abgeschickt`);
    return batch.id;
  }
}
function sortDeep(v){if(Array.isArray(v))return v.map(sortDeep);if(v&&typeof v==='object')return Object.fromEntries(Object.keys(v).sort().map(k=>[k,sortDeep(v[k])]));return v;}
