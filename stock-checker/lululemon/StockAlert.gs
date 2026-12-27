// Google Apps Script, private standalone project. Enable the Gmail advanced service.
// Installatie in een eigen, niet-gedeeld project op https://script.google.com/
// 1. Voeg bij Services de Gmail API toe. Gebruik in appsscript.json de scopes
//    https://www.googleapis.com/auth/gmail.readonly,
//    https://www.googleapis.com/auth/script.external_request en
//    https://www.googleapis.com/auth/script.scriptapp (oauthScopes).
// 2. Voeg bij Projectinstellingen > Script properties TELEGRAM_BOT_TOKEN
//    en TELEGRAM_CHAT_ID toe. Zet geheimen nooit in de broncode.
// 3. Voer installLulu uit, autoriseer en controleer de testmelding.
// 4. Kies op de productpagina's per uitverkochte kleur je maat en laat
//    Lululemon de voorraadmail naar dit Gmail-account sturen.
// Verwijder de trigger scanLulu om te stoppen. De code gebruikt de 100
// recentste mails van Lululemon uit de laatste twee dagen. Geen live check.
// Alleen vaste productinformatie gaat naar Telegram. De link kan een
// andere kleur openen. Controleer de originele mail voor kleur en maat.
const watches = [
  [
    "Pace Breaker Jacket",
    "L",
    "https://www.eu.lululemon.com/en-lu/p/pace-breaker-jacket/prod11670131.html?dwvar_prod11670131_color=1179"
  ],
  [
    "Pace Breaker Jogger Regular",
    "M",
    "https://www.eu.lululemon.com/en-lu/p/pace-breaker-jogger-regular/prod11750072.html?dwvar_prod11750072_color=072760"
  ],
  [
    "Cross Chill City-to-Trail Jacket",
    "L",
    "https://www.eu.lululemon.com/en-lu/p/mens-cross-chill-city-to-trail-jacket/prod20005735.html"
  ],
  [
    "Zeroed In Slim-Fit Pant Regular",
    "M",
    "https://www.eu.lululemon.com/en-lu/p/zeroed-in-slim-fit-pant-regular/prod11740101.html?dwvar_prod11740101_color=080186"
  ]
];
function classify(sender, subject, body) {
  if (!/@(?:[a-z0-9-]+\.)*lululemon\.com>?\s*$/i.test(sender)) return [];
  const text = (subject+' '+body).replace(/<[^>]*>|&\w+;|[^a-z0-9]+/gi,' ').replace(/ +/g,' ').toLowerCase();
  if (/we ll notify|we will notify|you re on the list|we ll email|still out of stock|not yet back|notify you when/.test(text)) return [];
  if (!/back in stock|back in your size|back in action|available again|de retour en stock|weer op voorraad|terug op voorraad|wieder verfügbar/.test(text)) return [];
  const keys=['pace breaker jacket','pace breaker jogger','cross chill city to trail jacket','zeroed in slim fit pant'];
  const hits=watches.filter(([name,size,url],i)=>text.includes(keys[i])||text.includes(url.match(/prod\d+/)[0]));
  if (!hits.length) return [];
  return hits.filter(([name,size])=>{
    const found=[...text.matchAll(/\b(?:size|maat|taille) (xxs|xs|s|m|l|xl|xxl|medium|large)\b/g)].map(m=>m[1].replace('medium','m').replace('large','l'));
    return !found.length || found.includes(size.toLowerCase());
  });
}
function sendAlert(text) {
  const p=PropertiesService.getScriptProperties();
  const token=p.getProperty('TELEGRAM_BOT_TOKEN'), chat=p.getProperty('TELEGRAM_CHAT_ID');
  if (!/^\d+:[\w-]+$/.test(token)||!/^\d+$/.test(chat)) throw Error('Controleer Telegram-instellingen');
  let ok=false;
  try {
    const res=UrlFetchApp.fetch('https://api.telegram.org/bot'+token+'/sendMessage',{
      method:'post',contentType:'application/json',muteHttpExceptions:true,followRedirects:false,
      payload:JSON.stringify({chat_id:chat,text:text,disable_web_page_preview:true})
    });
    ok=res.getResponseCode()===200 && JSON.parse(res.getContentText()).ok===true;
  } catch(e) {}
  if (!ok) throw Error('Telegram kon het bericht niet afleveren');
}
function scanLulu() {
  const lock=LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;
  try {
    const p=PropertiesService.getScriptProperties();
    const seen=JSON.parse(p.getProperty('seen')||'[]');
    const ids=Gmail.Users.Messages.list('me',{q:'from:lululemon.com newer_than:2d',maxResults:100}).messages||[];
    for (const {id} of ids.reverse()) {
      if(seen.includes(id)) continue;
      const msg=Gmail.Users.Messages.get('me',id,{format:'full'});
      const header=k=>(msg.payload.headers.find(h=>h.name.toLowerCase()===k)||{}).value||'';
      const plain=[], html=[];
      function walk(part) {
        if(part.filename) return;
        if(part.body && part.body.data && /^text\/(plain|html)$/.test(part.mimeType))
          (part.mimeType==='text/plain'?plain:html).push(Utilities.newBlob(Utilities.base64DecodeWebSafe(part.body.data)).getDataAsString());
        (part.parts||[]).forEach(walk);
      }
      walk(msg.payload);
      const hits=classify(header('from'),header('subject'),(plain.length?plain:html).join(' '));
      if(hits.length) sendAlert('🔔 Lululemon · voorraadmail ontvangen\nControleer kleur en maat in de mail.\n\n'+hits.map(([name,size,url])=>name+' · gezocht: '+size+'\n'+url).join('\n\n'));
      seen.push(id);
      p.setProperty('seen',JSON.stringify(seen.slice(-200)));
    }
  } finally {lock.releaseLock();}
}
function installLulu() {
  Gmail.Users.Messages.list('me',{q:'from:lululemon.com newer_than:2d',maxResults:1});
  sendAlert('✅ Lululemon · test van de mailkoppeling. Dit is geen voorraadmelding.');
  if(!ScriptApp.getProjectTriggers().some(t=>t.getHandlerFunction()==='scanLulu'))
    ScriptApp.newTrigger('scanLulu').timeBased().everyMinutes(5).create();
  scanLulu();
}
