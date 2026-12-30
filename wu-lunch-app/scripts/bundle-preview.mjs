import {readFile, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {createHash} from 'node:crypto';

const root = resolve(import.meta.dirname, '..');
const read = async path => (await readFile(resolve(root, path), 'utf8')).replace(/\r\n/g, '\n');
const [webTemplate, css, js, meet, font] = await Promise.all([read('preview/index.html'), read('preview/style.css'), read('preview/app.js'), read('preview/meet-live.js'), read('assets/material-symbols-font.json')]);
// Der Statistik-Zählcode gehört nur zur Webseite wufood.at, nie in die App: vor allem anderen entfernen,
// damit Prüfsumme und eingebaute Fassung genau so bleiben, als gäbe es ihn nicht.
const statsBlock = /\n[ \t]*<!-- Statistik nur auf wufood\.at[^\n]*-->\n[ \t]*<script>[^\n]*statistik\.startit\.at[^\n]*<\/script>/;
// Nutzungsvorbehalt (tdm-reservation/tdm-policy) gilt der Webseite; in der App-Fassung entfernen, damit Prüfsumme und
// nachladbare Oberfläche gleich bleiben (16.12.2026).
const tdmMeta = /\n[ \t]*<meta name="tdm-(?:reservation|policy)"[^>]*>/g;
const template = webTemplate.replace(statsBlock, '').replace(tdmMeta, '');
if (template.includes('tdm-reservation')) throw new Error('Nutzungsvorbehalt: konnte nicht aus der App-Fassung entfernt werden');
if (template.includes('statistik.startit.at')) throw new Error('Statistik-Zählcode: konnte nicht aus der App-Fassung entfernt werden');
const i18n=await read('../wu-lunch/i18n.js');
const quelle=await read('../wu-lunch/menue-quelle.js');
// Das Treffpunkt-Foto wird fest in die App eingebaut. Sonst lädt die installierte App es von der Webseite und
// zeigt je nach deren Stand ein anderes (älteres) Bild als das, mit dem sie gebaut wurde – und offline gar keines.
const photo = (await readFile(resolve(root, 'preview/meeting-point.webp'))).toString('base64');
const photoTag = 'src="./meeting-point.webp"';
if (meet.split(photoTag).length !== 2) throw new Error('Treffpunkt-Foto: erwartete Stelle in meet-live.js nicht gefunden');
const meetNative = meet.replace(photoTag, `src="data:image/webp;base64,${photo}"`);
const fontData = JSON.parse(font);
const hash = createHash('sha256').update(template + css + js + meet + i18n + quelle + photo).digest('hex');
const nativeCSS = `@font-face{font-family:'Material Symbols Outlined';font-style:normal;font-weight:400;src:url(data:${fontData.mime};base64,${fontData.base64}) format('${fontData.format}')}html,body{width:100%;height:100%;min-height:0;display:block;background:#fff}.app{width:100%;height:100dvh;min-height:0;border-radius:0;box-shadow:none;margin:0}.material-symbols-outlined{font-display:block}`;
const html = template
  .replace(/<script defer src="\.\/meet-live\.js(?:\?[^"<>]*)?"><\/script>\s*/,'')
  .replace(/<script defer src="\.\.\/\.\.\/wu-lunch\/i18n\.js[^"]*"><\/script>/,'')
  .replace(/<script defer src="\.\.\/\.\.\/wu-lunch\/menue-quelle\.js[^"]*"><\/script>\s*/,'')
  .replace('<title>WU Food · App-Vorschau</title>', '<title>WU Food</title>')
  .replace(/<link[^>]+(?:fonts.googleapis.com|fonts.gstatic.com|vendor\/material-symbols\.css)[^>]*>\s*/g, '')
  .replace(/<link rel="stylesheet" href="\.\/style\.css(?:\?[^"<>]*)?">/, `<style>${css}\n${nativeCSS}</style>`)
  .replace(/<script defer src="\.\/app\.js(?:\?[^"<>]*)?"><\/script>/, `<script>window.WU_FOOD_BUILD='${hash}';${i18n}${quelle}document.addEventListener('DOMContentLoaded',()=>{\n${js.replace(/<\/script/gi, '<\\/script')}\n${meetNative.replace(/<\/script/gi, '<\\/script')}\n});</script>`);
await writeFile(resolve(root, 'src/previewHtml.ts'), `// Generated from preview sources; run npm run bundle:preview.\nexport const designHash = ${JSON.stringify(hash)};\nexport const previewHtml = ${JSON.stringify(html)};\n`);
// Dieselbe Seite zum Nachladen (src/remoteUi.ts): Installierte Apps holen sie vom Server und zeigen sie statt der
// eingebauten Fassung. manifest.json nennt die Prüfsumme der Datei und die älteste App-Version, die sie laden darf.
const minNative = JSON.parse(await read('ui/min-native.json')).min_native;
if (!/^\d+\.\d+\.\d+$/.test(minNative)) throw new Error('ui/min-native.json: min_native fehlt');
await writeFile(resolve(root, 'ui/app.html'), html);
await writeFile(resolve(root, 'ui/manifest.json'), JSON.stringify({design: hash, sha256: createHash('sha256').update(html).digest('hex'), min_native: minNative, bytes: Buffer.byteLength(html)}, null, 1) + '\n');
console.log('Bundled current preview design: ' + hash);

await writeFile(resolve(root,'../wu-lunch/admin-menu-rules.js'),js.slice(js.indexOf('function restaurantDisplayRules('),js.indexOf('function dishes('))+'\nwindow.WUMenuRules={restaurantDisplayRules,mensaStations};');
