/* Menüs aus der gemeinsamen Quelle mittagsmenueheute.at (derselbe Betreiber), für Webseite und App.
   Schalter je Lokal und für Webseite („web“) und App („app“) in menue-quelle.json. Die eigene Lesung (data/menus.json) läuft weiter und bleibt der Rückfall:
   Antwortet die Quelle nicht rechtzeitig, ist es die falsche Woche oder fehlt etwas, das die eigene Lesung hat,
   zeigt das ganze Lokal die eigene Lesung. Handänderungen aus der Verwaltung kommen danach und haben immer Vorrang. */
(function(root){
  'use strict';
  const HOST='https://mittagsmenueheute.at/';
  const ERLAUBT=['finn','campus','karmafood','lia','gruenehuette','glashaus','mensa','omakueche'];
  const FRIST=2000,NEU_NACH=600000,NACH_FEHLER=60000;
  const DIETS=['vegan','veggie','meat','unknown'];
  const text=(value,max)=>typeof value==='string'?value.trim().slice(0,max):'';
  const norm=value=>String(value||'').toLowerCase().replace(/[^a-z0-9äöüß]+/g,' ').trim();
  const zahl=value=>typeof value==='number'&&Number.isFinite(value)&&value>=0.5&&value<=60;
  const istHinweis=item=>norm(item.category)==='hinweis';
  // Diese Einträge zeigt WU Food nie an (MENU-DARSTELLUNG.md); sie dürfen in der gemeinsamen Quelle fehlen.
  function gezeigt(id,item){
    if(istHinweis(item))return false;
    if(id==='mensa')return !/soup deal|menüoption|smart menü|pizza|pasta|bowls/i.test(item.category||item.name);
    if(id==='finn')return !/suppe|salat|dessert|nachspeise/i.test(item.category||'');
    return true;
  }
  const kombi=item=>(item.menu_options||[]).some(option=>/suppe/i.test(option.label||'')&&zahl(option.total_price));
  const mitPreis=(id,item)=>id==='finn'?kombi(item):zahl(item.price)||zahl(item.price_small)||zahl(item.price_large);
  const mitZusatz=item=>Boolean(item.description||(item.included_choices||[]).length||item.included_soup||item.included_starter||item.included_dessert);
  // Nur bekannte Felder mit gültigen Werten übernehmen; ein ungültiges Gericht verwirft das Lokal.
  function gericht(raw){
    if(!raw||typeof raw!=='object')return null;
    const name=text(raw.name,1200),category=text(raw.category,120);
    if(!name||!category||!DIETS.includes(raw.diet))return null;
    const item={name,category,diet:raw.diet,price:null,description:text(raw.description,1200),included_soup:null,included_choices:[]};
    for(const key of ['price','price_small','price_large'])if(raw[key]!=null){if(!zahl(raw[key]))return null;item[key]=raw[key];}
    for(const key of ['included_soup','included_starter','included_dessert'])if(text(raw[key],200))item[key]=text(raw[key],200);
    if(typeof raw.priceLabel==='string'&&raw.priceLabel)item.priceLabel=text(raw.priceLabel,200)||' '; // ' ' heißt: bewusst kein Preis
    if(raw.included_choices!=null){if(!Array.isArray(raw.included_choices))return null;item.included_choices=raw.included_choices.map(value=>text(value,200)).filter(Boolean);}
    if(raw.menu_options!=null){
      if(!Array.isArray(raw.menu_options)||!raw.menu_options.every(option=>text(option?.label,200)&&zahl(option.total_price)))return null;
      item.menu_options=raw.menu_options.map(option=>({label:text(option.label,200),total_price:option.total_price}));
    }
    if(Number.isFinite(raw.energy_kcal)&&raw.energy_kcal>0&&raw.energy_kcal<5000)item.energy_kcal=raw.energy_kcal;
    if(istHinweis(item))item.priceLabel=' ';
    if(typeof raw.details_unpublished==='boolean')item.details_unpublished=raw.details_unpublished;
    return item;
  }
  // Alle Wörter der Quelle stehen auch in der eigenen Lesung derselben Rubrik: Die Quelle sagt nichts Neues.
  const woerter=item=>new Set(norm([item.name,item.description,...(item.included_choices||[]),item.included_soup,item.included_starter,item.included_dessert].filter(Boolean).join(' ').toLowerCase().replace(/ß/g,'ss')).split(' ').filter(wort=>wort&&!['inklusive','oder','und','v'].includes(wort)));
  function dasselbe(alt,item){
    if(norm(alt.category)!==norm(item.category))return false;
    const hat=woerter(alt);
    return [...woerter(item)].every(wort=>hat.has(wort));
  }
  function tarif(eigenes,eigene,item){
    const gleich=[...eigene,...Object.values(eigenes.days||{}).flat()].find(alt=>norm(alt.category)===norm(item.category)&&zahl(alt.price));
    return gleich?gleich.price:null;
  }
  function wochentage(montag){
    return Array.from({length:5},(_,i)=>{const day=new Date(montag+'T12:00:00Z');day.setUTCDate(day.getUTCDate()+i);return day.toISOString().slice(0,10);});
  }
  // Liefert {days} oder {grund}.
  function pruefe(id,eigenes,fremd,montag){
    if(!fremd||fremd.weekStart!==montag||!fremd.days||typeof fremd.days!=='object')return {grund:'keine Karte für diese Woche'};
    const days={};let gerichte=0;
    for(const tag of wochentage(montag)){
      const eigene=Array.isArray(eigenes.days?.[tag])?eigenes.days[tag]:[],soll=eigene.filter(item=>gezeigt(id,item));
      const liste=fremd.days[tag];
      if(liste==null||(Array.isArray(liste)&&!liste.length)){
        if(soll.length)return {grund:tag+': Tag fehlt'};
        if(eigene.length)days[tag]=eigene;
        continue;
      }
      if(!Array.isArray(liste)||liste.length>40)return {grund:tag+': Format'};
      const neu=liste.map(gericht);
      if(neu.includes(null))return {grund:tag+': ungültiges Gericht'};
      // Das Campus druckt keine Preise auf die Wochenkarte; es gilt der feste Tarif der eigenen Lesung.
      if(id==='campus')for(const item of neu)if(item.price==null&&!istHinweis(item))item.price=tarif(eigenes,eigene,item);
      const ist=neu.filter(item=>gezeigt(id,item));
      if(!ist.length&&!soll.length){if(eigene.length)days[tag]=eigene;continue;} // kein Gericht, z. B. geschlossen: Anzeige wie bisher
      if(ist.length<soll.length)return {grund:tag+': weniger Gerichte'};
      if(ist.filter(item=>mitPreis(id,item)).length<soll.filter(item=>mitPreis(id,item)).length)return {grund:tag+': weniger Preise'};
      if((id==='mensa'||id==='glashaus')&&ist.filter(mitZusatz).length<soll.filter(mitZusatz).length)return {grund:tag+': weniger Beilagen'};
      if(id==='mensa'||id==='gruenehuette'){
        const kategorien=ist.map(item=>norm(item.category));
        for(const item of soll){const k=norm(item.category),i=kategorien.indexOf(k);if(i<0)return {grund:tag+': Kategorie fehlt'};kategorien.splice(i,1);}
      }
      // Dasselbe Gericht, nur anders geschrieben oder aufgeteilt: eigenen Wortlaut behalten, daran hängt die englische Übersetzung.
      const frei=[...eigene];
      for(const item of neu){
        const i=frei.findIndex(alt=>dasselbe(alt,item));
        if(i<0)continue;
        const [gleich]=frei.splice(i,1);
        for(const key of ['name','description','included_choices','included_soup','included_starter','included_dessert'])if(gleich[key]!==undefined)item[key]=gleich[key];
      }
      gerichte+=ist.length;days[tag]=neu;
    }
    return gerichte||Object.keys(days).length?{days}:{grund:'leer'};
  }
  // Setzt die Menüs der eingeschalteten Lokale ein. Die übergebenen Daten bleiben unverändert.
  function einsetzen(daten,quelle,montag){
    const bericht={};
    if(!quelle||!daten||daten.weekStart!==montag||!Array.isArray(daten.restaurants))return {daten,bericht};
    const tage=wochentage(montag);
    const eintrag=id=>(Array.isArray(quelle.restaurants)?quelle.restaurants:[]).filter(item=>item?.id===id);
    // Vom Lokal gewünschte Entfernung oder Sperre: ausblenden, nie durch die eigene Lesung ersetzen.
    const weg=id=>ERLAUBT.includes(id)&&quelle.lokale?.[id]===true&&eintrag(id).some(item=>['entfernt','gesperrt'].includes(item.status));
    const restaurants=daten.restaurants.filter(lokal=>{if(weg(lokal.id))bericht[lokal.id]='ausgeblendet';return !weg(lokal.id);}).map(lokal=>{
      if(!ERLAUBT.includes(lokal.id)||quelle.lokale?.[lokal.id]!==true)return lokal;
      const fremd=eintrag(lokal.id).find(item=>item.weekStart===montag);
      const ergebnis=pruefe(lokal.id,lokal,fremd,montag);
      bericht[lokal.id]=ergebnis.grund||'gemeinsame Quelle';
      // Tage, an denen das Lokal laut Quelle zu hat und die eigene Lesung nichts kennt: „Geschlossen“ statt „Noch nicht veröffentlicht“.
      const zu=tage.filter(tag=>{const liste=fremd?.days?.[tag];return !(lokal.days?.[tag]||[]).length&&Array.isArray(liste)&&liste.length===1&&istHinweis(liste[0]||{})&&norm(liste[0].name)==='geschlossen';});
      const neu=zu.length?{...lokal,geschlossen:zu}:lokal;
      return ergebnis.days?{...neu,days:ergebnis.days,validFrom:tage[0],validUntil:tage[4]}:neu;
    });
    return {daten:{...daten,restaurants},bericht};
  }
  let stand=null,naechste=0,laeuft=null;
  async function abruf(url){
    const stop=new AbortController(),uhr=setTimeout(()=>stop.abort(),FRIST);
    try{
      const antwort=await fetch(url,{cache:'no-store',credentials:'omit',referrerPolicy:'strict-origin',signal:stop.signal});
      if(!antwort.ok)throw new Error('HTTP '+antwort.status);
      return await antwort.json();
    }finally{clearTimeout(uhr);}
  }
  async function erneuern(basis,wo){
    const schalter=await abruf(basis+'menue-quelle.json?t='+Date.now());
    const lokale=schalter?.[wo]===true?schalter.lokale||{}:{};
    if(!ERLAUBT.some(id=>lokale[id]===true)||!String(schalter.url||'').startsWith(HOST)){stand=null;return;}
    if(stand)stand={...stand,lokale};
    const antwort=await abruf(schalter.url);
    if(antwort?.version!==1||!Array.isArray(antwort.restaurants))throw new Error('Format');
    stand={lokale,restaurants:antwort.restaurants};
  }
  // Letzter bekannter Stand; wartet nur beim ersten Mal, höchstens FRIST. Fehler sind nie sichtbar, dann gilt die eigene Lesung.
  async function laden(basis,wo='web'){
    if(!laeuft&&Date.now()>=naechste){
      naechste=Date.now()+NEU_NACH;
      const erster=!stand;
      laeuft=erneuern(basis,wo).catch(()=>{naechste=Date.now()+NACH_FEHLER;}).finally(()=>{laeuft=null;});
      if(erster)await Promise.race([laeuft,new Promise(fertig=>setTimeout(fertig,FRIST))]);
    }
    return stand;
  }
  root.WUMenueQuelle={laden,einsetzen};
})(typeof window==='undefined'?globalThis:window);
