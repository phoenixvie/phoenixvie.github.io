import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const code=await readFile(new URL('../../wu-lunch/menue-quelle.js',import.meta.url),'utf8');
const MONTAG='2026-12-14',DI='2026-12-15';
const gericht=(name,price,mehr={})=>({name,price,category:'Fleisch',diet:'meat',...mehr});
const kombi={menu_options:[{label:'Hauptgericht mit Suppe',total_price:11}]};
const eigen=(id,days)=>({weekStart:MONTAG,restaurants:[{id,name:id,days,validFrom:MONTAG,validUntil:'2026-12-18'}]});
const quelle=(id,days,mehr={})=>({lokale:{[id]:true},restaurants:[{id,weekStart:MONTAG,days,...mehr}]});
function modul(fetch=()=>{throw new Error('kein Abruf')}){
  const c={fetch,setTimeout,clearTimeout,AbortController,Date,Promise,console};c.window=c;vm.createContext(c);vm.runInContext(code,c);return c.WUMenueQuelle;
}
const plain=value=>JSON.parse(JSON.stringify(value));
const einsetzen=(...args)=>plain(modul().einsetzen(...args));

test('eingeschaltetes Lokal bekommt die gemeinsame Quelle, die eigenen Daten bleiben unverändert',()=>{
  const daten=eigen('finn',{[MONTAG]:[gericht('Pasta al Pollo',10)]}),vorher=JSON.stringify(daten);
  const {daten:neu,bericht}=einsetzen(daten,quelle('finn',{[MONTAG]:[gericht('Pasta al  Pollo!',10,kombi)]}),MONTAG);
  assert.equal(neu.restaurants[0].days[MONTAG][0].menu_options[0].total_price,11);
  assert.equal(neu.restaurants[0].days[MONTAG][0].name,'Pasta al Pollo'); // eigene Schreibweise: daran hängt die Übersetzung
  assert.equal(bericht.finn,'gemeinsame Quelle');assert.equal(JSON.stringify(daten),vorher);
});

test('Rückfall auf die eigene Lesung: aus, falsche Woche, Tag, Gericht, Preis, Beilage oder Kategorie fehlt',()=>{
  const glashaus={[MONTAG]:[gericht('A',14.9,{description:'Mit Suppe oder Salat'}),gericht('B',15.9,{description:'Mit Suppe oder Salat'})],[DI]:[gericht('C',15.9)]};
  const faelle={
    'aus':{lokale:{glashaus:false},restaurants:[]},'nichts da':{lokale:{glashaus:true},restaurants:[]},'keine Antwort':null,
    'falsche Woche':quelle('glashaus',glashaus,{weekStart:'2026-12-07'}),
    'Tag fehlt':quelle('glashaus',{[MONTAG]:glashaus[MONTAG]}),
    'Tag leer':quelle('glashaus',{...glashaus,[DI]:[]}),
    'geschlossen statt Gericht':quelle('glashaus',{...glashaus,[DI]:[{name:'Geschlossen',price:null,category:'Hinweis',diet:'unknown',priceLabel:'geschlossen'}]}),
    'weniger Gerichte':quelle('glashaus',{...glashaus,[MONTAG]:glashaus[MONTAG].slice(1)}),
    'Preis fehlt':quelle('glashaus',{...glashaus,[DI]:[gericht('C',null)]}),
    'Preis unmöglich':quelle('glashaus',{...glashaus,[DI]:[gericht('C',1590)]}),
    'Beilage fehlt':quelle('glashaus',{...glashaus,[MONTAG]:[gericht('A',14.9),glashaus[MONTAG][1]]}),
    'Kennzeichnung unbekannt':quelle('glashaus',{...glashaus,[DI]:[gericht('C',15.9,{diet:'fisch'})]}),
  };
  for(const [name,q] of Object.entries(faelle))assert.deepEqual(einsetzen(eigen('glashaus',glashaus),q,MONTAG).daten.restaurants[0].days,glashaus,name);
  const mensa={[MONTAG]:[gericht('Reis',8,{category:'Meaty'}),gericht('Smart',9,{category:'Menüoption'})]};
  assert.deepEqual(einsetzen(eigen('mensa',mensa),quelle('mensa',{[MONTAG]:[gericht('Reis',8,{category:'Hauptspeise'})]}),MONTAG).daten.restaurants[0].days,mensa);
  assert.equal(einsetzen(eigen('mensa',mensa),quelle('mensa',{[MONTAG]:[gericht('Reis',8,{category:'Meaty'})]}),MONTAG).bericht.mensa,'gemeinsame Quelle'); // Smart Menü zeigt WU Food nie
  const mensa2={[MONTAG]:[gericht('Reis',8,{category:'Meaty'}),gericht('Nudeln',8,{category:'Pasta & Co'}),gericht('Bowl',8,{category:'Bowls & Co'})]};
  assert.equal(einsetzen(eigen('mensa',mensa2),quelle('mensa',{[MONTAG]:[gericht('Reis',8,{category:'Meaty'})]}),MONTAG).bericht.mensa,'gemeinsame Quelle'); // Pasta und Bowls blendet die Anzeige aus
  const campus={[MONTAG]:[gericht('Braten',13.9,{category:'Menü mit Fleisch'})]};
  assert.equal(einsetzen(eigen('campus',campus),quelle('campus',{[MONTAG]:[gericht('Braten',null,{category:'Menü mit Fleisch'})]}),MONTAG).daten.restaurants[0].days[MONTAG][0].price,13.9); // fester Tarif
  const wort={[MONTAG]:[gericht('Käsekrainer Pommes',5.8,{category:'Meaty',description:'Inklusive: Zwiebelsenf',included_choices:['Zwiebelsenf']})]};
  const anders=einsetzen(eigen('mensa',wort),quelle('mensa',{[MONTAG]:[gericht('Käsekrainer',5.8,{category:'Meaty',diet:'meat',description:'Inklusive: Pommes, Zwiebelsenf'})]}),MONTAG).daten.restaurants[0].days[MONTAG][0];
  assert.equal(anders.name+'|'+anders.description+'|'+anders.diet,'Käsekrainer Pommes|Inklusive: Zwiebelsenf|meat'); // gleicher Inhalt: eigener Wortlaut
  const mehr=einsetzen(eigen('mensa',wort),quelle('mensa',{[MONTAG]:[gericht('Käsekrainer',5.8,{category:'Meaty',description:'Inklusive: Pommes, Kren'})]}),MONTAG).daten.restaurants[0].days[MONTAG][0];
  assert.equal(mehr.description,'Inklusive: Pommes, Kren'); // neuer Inhalt: Quelle
  assert.deepEqual([...einsetzen(eigen('mensa',{}),quelle('mensa',{[MONTAG]:[gericht('Geschlossen',null,{category:'Hinweis'})]}),MONTAG).daten.restaurants[0].geschlossen],[MONTAG]);
  const zu=einsetzen(eigen('mensa',{}),quelle('mensa',{[MONTAG]:[gericht('Geschlossen',null,{category:'Hinweis'})]}),MONTAG).daten.restaurants[0].days;
  assert.equal((zu[MONTAG]||[]).length,0); // geschlossen und nichts Eigenes: keine leere Karte
  const finn={[MONTAG]:[gericht('Pasta',10,kombi)]};
  assert.deepEqual(einsetzen(eigen('finn',finn),quelle('finn',{[MONTAG]:[gericht('Pasta',10)]}),MONTAG).daten.restaurants[0].days,finn); // Kombipreis fehlt
});

test('fehlt die eigene Lesung, füllt die gemeinsame Quelle; andere Lokale und Wochen bleiben unberührt',()=>{
  const daten=eigen('finn',{});daten.restaurants.push({id:'topfdeckel',days:{}});
  const q=quelle('finn',{[MONTAG]:[gericht('Pasta',10,kombi)]});q.lokale.topfdeckel=true;q.restaurants.push({id:'topfdeckel',weekStart:MONTAG,days:{[MONTAG]:[gericht('X',9)]}});
  const {daten:neu}=einsetzen(daten,q,MONTAG);
  assert.equal(neu.restaurants[0].days[MONTAG].length,1);assert.deepEqual(neu.restaurants[1].days,{});
  assert.deepEqual(einsetzen(daten,q,'2026-12-21').daten,daten);
  // Geschlossen: neben dem Hinweis steht nie ein Preis („X €“); hat die eigene Lesung einen Hinweis, bleibt ihr Wortlaut.
  const zu={name:'Geschlossen',price:null,category:'Hinweis',diet:'unknown',priceLabel:'geschlossen'},eigener={...zu,name:'Feiertag',priceLabel:' '};
  assert.equal(einsetzen(eigen('lia',{}),quelle('lia',{[MONTAG]:[gericht('Curry',null),zu]}),MONTAG).daten.restaurants[0].days[MONTAG][1].priceLabel,' ');
  assert.equal(einsetzen(eigen('lia',{[MONTAG]:[eigener]}),quelle('lia',{[MONTAG]:[zu]}),MONTAG).daten.restaurants[0].days[MONTAG][0].name,'Feiertag');
});

test('ein entferntes oder gesperrtes Lokal verschwindet und wird nicht durch die eigene Lesung ersetzt',()=>{
  const daten=eigen('finn',{[MONTAG]:[gericht('Pasta',10,kombi)]});
  for(const status of ['entfernt','gesperrt'])assert.deepEqual(einsetzen(daten,{lokale:{finn:true},restaurants:[{id:'finn',status}]},MONTAG).daten.restaurants,[]);
  assert.equal(einsetzen(daten,{lokale:{finn:false},restaurants:[{id:'finn',status:'entfernt'}]},MONTAG).daten.restaurants.length,1);
});

test('ohne eingeschaltetes Lokal, bei fremder Adresse oder Fehler wird nichts übernommen; eingeschaltet genau ein Abruf',async()=>{
  const lauf=async(schalter,antwort)=>{const urls=[];const m=modul(async url=>{urls.push(url);const value=url.includes('menue-quelle.json')?schalter:antwort;if(value instanceof Error)throw value;return {ok:true,json:async()=>value};});
    const stand=await m.laden('/wu-lunch/');await m.laden('/wu-lunch/');return {stand,urls};};
  const url='https://mittagsmenueheute.at/wufood.json',gut={version:1,restaurants:[]};
  let r=await lauf({url,web:true,lokale:{finn:false}},gut);assert.equal(r.stand,null);assert.equal(r.urls.length,1);
  r=await lauf({url:'https://mittagsmenueheute.at.example.org/x',web:true,lokale:{finn:true}},gut);assert.equal(r.stand,null);assert.equal(r.urls.length,1);
  r=await lauf({url,web:true,lokale:{finn:true}},new Error('aus'));assert.equal(r.stand,null);
  r=await lauf({url,web:true,lokale:{finn:true}},{version:2,restaurants:[]});assert.equal(r.stand,null);
  r=await lauf({url,web:false,app:true,lokale:{finn:true}},gut);assert.equal(r.stand,null);assert.equal(r.urls.length,1); // nur App eingeschaltet
  r=await lauf({url,web:true,lokale:{finn:true}},gut);assert.deepEqual(plain(r.stand),{lokale:{finn:true},restaurants:[]});assert.equal(r.urls.length,2);
});

test('eine hängende Quelle hält die Menüs höchstens rund zwei Sekunden auf',async()=>{
  const m=modul((url,{signal})=>new Promise((_,nein)=>signal.addEventListener('abort',()=>nein(new Error('Zeit')))));
  const beginn=Date.now();assert.equal(await m.laden('/'),null);assert.ok(Date.now()-beginn<2600);
});

test('Webseite und App binden dieselbe Datei ein, Wels nicht',async()=>{
  const lies=pfad=>readFile(new URL(pfad,import.meta.url),'utf8');
  const [web,app,skript,eingebaut,wels]=await Promise.all(['../../wu-lunch/index.html','../preview/index.html','../preview/app.js','../ui/app.html','../preview/wels/index.html'].map(lies));
  assert.match(web,/<script src="menue-quelle\.js/);assert.match(app,/wu-lunch\/menue-quelle\.js/);assert.ok(eingebaut.includes('root.WUMenueQuelle='));
  assert.ok(!eingebaut.includes('src="../../wu-lunch/menue-quelle.js'));assert.ok(!wels.includes('menue-quelle'));assert.match(skript,/site\.standalone\?null:window\.WUMenueQuelle/);
  const schalter=JSON.parse(await lies('../../wu-lunch/menue-quelle.json'));
  assert.deepEqual(Object.keys(schalter.lokale).sort(),['campus','finn','glashaus','gruenehuette','karmafood','lia','mensa','omakueche']);
  assert.equal(typeof schalter.web,'boolean');assert.equal(typeof schalter.app,'boolean');
  assert.match(await lies('../../wu-lunch/menue-quelle.js'),/credentials:'omit',referrerPolicy:'strict-origin'/);
  assert.ok(Object.values(schalter.lokale).every(value=>typeof value==='boolean'));
});
