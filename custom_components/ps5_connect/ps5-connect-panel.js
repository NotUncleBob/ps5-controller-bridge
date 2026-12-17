// Keep thumbnails in memory. A disconnected browser cannot receive a purge.
const COVER_TTL = 90 * 86400000;
const APP_PRIORITY = ["webkit autoloader","wokob","youtube","y2jb"];
function appRank(name){
  const key=(name||"").trim().toLowerCase();
  const index=APP_PRIORITY.indexOf(key);
  return index<0?APP_PRIORITY.length:index;
}
// Treat separators in HA entity IDs like spaces, without matching "display".
const PS5_SWITCH = /(?:^|[^\p{L}\p{N}])(?:ps[\s_.-]*5(?:[\s_.-]*(?:pro|slim))?|pl[ae]y(?:[\s_.-]*station)?(?:[\s_.-]*5)?)(?![\p{L}\p{N}])/iu;
const artwork = new Map();
const jobs = [];
let active = 0;
const recentPrefix="ps5_connect.recent.";
function legacyTitles(entry){
  try {
    const ids=JSON.parse(localStorage.getItem(recentPrefix+entry));
    if(Array.isArray(ids))return ids.filter(id=>typeof id==="string" &&
      /^[A-Z]{4}\d{5}$/.test(id)).slice(0,20);
  } catch {}
  return [];
}
function forgetLegacy(entry){
  try {localStorage.removeItem(recentPrefix+entry);} catch {}
}
// Older panels persisted a shared IndexedDB cache. New panels use blob URLs.
try { indexedDB.deleteDatabase("ps5-connect-art-v1"); } catch {}
function releaseCovers(){
  for(const item of artwork.values())if(item.url)URL.revokeObjectURL(item.url);
  artwork.clear();
  for(const job of jobs.splice(0))job.reject(new Error("Panel closed"));
}
// HA sends a complete snapshot on connection/reconnection and incremental
// changes thereafter. An unload or a disabled entry is still in the snapshot.
async function watchRemoval({conn}){
  const entries=new Set();
  let unsubscribe;
  unsubscribe=await conn.subscribeMessage(changes=>{
    const snapshot=changes.length===0||changes[0].type===null;
    if(snapshot)entries.clear();
    for(const {type,entry} of changes){
      if(entry.domain!=="ps5_connect")continue;
      if(type==="removed"){
        entries.delete(entry.entry_id);
        forgetLegacy(entry.entry_id);
      }else entries.add(entry.entry_id);
    }
    if(snapshot||!entries.size){
      try {
        for(const key of Object.keys(localStorage)){
          if(key.startsWith(recentPrefix)&&!entries.has(key.slice(recentPrefix.length)))
            localStorage.removeItem(key);
        }
      } catch {}
    }
    if(!entries.size){
      releaseCovers();
      void unsubscribe?.();
    }
  },{type:"config_entries/subscribe",type_filter:["hub"]});
}
globalThis.hassConnection?.then(watchRemoval).catch(()=>{});

async function thumbnail(key) {
    const response=await fetch(key,{cache:"no-store",signal:AbortSignal.timeout(20000)});
    if(!response.ok)throw new Error("Missing artwork");
    const original=await response.blob();
    const input=URL.createObjectURL(original);
    let blob=original;
    try {
      const image=new Image();
      image.src=input;
      await image.decode();
      const scale=Math.min(1,384/Math.max(image.naturalWidth,image.naturalHeight));
      if(scale<1){
        const canvas=document.createElement("canvas");
        canvas.width=Math.max(1,Math.round(image.naturalWidth*scale));
        canvas.height=Math.max(1,Math.round(image.naturalHeight*scale));
        const ctx=canvas.getContext("2d");
        ctx.imageSmoothingQuality="high";
        ctx.drawImage(image,0,0,canvas.width,canvas.height);
        blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/webp",0.9))||original;
        canvas.width=canvas.height=1;
      }
    } finally {URL.revokeObjectURL(input);}
    return {blob,expires:Date.now()+COVER_TTL};
}
function processCovers(){
  while(active<4 && jobs.length){
    const {key,resolve,reject,item}=jobs.shift();
    active++;
    thumbnail(key).then(({blob,expires})=>{
      if(artwork.get(key)!==item)throw new Error("Panel closed");
      item.expires=expires;
      item.url=URL.createObjectURL(blob);
      resolve(item.url);
    }).catch(err=>{
      if(artwork.get(key)===item)artwork.delete(key);
      reject(err);
    }).finally(()=>{active--;processCovers()});
  }
}
function coverUrl(key) {
  let item=artwork.get(key);
  if(item?.expires>Date.now())return item.promise;
  if(item?.url)URL.revokeObjectURL(item.url);
  item={expires:Infinity};
  item.promise=new Promise((resolve,reject)=>jobs.push({key,resolve,reject,item}));
  artwork.set(key,item);
  processCovers();
  return item.promise;
}
// PS5 Connect dashboard for Home Assistant. All game commands use the integration.
class PS5ConnectPanel extends HTMLElement {
  set panel(value) {
    if (!value?.config?.player) return;
    this.style.cssText="height:100%;min-height:0;overflow:auto";
    this.setConfig(value.config);
    if (!this.menu) {
      this.menu = document.createElement("ha-menu-button");
      this.q("header .row").prepend(this.menu);
    }
    if (this.ha) this.hass = this.ha;
  }
  set narrow(value) {
    this.mobile = value;
    if (this.menu) this.menu.narrow = value;
  }
  setConfig(config) {
    this.cfg = config;
    if (this.shadowRoot) return;
    const root = this.attachShadow({mode:"open"});
    root.innerHTML = `
<style>
:host{display:block;background:#091123;color:#f1f5ff;min-height:100vh;font:15px/1.45 "Segoe UI",Roboto,sans-serif;color-scheme:dark}
*{box-sizing:border-box}main{max-width:1320px;margin:auto;padding:30px 4% 64px}
header,.row,nav,.actions{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
header,.row{justify-content:space-between}h1,h2,h3,p{margin:0}
h1{font-size:29px;letter-spacing:-1px}h1 span{color:#77baff}h2{font-size:21px;letter-spacing:-.45px}
h3{font-size:17px;line-height:1.25}small,.muted{color:#aabbd6}small{font-size:13px}
button,input,select{font:inherit;color:inherit;border-radius:12px;background:#1c2b45;border:1px solid #344662;padding:10px 16px}
button{cursor:pointer;font-weight:600;font-size:14px}button:hover{background:#31466a}button:disabled{opacity:.45;cursor:default}
button.loading:disabled{opacity:1;cursor:wait}
button.loading{position:relative;overflow:hidden;padding-bottom:13px}
button.loading::after{content:"";position:absolute;bottom:0;left:0;width:38%;height:4px;background:#357bd1;animation:update-progress 1.15s ease-in-out infinite alternate}
@keyframes update-progress{from{transform:translateX(-100%)}to{transform:translateX(270%)}}
button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #81caff;outline-offset:3px}
.primary,button.selected{background:#a2d4ff;color:#071633;border-color:transparent}
.release-link{display:inline-flex;align-items:center;justify-content:center;padding:10px 16px;border-radius:12px;background:#a2d4ff;color:#071633;font-size:14px;font-weight:600;text-decoration:none}
.release-link:focus-visible{outline:3px solid #81caff;outline-offset:3px}
#release{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px;margin-top:16px;padding:15px 18px;background:#112e45;border:1px solid #265879;border-radius:16px}
#release small{display:block;margin-top:3px}
#status{font-size:13px;color:#75e7c6;background:none;border:0;padding:4px 0;border-radius:0}
#status:not(:disabled){text-decoration:underline;text-underline-offset:3px}
#status:disabled{opacity:1;cursor:default}#status.off{color:#ffc898}
.section{margin-top:30px}.live{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:16px;margin-top:14px}
article{display:flex;align-items:center;gap:18px;border:1px solid #344f75;border-radius:22px;padding:18px;background:linear-gradient(115deg,#233e68,#101e38)}
article>div:last-child{flex:1;min-width:0}article img,article .fallback{width:125px;border-radius:14px}
img,.fallback{display:block;aspect-ratio:1;object-fit:cover;width:100%;background:#1c2b45}
.fallback{display:grid;place-items:center;color:#a2d4ff;font-size:23px}
.actions{margin-top:14px;gap:6px}.actions button{font-size:13px;padding:8px 11px}.danger{color:#ffbdbb}
nav{margin:16px 0;gap:8px}input{min-width:0;flex:1;background:#101c31}
#games{display:grid;grid-template-columns:repeat(auto-fill,minmax(148px,1fr));gap:22px 16px}
.tile{padding:0;border:0;text-align:left;background:none;align-self:start;overflow:hidden}
.tile img,.tile .fallback{border-radius:15px;margin-bottom:9px}.tile strong{display:block;white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
.tile:hover{background:none;color:#a2d4ff}.tile:hover img{filter:brightness(1.18)}
dialog{color:#eef5ff;background:#14223c;border:1px solid #405477;border-radius:24px;width:min(460px,94vw);padding:28px;box-shadow:0 24px 90px #0008}
dialog::backdrop{background:#03081acd;backdrop-filter:blur(5px)}
dialog h2{font-size:25px;margin:16px 0 10px}dialog p{color:#c7d6ee;margin:10px 0 18px}
dialog .actions{justify-content:flex-end;margin-top:24px}.tag{color:#81d8ff;text-transform:uppercase;letter-spacing:2px;font-size:12px;font-weight:700}

#notice{color:#ffda9e;margin-top:10px}#notice:empty{display:none}
[hidden]{display:none!important}
#main-tabs{display:flex;gap:8px;margin:22px 0 4px}
#main-tabs button{min-height:42px}
#setup-view{margin-top:26px}
#setup-tools{gap:6px}
#setup-tools button{padding:10px 12px}
#open-maintenance{min-width:42px}
#maintenance-dialog{width:min(700px,94vw);max-height:88dvh;overflow:auto;padding:18px;overflow-wrap:anywhere}
#maintenance-dialog>header{position:sticky;top:-18px;z-index:1;background:#14223c;padding:12px 0}
#maintenance-dialog>p{margin-top:14px}
#setup-notice:empty,#equipment-notice:empty{display:none}
#setup-view>p{margin-top:10px;max-width:760px}
#setup-stages{display:flex;flex-wrap:nowrap;gap:7px;overflow-x:auto;padding:8px 0 12px;max-width:760px}
#setup-stages button{white-space:nowrap;flex:none}
#setup-stages button[aria-current=step]{background:#1f5f9a;color:#fff;border-color:#5cadff}
.equipment-card{max-width:760px;margin-top:20px}
.equipment-card .actions{justify-content:flex-end}
.equipment-card select{width:100%}
#equipment-notice{margin-top:10px;color:#ffda9e}
#jailbreak-ready-dialog [role=status]{color:#ffda9e}
#ava-pairing label{display:block;margin:12px 0 6px;font-weight:700}
#ava-pairing input{width:100%}
.setup-grid{display:grid;grid-template-columns:minmax(0,1fr);gap:14px;margin-top:20px;max-width:760px}
.setup-card{padding:18px;border:1px solid #344f75;border-radius:18px;background:#111f37}
#setup-summary{max-width:760px;margin-top:20px;border-color:#2b806e;background:#102c2e}
#setup-summary .actions{justify-content:flex-end}
#setup-complete{padding:28px 22px 22px;max-height:90dvh;overflow:auto;text-align:center;background:#111f37}
#setup-complete svg{display:block;margin:auto;padding:14px;width:68px;height:68px;border-radius:50%;background:#143d36;color:#70e6ae}
#setup-complete h2{margin:18px 0 8px;font-size:24px;line-height:1.2}
#setup-complete p{margin:10px 0}
#setup-complete small{display:block;color:#b5c6da}
#setup-complete .actions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
#setup-complete button{min-height:46px;padding:10px}
#setup-complete .primary:first-child{grid-column:1/-1}
#complete-error{color:#ffcf99}
#complete-error:empty{display:none}
#usb-success{margin-bottom:16px;padding:12px 14px;border:1px solid #2b806e;border-radius:12px;background:#102c2e;color:#b3f5dc}
#usb-success small{color:#c5e6df;margin-top:3px}
#switch-card .actions{justify-content:flex-end}
.setup-card label{display:block;font-weight:700}
.rp-profile-actions{flex-wrap:nowrap;justify-content:space-between;align-items:stretch}
.rp-profile-actions button{min-width:0;white-space:normal;overflow-wrap:anywhere;min-height:44px}
.setup-card select{display:block;width:100%;margin:10px 0;background:#101c31}
#setup-title,.app-option{display:flex;align-items:center;gap:12px;width:100%;text-align:left;min-height:54px}
#setup-title{background:#101c31;margin:10px 0;padding:10px 12px;font-size:16px;font-weight:500}
#setup-title::after{content:"";width:8px;height:8px;border:solid #a2d4ff;border-width:0 2px 2px 0;transform:rotate(45deg);margin:-4px 5px 0 auto;flex:none}
#title-picker{padding:0;width:min(510px,94vw);max-height:85dvh;overflow:hidden;background:#111f37}
#title-picker[open]{display:flex;flex-direction:column}
#title-picker header{padding:16px 16px 12px;flex:none;border-bottom:1px solid #344662}
#title-picker h2{margin:0;font-size:20px}
#close-title-picker{min-height:44px;padding:8px 14px}
#title-search{width:100%;margin:0;font-size:16px}
#title-options{overflow:auto;overscroll-behavior:contain;padding:8px;min-height:0}
.app-option{background:transparent;border:1px solid transparent;padding:9px 10px;font-size:15px}
.app-option:hover{background:#1c2b45}
.app-option[aria-pressed=true]{background:#193959;border-color:#599dd5}
.app-option[aria-pressed=true]::after{content:"✓";font-size:20px;margin-left:auto;color:#a2d4ff}
.app-details{display:grid;min-width:0;overflow-wrap:anywhere;gap:2px}
.app-details small{font-weight:400;font-size:12px;letter-spacing:.04em}
#setup-title :is(img,.fallback),.app-option :is(img,.fallback){width:44px;height:44px;border-radius:10px;flex:none;font-size:15px}
#title-empty{margin:0;padding:16px;text-align:center}
.setup-card small{display:block;line-height:1.45}
.setup-card input{display:block;width:100%;margin:10px 0;background:#101c31}
.setup-card .code-preview{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:10px}
.setup-card .code-preview span{display:inline-flex;align-items:baseline;gap:3px;padding:6px 10px;border:1px solid #344f75;border-radius:9px}
.setup-card .code-preview small{display:inline;color:#aabbd6}
.setup-actions{justify-content:flex-end;margin-top:18px}
#setup-validation{margin-top:10px;color:#aabbd6}
#setup-notice{margin-top:8px;color:#ffda9e}
.setup-diagnostics{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,130px),1fr));gap:10px;margin:14px 0 0}
.setup-diagnostics>div{min-width:0;padding:12px;border:1px solid #344f75;border-radius:12px;background:#101c31}
.setup-diagnostics dt{font-size:12px;color:#aabbd6}
.setup-diagnostics dd{margin:4px 0 0;font-weight:700;overflow-wrap:anywhere}
.setup-maintenance{margin-top:28px}
.setup-maintenance p{margin-top:8px;color:#aabbd6}
.setup-maintenance .actions{justify-content:flex-end}
#reset-setup-result{overflow-wrap:anywhere;color:#ffda9e}
@media(max-width:640px){#main-tabs button{flex:1}#setup-view .row{align-items:flex-start}.setup-actions button{width:100%;min-height:46px}}
@media(max-width:640px){main{padding:18px 14px 42px}h1{font-size:24px}header{gap:8px}header button{padding:8px}article{gap:12px;padding:12px}article img,article .fallback{width:82px}.actions{gap:5px}.actions button{padding:8px;font-size:12px}#games{grid-template-columns:repeat(3,1fr);gap:16px 9px}.tile{font-size:13px}nav input{flex-basis:100%;order:3}nav button{padding:8px 12px}}
#users{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:12px;margin-top:14px}
.user{display:flex;gap:14px;align-items:flex-start;padding:16px;border:1px solid #344f75;border-radius:18px;background:#111f37}
.user>img,.user>.fallback{width:64px;height:64px;flex:none;border-radius:50%}
.user>div:last-child{min-width:0;flex:1}.user code{display:block;overflow-wrap:anywhere;color:#aabbd6;font-size:12px}
.user strong{display:block;margin-bottom:6px}#pin{margin-top:14px;padding:16px;border:1px solid #344f75;border-radius:18px;background:#111f37}
.user small{display:block}.user button{margin-top:10px}
#pin code{font-size:23px;letter-spacing:2px;color:#a2d4ff}#pin small{display:block;margin-top:6px}
#controller-ui .actions{margin-top:12px}
#controller-ui .muted{margin-top:8px;max-width:640px}
#pad-dialog{width:min(620px,calc(100vw - 20px));max-width:620px;max-height:calc(100dvh - 20px);padding:12px}
#pad-dialog ps5-connect-pad{display:block}
#pad-dialog .pad-explainer{margin:8px 8px 12px;color:#c7d6ee;font-size:14px}
#pad-dialog>.actions{position:sticky;bottom:0;z-index:2;background:#14223c;padding:12px 4px 4px}
@media(max-width:640px){#pad-dialog{padding:8px}#controller-ui .actions button{min-height:44px}}
</style>
<main>
<header><h1>PS5<span> Connect</span></h1><div class="row"><button id="status" type="button" hidden></button></div></header>
<p id="setup-pending" class="section muted" role="status">Comprobando configuración…</p>
<div id="main-tabs" role="tablist" aria-label="Secciones de PS5 Connect" hidden><button id="tab-panel" type="button" role="tab" aria-controls="panel-view" aria-selected="false" tabindex="-1" hidden>Panel</button><button id="tab-setup" type="button" role="tab" aria-controls="setup-view" aria-selected="false" tabindex="-1">Configuración</button></div>
<div id="panel-view" role="tabpanel" aria-labelledby="tab-panel" hidden>
<div id="release" role="status" hidden><div><strong id="release-title"></strong><small id="release-detail"></small></div><button id="update-console-elf" type="button" class="primary">Actualizar</button></div>
<div id="power" class="actions"></div>
<div id="notice" role="status"></div>
<section id="accounts" class="section" hidden><div class="row"><h2>Usuarios</h2><button id="refresh-users" type="button">Actualizar</button></div><div id="users"></div>
<div id="pin"><div class="row"><h3>Remote Play</h3><button id="generate-pin" type="button">Generar PIN</button></div><div id="pin-status" role="status" class="muted">Sin PIN activo.</div></div></section>
<section id="controller-ui" class="section"><div class="row"><h2>Mando</h2></div>
<p class="muted">El código del perfil se escribe aquí. Para enviar botones a la consola, usa una identidad Bluetooth verificada con el mando físico apagado.</p>
<div class="actions"><button id="show-code" type="button">Código del perfil</button><button id="show-controller" type="button">Abrir mando Bluetooth</button></div></section>
<section class="section"><h2>En ejecución</h2><div class="live"></div></section>
<section class="section"><div class="row"><h2>Biblioteca</h2><small id="count"></small></div>
<nav><button id="all" class="selected">Todos</button><button id="recent">Recientes</button><input type="search" placeholder="Buscar por nombre o ID" aria-label="Buscar juegos"></nav>
<div id="games"></div></section></div>
<section id="setup-view" role="tabpanel" aria-labelledby="tab-setup" hidden>
<div class="row"><h2>Configuración</h2><div class="actions" id="setup-tools"><button id="refresh-setup" type="button">Actualizar datos</button><button id="open-maintenance" type="button" aria-label="Más opciones de configuración" aria-haspopup="dialog">•••</button></div></div>
<nav id="setup-stages" aria-label="Pasos de configuración"></nav>
<section id="equipment-card" class="setup-card equipment-card" aria-labelledby="equipment-title"><h3 id="equipment-title">Equipamiento</h3>
<label for="equipment-jailbreak">¿Quieres iniciar con jailbreak?</label><select id="equipment-jailbreak"><option value="">Elige una opción</option><option value="yes">Sí</option><option value="no">No</option></select>
<label for="equipment-controller">¿Qué mando usarás?</label><select id="equipment-controller"><option value="">Elige un mando</option><option value="dualsense">DualSense</option><option value="dualshock4">DualShock 4</option><option value="existing">Identidad ya guardada</option></select>
<div class="actions"><button id="save-equipment" type="button" class="primary" disabled>Guardar equipamiento</button></div><p id="equipment-notice" role="status"></p></section>
<div class="setup-grid">
<div id="profile-card" class="setup-card"><label for="setup-user">Perfil de la consola</label><select id="setup-user" aria-describedby="setup-user-help"><option value="">Elige un perfil</option></select><small id="setup-user-help">Selecciona un perfil. Se comprobará su activación y se registrará Uso a distancia antes de continuar.</small><details><summary>Si este perfil tiene código de acceso</summary><div class="actions"><button id="rp-code-profile" type="button">Introducir código con el mando</button></div><div id="rp-code-display-profile" class="code-preview" aria-live="polite"></div></details><div class="actions"><button id="prepare-user" type="button" class="primary" disabled>Continuar con este perfil</button></div><small id="prepare-user-status" role="status"></small></div>
<div id="remote-play-card" class="setup-card"><h3>Uso a distancia</h3><small id="rp-help">Selecciona y verifica primero el perfil de la consola. Después registra Uso a distancia con un PIN de ocho dígitos.</small><div id="rp-manual-fields" hidden><label for="rp-profile">Nombre local del perfil</label><input id="rp-profile" type="text" maxlength="32" autocomplete="off"><label for="rp-account">ID de cuenta (base64)</label><input id="rp-account" type="text" autocomplete="off" spellcheck="false"></div><label for="rp-pin">PIN de Uso a distancia (ocho dígitos)</label><input id="rp-pin" type="text" inputmode="numeric" maxlength="8" autocomplete="off"><div class="actions"><button id="rp-generate-pin" type="button">Generar PIN en la consola</button><button id="rp-code" type="button">Código de acceso del perfil</button></div><div id="rp-code-display" class="code-preview" aria-live="polite"></div><div class="actions"><button id="pair-remote-play" type="button" class="primary" disabled>Emparejar Uso a distancia</button><button id="verify-remote-play" type="button" hidden>Probar sesión</button></div><div id="rp-existing-wrap" hidden><label for="rp-existing">Perfiles locales ya emparejados</label><select id="rp-existing"></select><div class="actions rp-profile-actions"><button id="remove-remote-play" type="button" class="danger">Quitar perfil elegido</button><button id="continue-remote-play" type="button" class="primary" hidden>Verificar y continuar</button></div></div><small id="rp-status" role="status"></small></div>
<div id="application-card" class="setup-card"><label id="title-label" for="setup-title">Aplicación de liberación</label>
<button type="button" id="setup-title" aria-haspopup="dialog" aria-controls="title-picker" aria-labelledby="title-label setup-title" aria-describedby="setup-title-help">Elige una aplicación</button>
<dialog id="title-picker" aria-labelledby="title-picker-heading">
  <header><h2 id="title-picker-heading">Elige una aplicación</h2><button id="close-title-picker" type="button">Cerrar</button>
  <input type="search" id="title-search" autocomplete="off" placeholder="Buscar por nombre o ID" aria-label="Buscar por nombre o ID"></header>
  <div id="title-options"></div><p id="title-empty" role="status" hidden>Sin coincidencias</p>
</dialog>
<small id="setup-title-help">Selecciona la aplicación que usarás para liberar la consola. El catálogo se lee desde la consola.</small><div class="actions"><button id="save-title" type="button" class="primary" disabled>Continuar con esta aplicación</button></div><small id="save-title-status" role="status"></small></div>
<div id="library-card" class="setup-card"><h3>Biblioteca</h3><p>Se revisará cada título mediante Uso a distancia. Este proceso puede tardar varios minutos.</p><p id="library-scan-progress" role="status">Preparando el escaneo…</p><div class="actions"><button id="retry-library-scan" type="button">Reintentar escaneo</button></div></div>
<div id="controller-card" class="setup-card"><h3 id="controller-heading">Mando Bluetooth</h3><div id="usb-completed" hidden><p>DualShock 4 guardado. Ya puedes desconectar el cable USB.</p><div class="actions"><button id="use-usb" type="button" class="primary">Continuar a verificar Bluetooth</button></div></div><div id="controller-usb" hidden><p id="usb-instructions"></p><p id="usb-status" role="status"></p><div class="actions"><button id="retry-usb" type="button">Reintentar lectura USB</button><button id="authorize-usb-loader" type="button" hidden>Autorizar uso temporal de Payload Manager</button></div></div><dialog id="usb-loader-consent" aria-labelledby="usb-loader-consent-title"><h2 id="usb-loader-consent-title">Autorizar Payload Manager</h2><p>PS5 Connect puede cargar elfldr v0.28 desde Payload Manager para leer el registro Bluetooth. Al terminar, eliminará el archivo temporal y comprobará que ya no esté allí. No se escribe en la PS5 su registro ni la clave del mando.</p><div class="actions"><button id="cancel-usb-loader-consent" type="button">Cancelar</button><button id="confirm-usb-loader-consent" type="button" class="primary">Autorizar y continuar</button></div></dialog><div id="controller-saved"><p>Elige la identidad guardada del mando. Apaga el mando físico y verifica Bluetooth para completar el alta.</p><label for="setup-controller">Identidad del mando</label><select id="setup-controller"><option value="">Elige una identidad</option></select><small id="controller-empty-status" role="status" hidden></small><div class="actions"><button id="open-verify-controller" type="button" class="primary" disabled>Verificar mando Bluetooth</button></div><small id="setup-controller-status" role="status"></small></div><div id="lab-import" hidden><label for="lab-controller">Identidad anterior en Home Assistant</label><select id="lab-controller"><option value="">Elige una identidad para importar</option></select><small>Se copiará y verificará. El original permanecerá en su ubicación.</small><div class="actions"><button id="import-lab-controller" type="button" disabled>Importar identidad anterior</button></div><small id="lab-import-status" role="status"></small></div></div>
<div id="switch-card" class="setup-card">
<div id="usb-success" role="status" hidden><strong>✓ DualShock 4 guardado por USB</strong><small>Bluetooth verificado. Ya puedes desconectar el cable.</small></div>
<label for="setup-switch">Enchufe de alimentación</label><select id="setup-switch" aria-describedby="setup-switch-help"><option value="">Sin enchufe</option></select><small id="setup-switch-help">Los interruptores de Home Assistant se cargan al abrir esta pantalla.</small><small id="setup-switch-count"></small><div class="actions"><button id="save-switch" type="button" class="primary" disabled>Guardar elección de enchufe</button></div><small id="save-switch-status" role="status"></small></div>
</div>
<section id="setup-summary" class="setup-card" hidden><h3 id="setup-success-title">Configuración lista</h3>
<p id="dashboard-status" role="status"></p><a id="dashboard-link" class="release-link" hidden>Abrir PS5 Connect</a>
<button id="retry-dashboard" type="button" hidden>Reintentar creación del tablero</button>
<p id="setup-test-instructions">Apaga la consola y espera a que termine. Después pulsa Encender para probar la configuración completa.</p><p id="setup-power-help" class="muted"></p><div class="actions"><button id="setup-start" type="button" class="primary" disabled>Encender</button></div><p id="setup-power-result" role="status"></p></section>
<dialog id="setup-complete" aria-labelledby="complete-title" aria-describedby="complete-detail complete-note">
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12.5 9.5 18 20 6"/></svg>
  <h2 id="complete-title">¡Ya está todo listo!</h2>
  <p id="complete-detail"></p><small id="complete-note"></small>
  <p id="complete-error" role="alert"></p>
  <div class="actions"><button id="complete-panel" type="button">Ir al panel</button><button id="complete-shutdown" type="button" class="primary">Apagar</button></div>
</dialog>
<dialog id="verify-controller-dialog" aria-labelledby="verify-controller-title"><h2 id="verify-controller-title">Verificar mando Bluetooth</h2><p id="verify-controller-description"></p><p>Apaga el mando físico antes de iniciar. La app usará brevemente su identidad guardada y devolverá el adaptador Bluetooth al sistema al terminar.</p><p id="verify-controller-status" role="status"></p><div class="actions"><button id="cancel-verify-controller" type="button">Cancelar</button><button id="confirm-verify-controller" type="button" class="primary">Ya apagué el mando · Verificar</button></div></dialog>
<p id="setup-notice" role="status"></p>
<dialog id="maintenance-dialog" aria-labelledby="maintenance-title">
<header><h2 id="maintenance-title">Más opciones</h2><button type="button" id="close-maintenance">Cerrar</button></header>
<section class="section" id="diagnostics" aria-labelledby="setup-diagnostics-title" hidden><h3 id="setup-diagnostics-title">Diagnóstico</h3>
<p id="setup-validation" aria-live="polite"></p>
<dl class="setup-diagnostics"><div><dt>Consola (DDP)</dt><dd id="diag-console">Pendiente</dd></div><div><dt>Conexión AVA1</dt><dd id="diag-connection">Pendiente</dd></div><div><dt>Versión del servicio de consola</dt><dd id="diag-version">Pendiente</dd></div><div><dt>App local</dt><dd id="diag-host">Pendiente</dd></div><div><dt>Perfiles</dt><dd id="diag-profiles">Pendiente</dd></div><div><dt>Uso a distancia</dt><dd id="diag-remote-play">Pendiente</dd></div><div><dt>Aplicaciones</dt><dd id="diag-catalog">Pendiente</dd></div><div><dt>Enchufes</dt><dd id="diag-switches">Pendiente</dd></div><div><dt>Mando Bluetooth</dt><dd id="diag-bluetooth">Pendiente</dd></div><div><dt>Encendido</dt><dd id="diag-power">Pendiente</dd></div><div><dt>Elecciones</dt><dd id="diag-selection">Pendiente</dd></div></dl></section>
<section class="setup-card setup-maintenance" aria-labelledby="controller-profile-title"><h3 id="controller-profile-title">Identidades de mandos guardadas</h3><p>Identidades locales disponibles para el control Bluetooth.</p><label for="controller-profile">Identidad</label><select id="controller-profile"><option value="">Sin identidades guardadas</option></select><div class="actions"><button id="open-remove-controller" type="button" class="danger" disabled>Quitar identidad elegida</button></div><p id="controller-profile-status" role="status"></p></section>
<section class="setup-card setup-maintenance" aria-labelledby="setup-maintenance-title"><h3 id="setup-maintenance-title">Reiniciar configuración de PS5 Connect</h3><p>Se guardarán y verificarán copias privadas antes de quitar el conexión con la consola, los perfiles locales de Uso a distancia, las identidades de mandos y las elecciones del asistente. La dirección de la consola se conserva.</p><div class="actions"><button id="open-reset-setup" type="button" class="danger">Reiniciar configuración</button></div><p id="reset-setup-result" role="status"></p><label for="restore-backup-id">Restaurar un respaldo</label><input id="restore-backup-id" type="text" autocomplete="off" spellcheck="false" placeholder="ps5_connect.setup_backup…"><div class="actions"><button id="open-restore-setup" type="button">Revisar restauración</button></div><p id="restore-setup-result" role="status"></p></section>
<p class="muted">Para probar el encendido desde apagado, configura y verifica una identidad Bluetooth con el mando físico apagado.</p>
</dialog>
</section></main><dialog aria-label="PS5 Connect"></dialog><dialog id="pad-dialog" aria-label="Mando PS5 Connect"></dialog><dialog id="remove-controller-dialog" aria-labelledby="remove-controller-title"><h2 id="remove-controller-title">Quitar identidad del mando</h2><p id="remove-controller-description"></p><p>La identidad se moverá íntegra a un archivo privado comprobado. Dejará de estar disponible para controlar la consola.</p><p id="remove-controller-status" role="status"></p><div class="actions"><button id="cancel-remove-controller" type="button">Cancelar</button><button id="confirm-remove-controller" type="button" class="primary">Archivar y quitar</button></div></dialog><dialog id="remove-rp-dialog" aria-labelledby="remove-rp-title"><h2 id="remove-rp-title">Quitar Uso a distancia</h2><p id="remove-rp-description"></p><p>Se guardará y comprobará una copia privada de las credenciales antes de quitar este perfil. Podrás emparejarlo de nuevo con otro PIN.</p><p id="remove-rp-status" role="status"></p><div class="actions"><button id="cancel-remove-rp" type="button">Cancelar</button><button id="confirm-remove-rp" type="button" class="primary">Respaldar y quitar</button></div></dialog><dialog id="reset-setup-dialog" aria-labelledby="reset-setup-title"><h2 id="reset-setup-title">Reiniciar configuración</h2><p>Se respaldarán y quitarán el conexión con la consola, los perfiles locales de Uso a distancia, las identidades de mandos y las elecciones del asistente. Tendrás que configurarlos de nuevo. La dirección de la consola seguirá guardada.</p><p id="reset-setup-status" role="status"></p><div class="actions"><button id="cancel-reset-setup" type="button">Cancelar</button><button id="confirm-reset-setup" type="button" class="primary">Respaldar y reiniciar</button></div></dialog><dialog id="restore-setup-dialog" aria-labelledby="restore-setup-title"><h2 id="restore-setup-title">Restaurar configuración</h2><p id="restore-setup-description"></p><p>Se restaurarán el conexión con la consola, los perfiles locales de Uso a distancia, las identidades de mandos y las elecciones guardadas en ese respaldo. Se respaldarán primero la configuración y los emparejamientos locales actuales.</p><p id="restore-setup-status" role="status"></p><div class="actions"><button id="cancel-restore-setup" type="button">Cancelar</button><button id="confirm-restore-setup" type="button" class="primary">Restaurar respaldo</button></div></dialog><dialog id="jailbreak-ready-dialog" aria-label="Preparar consola"><h2>Consola liberada</h2><p>Para continuar, la PS5 debe estar encendida y liberada, con el cargador ELF activo. Al confirmar, PS5 Connect iniciará el servicio de consola solo si todavía no responde.</p><p id="jailbreak-ready-status" role="status"></p><div id="ava-pairing" hidden><p>El servicio de comunicación de la consola debe emparejarse con Home Assistant. Abre su ventana de emparejamiento en la consola e introduce aquí el código de seis dígitos.</p><label for="ava-pairing-code">Código de emparejamiento</label><input id="ava-pairing-code" type="text" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="off"><div class="actions"><button id="finish-ava-pairing" type="button" class="primary">Emparejar consola</button></div></div><div class="actions"><button id="close-jailbreak-ready" type="button">Cerrar</button><button id="confirm-jailbreak-ready" type="button" class="primary">Ya tengo mi consola liberada</button></div></dialog>`;
    this.q = s => root.querySelector(s);
    this.q("input").oninput = () => this.grid();
    this.q("#update-console-elf").onclick = () => void this.updateConsoleElf();
    this.q("#refresh-users").onclick = () => this.loadUsers(true);
    this.q("#generate-pin").onclick = () => this.generatePin();
    this.q("#show-code").onclick = () => this.showPad("code");
    this.q("#show-controller").onclick = () => this.showPad("live");
    this.q("#pad-dialog").addEventListener("close", event => {
      void this.closeLivePad();
      event.target.replaceChildren();
    });
    this.q("#tab-panel").onclick = () => this.showView("panel");
    this.q("#tab-setup").onclick = () => this.showView("setup");
    this.q("#main-tabs").onkeydown = event => {
      if(!this.panelReady||!this.ha?.user?.is_admin||!["ArrowLeft","ArrowRight","Home","End"].includes(event.key))return;
      event.preventDefault();
      const target=event.key==="Home"?"panel":event.key==="End"?"setup":this.setupActive?"panel":"setup";
      this.showView(target);
      this.q("#tab-"+target).focus();
    };
    this.q("#refresh-setup").onclick = () => this.loadSetup(true);
    this.q("#open-maintenance").onclick = () => this.q("#maintenance-dialog").showModal();
    this.q("#close-maintenance").onclick = () => this.q("#maintenance-dialog").close();
    this.q("#open-reset-setup").onclick = () => {
      this.q("#reset-setup-status").textContent="";
      this.q("#reset-setup-dialog").showModal();
    };
    this.q("#cancel-reset-setup").onclick = () => this.q("#reset-setup-dialog").close();
    this.q("#confirm-reset-setup").onclick = () => this.resetSetup();
    this.q("#open-restore-setup").onclick = () => this.confirmRestoreSetup();
    this.q("#cancel-restore-setup").onclick = () => this.q("#restore-setup-dialog").close();
    this.q("#confirm-restore-setup").onclick = () => this.restoreSetup();
    this.q("#equipment-jailbreak").onchange = () => this.validateEquipment();
    this.q("#equipment-controller").onchange = () => this.validateEquipment();
    this.q("#save-equipment").onclick = () => this.saveEquipment();
    this.q("#close-jailbreak-ready").onclick = () => this.q("#jailbreak-ready-dialog").close();
    this.q("#confirm-jailbreak-ready").onclick = () => this.confirmJailbreakReady();
    this.q("#finish-ava-pairing").onclick = () => this.finishAvaPairing();
    this.q("#prepare-user").onclick = () => this.prepareSetupUser();
    this.q("#rp-code-profile").onclick = () => this.showSetupPasscode();
    this.q("#rp-profile").oninput = () => {
      this.remotePlaySessionVerified=false;
      this.q("#rp-status").textContent="";
      this.rpPasscode="";
      this.renderSetupPasscode();
      this.validateRemotePlay();this.renderSetupSteps();
    };
    this.q("#rp-account").oninput = () => this.validateRemotePlay();
    this.q("#rp-pin").oninput = () => this.validateRemotePlay();
    this.q("#rp-generate-pin").onclick = () => this.generateSetupPin();
    this.q("#rp-code").onclick = () => this.showSetupPasscode();
    this.q("#pair-remote-play").onclick = () => this.pairRemotePlay();
    this.q("#verify-remote-play").onclick = () => {
      if(!this.q("#verify-remote-play").disabled)
        return this.verifyExistingRemotePlay(this.remotePlayProfile,this.q("#rp-status"));
    };
    this.q("#continue-remote-play").onclick = () => this.continueRemotePlay();
    this.q("#rp-existing").onchange = () => this.validateRemotePlay();
    this.q("#remove-remote-play").onclick = () => this.confirmRemoveRemotePlay();
    this.q("#cancel-remove-rp").onclick = () => this.q("#remove-rp-dialog").close();
    this.q("#confirm-remove-rp").onclick = () => this.removeRemotePlay();
    this.q("#controller-profile").onchange = () => this.renderControllerProfiles();
    this.q("#open-remove-controller").onclick = () => this.confirmRemoveController();
    this.q("#cancel-remove-controller").onclick = () => this.q("#remove-controller-dialog").close();
    this.q("#confirm-remove-controller").onclick = () => this.removeController();
    this.q("#save-title").onclick = () => this.saveTitle();
    this.q("#retry-library-scan").onclick = () => this.startLibraryScan(true);
    this.q("#setup-controller").onchange = () => this.renderSetupController();
    this.q("#retry-usb").onclick = () => this.checkControllerUSB(true);
    this.q("#authorize-usb-loader").onclick = () => this.q("#usb-loader-consent").showModal();
    this.q("#cancel-usb-loader-consent").onclick = () => this.q("#usb-loader-consent").close();
    this.q("#confirm-usb-loader-consent").onclick = () => {
      this.q("#usb-loader-consent").close();
      void this.checkControllerUSB(true, true);
    };
    this.q("#use-usb").onclick = () => this.showSetupStep("bluetooth");
    this.q("#lab-controller").onchange = () => this.renderSetupController();
    this.q("#import-lab-controller").onclick = () => this.importLabController();
    this.q("#open-verify-controller").onclick = () => this.confirmVerifyController();
    this.q("#cancel-verify-controller").onclick = () => this.q("#verify-controller-dialog").close();
    this.q("#confirm-verify-controller").onclick = () => this.verifySetupController();
    this.q("#save-switch").onclick = () => this.saveSwitch();
    this.q("#retry-dashboard").onclick = () => this.finishSetup();
    this.q("#complete-panel").onclick = () => this.openFinishedPanel();
    this.q("#complete-shutdown").onclick = () => this.shutdownAfterSetup();
    this.q("#setup-complete").oncancel = event => { if(this.shuttingDown)event.preventDefault(); };
    this.q("#setup-start").onclick = async () => {
      const result=this.q("#setup-power-result");
      result.textContent="Solicitando encendido…";
      const verified=await this.startConsole();
      result.textContent=verified===true?"La consola respondió como encendida.":
        verified==="on_after_error"?"La PS5 está encendida, pero no se pudo confirmar la secuencia completa.":
        verified==="rest_wake"?"La consola salió de reposo. Apágala completamente para probar el encendido desde cero.":
        verified==="already_on"?"La consola ya estaba encendida. Apágala antes de probar el encendido.":
        verified===null?"Solicitud enviada. Comprueba el estado de la consola.":
        "No se pudo verificar el encendido. Comprueba la consola antes de repetir.";
    };
    this.q("#setup-title").onclick = () => this.openTitlePicker();
    this.q("#close-title-picker").onclick = () => this.q("#title-picker").close();
    this.q("#title-picker").addEventListener("close", () => this.titleObserver?.disconnect());
    this.q("#title-search").oninput = () => this.filterTitleOptions();
    for(const id of ["setup-user","setup-title","setup-switch"]){
      this.q("#"+id).onchange = () => {
        const uid=this.q("#setup-user").value;
        this.setupChoice={uid:uid?Number(uid):null,
          title_id:this.q("#setup-title").value||null,
          switch_entity_id:this.q("#setup-switch").value};
        if(id==="setup-user"){
          this.remotePlaySessionVerified=false;
          this.q("#rp-status").textContent="";
          this.q("#prepare-user-status").textContent="";
          this.q("#rp-pin").value="";
          this.rpPasscode="";
          this.renderSetupPasscode();
        }
        if(id==="setup-switch")this.q("#save-switch-status").textContent="";
        this.q("#setup-notice").textContent="";
        this.validateSetup();
        this.renderSetupSteps();
      };
    }
    for (const key of ["all","recent"]) this.q("#"+key).onclick = () => {
      this.recent = key === "recent";
      this.q("#all").classList.toggle("selected",!this.recent);
      this.q("#recent").classList.toggle("selected",this.recent);
      this.grid();
    };
  }
  renderEquipment(){
    const saved=this.equipmentStored||{};
    this.q("#equipment-jailbreak").value=typeof saved.has_jailbreak==="boolean"?(saved.has_jailbreak?"yes":"no"):"";
    this.q("#equipment-controller").value=saved.controller_type||"";
    this.q("#rp-manual-fields").hidden=saved.has_jailbreak!==false;
    this.q("#rp-generate-pin").hidden=saved.has_jailbreak===false;
    this.validateRemotePlay();
    this.validateEquipment();
    this.renderSetupController();
    this.renderSetupSteps();
  }
  setupSteps(){
    const steps=[["equipment","Equipamiento"]];
    if(this.equipmentStored?.has_jailbreak!==false)steps.push(["profile","Perfil"]);
    steps.push(["rp","Uso a distancia"]);
    if(this.equipmentStored?.has_jailbreak!==false)steps.push(["application","Aplicación"]);
    else steps.push(["library","Biblioteca"]);
    if(["dualshock4","dualsense","existing"].includes(this.equipmentStored?.controller_type))
      steps.push(["controller","Mando USB"],["bluetooth","Verificar Bluetooth"]);
    steps.push(["switch","Enchufe"],["summary","Estado"]);
    return steps;
  }
  remotePlayComplete(){
    return this.remotePlayReady===true&&!!this.remotePlayProfile&&
      (this.equipmentStored?.has_jailbreak===true?
        this.remotePlayProfile==="user_"+this.setupStored?.uid:
        this.equipmentStored?.has_jailbreak===false&&
        this.q("#rp-profile").value.trim()===this.remotePlayProfile);
  }
  profileComplete(){
    return this.setupChoice?.uid===this.setupStored?.uid&&
      (this.setupUsers||[]).some(user=>user.uid===this.setupStored?.uid&&
      Number.isInteger(user.slot)&&user.activated===true&&!!user.account_id_b64);
  }
  applicationComplete(){
    return this.setupChoice?.title_id===this.setupStored?.title_id&&
      this.setupCatalogComplete===true&&this.titleNameSaved===true&&
      (this.setupTitles||[]).some(title=>title.title_id===this.setupStored?.title_id);
  }
  hasDS4Record(){
    return this.equipmentStored?.controller_type==="dualshock4"&&
      (this.controllerProfiles||[]).some(row=>row.type==="dualshock4"&&row.has_record===true&&
        ["ps5ctl","bridge"].includes(row.format));
  }
  hasControllerRecord(){
    const kind=this.equipmentStored?.controller_type;
    return (this.controllerProfiles||[]).some(row=>row.has_record===true&&
      ["ps5ctl","bridge"].includes(row.format)&&
      (kind==="existing"||row.type===kind));
  }
  usbOnly(){
    return this.equipmentStored?.controller_type==="dualshock4"&&!!this.usbController&&
      !this.hasDS4Record()&&(this.controllerProfiles||[]).some(row=>
        row.type==="dualshock4"&&row.name===this.usbController&&row.format==="ps5ctl"&&row.has_record===false);
  }
  usbPrepared(){
    return this.usbOnly();
  }
  controllerStepReady(){
    return this.controllerComplete();
  }
  controllerComplete(){
    return this.controllerVerified===true&&
      (this.controllerProfiles||[]).some(row=>row.name===this.controllerName&&row.has_record&&
        ["ps5ctl","bridge"].includes(row.format)&&
        (this.equipmentStored?.controller_type==="existing"||
          row.type===this.equipmentStored?.controller_type));
  }
  switchComplete(){
    const saved=this.setupStored;
    return saved?.switch_configured===true&&
      (this.setupChoice?.switch_entity_id||"")===(saved.switch_entity_id||"")&&
      (!saved.switch_entity_id||
      ["on","off"].includes(this.ha?.states[saved.switch_entity_id]?.state));
  }
  suggestedSetupStep(){
    if(typeof this.equipmentStored?.has_jailbreak!=="boolean"||
      this.equipmentStored.has_jailbreak&&this.jailbreakReady===false)return "equipment";
    if(this.equipmentStored.has_jailbreak&&!this.profileComplete())return "profile";
    if(!this.remotePlayComplete())return "rp";
    if(this.equipmentStored.has_jailbreak&&!this.applicationComplete())return "application";
    if(!this.equipmentStored.has_jailbreak&&this.libraryScanComplete!==true)return "library";
    if(!["dualshock4","dualsense","existing"].includes(this.equipmentStored.controller_type))
      return "equipment";
    if(!this.controllerStepReady())return this.usbOnly()||this.hasControllerRecord()||
      this.equipmentStored.controller_type!=="dualshock4"?"bluetooth":"controller";
    if(!this.switchComplete())return "switch";
    return "summary";
  }
  setupNavigationLimit(){
    const steps=this.setupSteps();
    const ready=this.ha?.states?.[this.cfg?.setup]?.state==="ready";
    if(ready&&this.avaOnline===false)return steps.length-1;
    return steps.findIndex(([name])=>name===this.suggestedSetupStep());
  }
  renderSetupSteps(){
    const steps=this.setupSteps(),available=this.suggestedSetupStep();
    const limit=this.setupNavigationLimit();
    if(!steps.some(([name])=>name===this.setupStep)||
      steps.findIndex(([name])=>name===this.setupStep)>limit)this.setupStep=available;
    const current=this.setupStep||available;
    const nav=this.q("#setup-stages");
    nav.replaceChildren(...steps.map(([name,label],index)=>{
      const button=this.node("button",(index+1)+". "+label);
      button.type="button";
      button.disabled=index>limit;
      if(name===current)button.setAttribute("aria-current","step");
      button.onclick=()=>this.showSetupStep(name);
      return button;
    }));
    const active=nav.children[steps.findIndex(([name])=>name===current)];
    if(active&&nav.scrollWidth>nav.clientWidth){
      const rect=active.getBoundingClientRect(),bounds=nav.getBoundingClientRect();
      if(rect.left<bounds.left||rect.right>bounds.right)
        nav.scrollLeft+=rect.left-bounds.left-(bounds.width-rect.width)/2;
    }
    const cards={equipment:"#equipment-card",profile:"#profile-card",rp:"#remote-play-card",
      application:"#application-card",library:"#library-card",controller:"#controller-card",
      switch:"#switch-card",summary:"#setup-summary"};
    const visible=current==="bluetooth"?"controller":current;
    for(const [name,selector] of Object.entries(cards))this.q(selector).hidden=name!==visible;
    this.renderSummaryPowerTest();
    this.q("#usb-success").hidden=current!=="switch"||!this.usbOnly();
    if(current==="switch"){this.renderSetupSwitches();this.validateSetup();}
    if(current==="application"&&this.avaOnline!==false&&
      !this.catalogLoaded&&!this.catalogLoading)
      void this.loadCatalog();
    if(current==="library"&&this.remotePlayComplete()&&this.libraryScanComplete!==true&&
      !this.libraryScanAttempted&&this.libraryScanState!=="running")
      void this.startLibraryScan();
    if(current==="library")this.renderLibraryScan();
    if(visible==="controller")this.renderSetupController();
  }
  showSetupStep(step){
    const steps=this.setupSteps(),limit=this.setupNavigationLimit();
    const index=steps.findIndex(([name])=>name===step);
    if(index<0||index>limit)return;
    this.setupStep=step;
    this.renderSetupSteps();
    const focus={equipment:"#equipment-jailbreak",profile:"#setup-user",
      rp:this.remotePlayComplete()?"#continue-remote-play":"#rp-pin",
      application:"#setup-title",library:"#library-scan-progress",
      controller:this.usbPrepared()?"#use-usb":this.q("#controller-usb").hidden?"#setup-controller":"#retry-usb",
      bluetooth:this.q("#controller-saved").hidden?"#controller-heading":"#setup-controller",
      switch:"#setup-switch",summary:"#setup-summary h3"};
    const target=this.q(focus[step]);
    if(step==="summary"||step==="library"||step==="bluetooth")target.tabIndex=-1;
    target.focus();
  }
  validateEquipment(){
    const mode=this.q("#equipment-jailbreak").value;
    const controller=this.q("#equipment-controller").value;
    this.q("#save-equipment").disabled=this.equipmentSaving||!this.ha?.user?.is_admin||
      !["yes","no"].includes(mode)||!["dualsense","dualshock4","existing"].includes(controller);
  }
  async saveEquipment(){
    this.validateEquipment();
    const button=this.q("#save-equipment");
    if(button.disabled)return;
    const has_jailbreak=this.q("#equipment-jailbreak").value==="yes";
    const controller_type=this.q("#equipment-controller").value;
    const previousRoute=this.equipmentStored?.has_jailbreak;
    const previousControllerType=this.equipmentStored?.controller_type;
    this.equipmentSaving=true;button.classList.add("loading");this.validateEquipment();
    this.q("#equipment-notice").textContent="Guardando equipamiento…";
    try{
      const answer=await this.ha.callService("ps5_connect","save_equipment",
        {entry_id:this.cfg.entry,has_jailbreak,controller_type},undefined,true,true);
      const saved=this.serviceResult(answer);
      if(saved?.has_jailbreak!==has_jailbreak||saved?.controller_type!==controller_type)
        throw new Error("La elección guardada no coincide");
      this.equipmentStored={has_jailbreak,controller_type};
      if(has_jailbreak!==previousRoute)this.remotePlaySessionVerified=false;
      if(controller_type!==previousControllerType){this.controllerName="";this.controllerVerified=false;
        this.usbController="";this.usbAttempted=false;
        this.bluetoothStartAvailable=false;}
      this.libraryScanComplete=false;this.libraryScanAttempted=false;
      this.libraryScanState="idle";this.libraryScanProgress=null;
      this.q("#rp-manual-fields").hidden=has_jailbreak;
      this.q("#rp-generate-pin").hidden=!has_jailbreak;
      this.jailbreakReady=!has_jailbreak;
      this.q("#equipment-notice").textContent="Equipamiento guardado.";
      this.validateSetup();
      this.renderSetupController();
      this.renderSetupSteps();
      if(has_jailbreak){
        this.q("#jailbreak-ready-status").textContent="";
        this.q("#ava-pairing").hidden=true;
        this.q("#ava-pairing-code").value="";
        this.q("#confirm-jailbreak-ready").hidden=false;
        this.q("#jailbreak-ready-dialog").showModal();
      }else this.showSetupStep("rp");
    }catch(error){
      this.q("#equipment-notice").textContent=this.serviceError(
        error,"No se pudo guardar el equipamiento. Vuelve a intentarlo.");
    }finally{this.equipmentSaving=false;button.classList.remove("loading");this.validateEquipment();}
  }
  async confirmJailbreakReady(){
    const button=this.q("#confirm-jailbreak-ready"),status=this.q("#jailbreak-ready-status");
    if(button.disabled)return;
    button.disabled=true;button.classList.add("loading");
    status.textContent="Comprobando la conexión con la consola…";
    try{
      const answer=await this.ha.callService("ps5_connect","check_direct",
        {entry_id:this.cfg.entry},undefined,true,true);
      const result=this.serviceResult(answer);
      if(result?.needs_pairing===true){
        status.textContent="Comprobando la conexión; si falta, iniciando el servicio de consola…";
        const started=await this.ha.callService("ps5_connect","start_ps5upload",
          {entry_id:this.cfg.entry,confirmed:true},undefined,true,true);
        if(this.serviceResult(started)?.listening!==true)
          throw new Error("El servicio de consola no empezó a responder");
      }
      if(result?.reachable!==true&&!result?.needs_pairing)
        throw new Error("El servicio de consola no responde por AVA1. Comprueba que la consola esté encendida y vuelve a intentarlo.");
      if(result?.needs_pairing){
        status.textContent="Iniciando el conexión con la consola…";
        const begin=await this.ha.callService("ps5_connect","begin_ava_pairing",
          {entry_id:this.cfg.entry},undefined,true,true);
        const pairing=this.serviceResult(begin);
        if(pairing?.paired===true){await this.markAvaReady();return;}
        if(pairing?.code_required!==true)throw new Error("No se abrió el emparejamiento");
        this.q("#ava-pairing").hidden=false;
        button.hidden=true;
        status.textContent="Introduce el código de seis dígitos antes de que expire la sesión.";
        this.q("#ava-pairing-code").focus();
        return;
      }
      if(result?.reachable!==true){
        const retry=await this.ha.callService("ps5_connect","check_direct",
          {entry_id:this.cfg.entry},undefined,true,true);
        if(this.serviceResult(retry)?.reachable!==true)
          throw new Error("La conexión AVA1 no quedó verificada");
      }
      await this.markAvaReady();
    }catch(error){
      status.textContent=this.serviceError(error,
        "No se pudo verificar la conexión con la consola. Comprueba la conexión y vuelve a intentarlo.");
    }finally{button.disabled=false;button.classList.remove("loading");}
  }
  async finishAvaPairing(){
    const code=this.q("#ava-pairing-code").value.trim();
    const button=this.q("#finish-ava-pairing"),status=this.q("#jailbreak-ready-status");
    if(button.disabled)return;
    if(!/^[0-9]{6}$/.test(code)){
      status.textContent="Introduce exactamente seis dígitos visibles.";return;
    }
    button.disabled=true;button.classList.add("loading");
    status.textContent="Verificando el emparejamiento…";
    try{
      const answer=await this.ha.callService("ps5_connect","finish_ava_pairing",
        {entry_id:this.cfg.entry,code},undefined,true,true);
      if(this.serviceResult(answer)?.paired!==true)throw new Error("Emparejamiento sin verificar");
      await this.markAvaReady();
    }catch{
      status.textContent="No se pudo emparejar. Abre una nueva ventana de emparejamiento y vuelve a intentarlo.";
      this.q("#ava-pairing").hidden=true;
      this.q("#confirm-jailbreak-ready").hidden=false;
    }finally{button.disabled=false;button.classList.remove("loading");}
  }
  async markAvaReady(){
    this.jailbreakReady=true;
    this.q("#jailbreak-ready-dialog").close();
    this.q("#equipment-notice").textContent="Consola liberada y conexión disponible. Selecciona el perfil.";
    await this.loadSetup(true);
    this.showSetupStep("profile");
  }
  showView(view){
    if(view==="panel"&&!this.panelReady)return;
    if(view==="setup"&&!this.ha?.user?.is_admin)return;
    this.setupActive=view==="setup";
    this.q("#panel-view").hidden=view!=="panel";
    this.q("#setup-view").hidden=!this.setupActive;
    this.q("#setup-pending").hidden=view!=="pending";
    if(!this.setupActive)this.q("#maintenance-dialog").close();
    for(const name of ["panel","setup"]){
      const button=this.q("#tab-"+name),selected=name===view;
      button.classList.toggle("selected",selected);
      button.setAttribute("aria-selected",String(selected));
      button.tabIndex=selected?0:-1;
    }
    if(this.setupActive){
      if(!this.setupLoaded)this.renderSetupSteps();
      this.renderSetupSwitches();
      if(this.setupStatusRetryPending&&this.avaOnline===false&&!this.setupLoading){
        this.setupStatusRetryPending=false;void this.loadSetup(true,true);
      }else if(this.setupRefreshPending&&this.avaOnline===true&&!this.setupLoading){
        this.setupRefreshPending=false;void this.loadSetup(true);
      }else if(!this.setupLoaded&&!this.setupLoading)void this.loadSetup();
    }else if(view==="panel"){
      void this.loadPanelPowerStatus(true);
      if(this.profileOnline&&!this.profilesLoaded&&!this.profilesLoading)void this.loadUsers();
      if(this.profileOnline&&!this.pinLoaded&&!this.pinPolling)void this.loadPinStatus();
    }
  }
  syncAccess(ready,admin){
    if(this.panelReady===ready&&this.setupAdmin===admin)return;
    this.panelReady=ready;
    this.setupAdmin=admin;
    this.q("#status").hidden=!ready;
    this.q("#diagnostics").hidden=!ready;
    // Only the standalone setup route has tabs. The Lovelace card is the daily panel.
    this.q("#main-tabs").hidden=!ready||!admin||!this.cfg.dashboard;
    this.q("#tab-panel").hidden=!ready;
    this.q("#tab-setup").hidden=!admin;
    if(!ready){
      this.q("#setup-pending").textContent="Un administrador debe terminar la configuración de PS5 Connect.";
      if(!admin||!this.setupActive)this.showView(admin?"setup":"pending");
    }else if(!this.setupActive||!admin){
      this.showView("panel");
    }
  }
  setupOption(value,label,disabled=false){
    const option=this.node("option",label);option.value=String(value);option.disabled=disabled;
    return option;
  }
  renderSetupSwitches(force=false){
    const allowed=Array.isArray(this.externalSwitchIds)?new Set(this.externalSwitchIds):null;
    const rows=Object.values(this.ha?.states||{}).filter(item=>item.entity_id?.startsWith("switch.")&&
      (!allowed||allowed.has(item.entity_id)));
    const signature=JSON.stringify([this.externalSwitchIds,rows.map(item=>
      [item.entity_id,item.attributes?.friendly_name,item.state])]);
    if(!force&&signature===this.setupSwitchSignature)return;
    this.setupSwitchSignature=signature;
    const select=this.q("#setup-switch"),chosen=this.setupChoice?.switch_entity_id||"";
    const switches=rows.map(item=>{
      const id=item.entity_id,name=item.attributes?.friendly_name||id;
      const available=item.state==="on"||item.state==="off";
      const preferred=PS5_SWITCH.test(name)||PS5_SWITCH.test(id);
      return {id,name,available,preferred};
    }).sort((a,b)=>b.available-a.available||b.preferred-a.preferred||
      a.name.localeCompare(b.name,"es",{sensitivity:"base",numeric:true})||a.id.localeCompare(b.id));
    const options=switches.map(({id,name,available})=>
      this.setupOption(id,name+" · "+id+(available?"":" · Sin conexión"),!available));
    select.replaceChildren(this.setupOption("","Sin enchufe"),...options);
    if(chosen&&!switches.some(item=>item.id===chosen))
      select.append(this.setupOption(chosen,"Ya no disponible · "+chosen,true));
    select.value=chosen;
    this.setupSwitchCount=switches.filter(item=>item.available).length;
    this.q("#setup-switch-count").textContent=this.setupSwitchCount+" interruptor"+
      (this.setupSwitchCount===1?" disponible.":"es disponibles.");
    this.validateSetup();
  }
  titleDetails(title){
    const details=this.node("span","","app-details");
    details.append(this.node("span",title.title_name||title.title_id),this.node("small",title.title_id));
    return details;
  }
  renderSelectedTitle(){
    const button=this.q("#setup-title"),id=this.setupChoice?.title_id||"";
    button.value=id;
    const title=(this.setupTitles||[]).find(item=>item.title_id===id);
    if(title)button.replaceChildren(this.cover(id,title.title_name),this.titleDetails(title));
    else button.textContent=id?"Título guardado ya no disponible · "+id:"Elige una aplicación";
  }
  openTitlePicker(){
    const picker=this.q("#title-picker"),list=this.q("#title-options");
    this.q("#title-search").value="";
    this.titleObserver?.disconnect();
    // Only fetch thumbnails for the visible rows and the next few scroll positions.
    this.titleObserver=typeof IntersectionObserver==="undefined"?null:
      new IntersectionObserver((entries,observer)=>{
        for(const {target,isIntersecting} of entries){
          if(!isIntersecting)continue;
          observer.unobserve(target);
          target.firstElementChild.replaceWith(this.cover(target.value,target.dataset.name));
        }
      },{root:list,rootMargin:"160px"});
    const rows=(this.setupTitles||[]).map(title=>{
      const id=title.title_id,name=title.title_name||id;
      const row=this.button("",()=>{
        const trigger=this.q("#setup-title");
        trigger.value=id;
        picker.close();
        trigger.onchange();
        this.renderSelectedTitle();
      },"app-option");
      row.type="button";row.value=id;row.dataset.name=name;
      row.setAttribute("aria-pressed",String(id===this.setupChoice?.title_id));
      row.append(this.titleObserver?this.node("span","","fallback"):this.cover(id,name),this.titleDetails(title));
      return row;
    });
    list.replaceChildren(...rows);
    this.filterTitleOptions();
    picker.showModal();
    for(const row of rows)this.titleObserver?.observe(row);
  }
  filterTitleOptions(){
    const term=this.q("#title-search").value.trim().toLowerCase();
    const list=this.q("#title-options");
    let matches=0;
    for(const row of list.children){
      row.hidden=!(row.dataset.name+" "+row.value).toLowerCase().includes(term);
      if(!row.hidden)matches++;
    }
    this.q("#title-empty").hidden=matches>0;
    list.scrollTop=0;
  }
  renderSetup(){
    const userSelect=this.q("#setup-user"),selectedUid=this.setupChoice?.uid;
    userSelect.replaceChildren(this.setupOption("","Elige un perfil"));
    for(const user of this.setupUsers||[]){
      const identifiable=Number.isInteger(user.slot)&&
        (user.activated?!!user.account_id_b64:!user.account_id_hex);
      userSelect.append(this.setupOption(user.uid,user.name||user.uid_hex||"Usuario "+user.uid,!identifiable));
    }
    if(selectedUid!=null&&!(this.setupUsers||[]).some(user=>user.uid===selectedUid))
      userSelect.append(this.setupOption(selectedUid,
        this.avaOnline===false?"Perfil guardado · espera conexión con la consola":
          "Perfil guardado ya no disponible",true));
    userSelect.value=selectedUid==null?"":String(selectedUid);
    this.renderSelectedTitle();
    this.renderSetupSwitches(true);
    this.renderSetupPasscode();
    this.validateSetup();
  }
  validateSetup(){
    const message=this.q("#setup-validation"),choice=this.setupChoice||{};
    const jailbreak=this.equipmentStored?.has_jailbreak===true;
    this.q("#setup-user").disabled=!!this.setupPreparing;
    this.q("#setup-title").disabled=!!this.setupTitleSaving||!!this.catalogLoading||!this.setupTitles?.length;
    this.q("#setup-switch").disabled=!!this.setupSwitchSaving;
    const matches=(this.setupUsers||[]).filter(item=>item.uid===choice.uid),user=matches[0];
    const validUser=matches.length===1&&Number.isInteger(user.slot)&&user.activated&&!!user.account_id_b64;
    const prepare=this.q("#prepare-user");
    prepare.disabled=typeof this.equipmentStored?.has_jailbreak!=="boolean"||
      this.jailbreakReady===false||!this.setupLoaded||!this.online||!this.ha?.user?.is_admin||matches.length!==1||this.setupLoading||this.setupPreparing||
      !(Number.isInteger(user.slot)&&(user.activated?!!user.account_id_b64:!user.account_id_hex));
    prepare.classList.toggle("loading",!!this.setupPreparing);
    const validTitle=(this.setupTitles||[]).filter(item=>item.title_id===choice.title_id).length===1;
    const titleButton=this.q("#save-title");
    titleButton.disabled=!jailbreak||this.jailbreakReady===false||!this.setupLoaded||!this.online||
      !this.ha?.user?.is_admin||this.setupCatalogComplete!==true||!validUser||
      this.setupStored?.uid!==choice.uid||!validTitle||!!this.setupLoading||
      !!this.catalogLoading||!!this.setupTitleSaving;
    titleButton.classList.toggle("loading",!!this.setupTitleSaving);
    const validSwitch=!choice.switch_entity_id||choice.switch_entity_id.startsWith("switch.")&&
      ["on","off"].includes(this.ha?.states[choice.switch_entity_id]?.state);
    const switchButton=this.q("#save-switch");
    switchButton.disabled=typeof this.equipmentStored?.has_jailbreak!=="boolean"||
      !this.ha?.user?.is_admin||!this.controllerStepReady()||!validSwitch||!!this.setupSwitchSaving;
    switchButton.classList.toggle("loading",!!this.setupSwitchSaving);
    const savedNotice=this.usbOnly()?"Configuración guardada. Encendido Bluetooth pendiente.":
      "Configuración guardada. Apaga la consola y prueba Encender.";
    message.textContent=typeof this.equipmentStored?.has_jailbreak!=="boolean"?"Guarda el equipamiento para continuar.":
      !jailbreak?(!this.remotePlayComplete()?"Registra Uso a distancia para continuar.":
        !this.libraryScanComplete?"Espera a que termine el escaneo gradual de títulos.":
        !this.controllerStepReady()?"Verifica el mando Bluetooth guardado para continuar.":
        !validSwitch?"El enchufe guardado ya no está disponible.":
        !this.setupStored?.switch_configured?"Guarda la elección del enchufe para continuar.":
        savedNotice):
      this.jailbreakReady===false?"Confirma que la consola está liberada y el servicio de consola responde.":
      !this.setupLoaded?"Carga los datos para continuar.":!this.online?"La consola no responde.":
      !validUser||this.setupStored?.uid!==choice.uid?(user?"Pulsa Continuar con este perfil para verificarlo.":"Elige un perfil de la consola."):
      !this.remotePlayComplete()?"Registra Uso a distancia para continuar.":
      this.catalogLoading?"Leyendo aplicaciones instaladas…":
      !this.setupCatalogComplete?"El catálogo de títulos está incompleto. Pulsa Actualizar datos para reintentar.":
      !validTitle?"Elige una aplicación del catálogo.":
      this.setupStored?.title_id!==choice.title_id?"Pulsa Continuar con esta aplicación para guardarla.":
      !this.controllerStepReady()?"Verifica el mando Bluetooth guardado para continuar.":
      !validSwitch?"El enchufe guardado ya no está disponible.":
      !this.setupStored?.switch_configured?"Indica si usarás un enchufe y pulsa Guardar elección de enchufe.":
      savedNotice;
    this.renderSetupDiagnostics();
    this.validateRemotePlay();
    return validUser&&validTitle&&validSwitch;
  }
  async saveSwitch(){
    this.validateSetup();
    if(this.q("#save-switch").disabled)return;
    const switch_entity_id=this.q("#setup-switch").value;
    this.setupSwitchSaving=true;this.validateSetup();
    this.q("#save-switch-status").textContent="Guardando enchufe…";
    try{
      const answer=await this.ha.callService("ps5_connect","save_switch",
        {entry_id:this.cfg.entry,switch_entity_id},undefined,true,true);
      const result=this.serviceResult(answer);
      if(result?.switch_entity_id!==switch_entity_id)
        throw new Error("La elección guardada no coincide");
      this.setupStored={...(this.setupStored||{}),switch_entity_id,switch_configured:true};
      this.setupChoice={...(this.setupChoice||{}),switch_entity_id};
      this.q("#save-switch-status").textContent="Enchufe guardado.";
      if(this.suggestedSetupStep()==="summary"){
        this.showSetupStep("summary");
        if(result.dashboard_ready===true)await this.finishSetup();
      }
    }catch{
      this.q("#save-switch-status").textContent="No se pudo guardar el enchufe. Comprueba que sigue disponible.";
    }finally{this.setupSwitchSaving=false;this.validateSetup();}
  }
  async finishSetup(){
    if(!this.setupActive||this.setupStep!=="summary"||!this.ha?.user?.is_admin||
      !this.controllerComplete()||this.suggestedSetupStep()!=="summary"){
      if(this.setupActive)this.showSetupStep(this.suggestedSetupStep());
      return;
    }
    if(this.cfg.dashboard&&!await this.createDashboard())return;
    this.q("#complete-error").textContent="";
    this.renderCompletion();
    const dialog=this.q("#setup-complete");
    if(!dialog.open)dialog.showModal();
  }
  canShutdown(){
    return !!this.ha?.user?.is_admin&&this.online===true&&
      this.ha.states[this.cfg.library]?.attributes?.console_power===true;
  }
  canStartFromOff(){
    const previous=this.cfg.start_button&&this.ha.states[this.cfg.start_button];
    return this.bluetoothStartAvailable===true||!!previous&&previous.state!=="unavailable";
  }
  renderCompletion(){
    const shutdown=this.q("#complete-shutdown"),panel=this.q("#complete-panel");
    const canStart=this.canStartFromOff(),canStop=this.canShutdown()||this.shuttingDown===true;
    this.q("#complete-title").textContent=canStart?"¡Ya está todo listo!":"¡Configuración guardada!";
    this.q("#complete-detail").textContent=canStart?
      (canStop?"Ahora puedes apagar tu PS5 y volver a encenderla desde el panel.":
        "Cuando la PS5 esté completamente apagada, pulsa Encender en el panel."):
      this.startUnavailableReason();
    this.q("#complete-note").textContent=canStop?
      (canStart?"Guarda tu partida antes de apagar.":"Si apagas la PS5, tendrás que encenderla manualmente."):
      "El apagado desde el panel no está disponible en este momento.";
    panel.disabled=!!this.shuttingDown;
    panel.classList.toggle("primary",!canStop);
    shutdown.hidden=!canStop;
    shutdown.disabled=!!this.busy;
    shutdown.textContent=this.shuttingDown?"Apagando…":"Apagar";
  }
  openFinishedPanel(){
    this.q("#setup-complete").close();
    const path=this.cfg.dashboard?.path;
    if(!path){
      this.showView("panel");
      return;
    }
    const target="/"+path;
    if(!this.ha.panels?.[path]){
      window.location.assign(target);
      return;
    }
    window.history.replaceState(null,"",target);
    window.dispatchEvent(new CustomEvent("location-changed",{detail:{replace:true}}));
  }
  async shutdownAfterSetup(){
    const dialog=this.q("#setup-complete");
    if(!dialog.open||this.busy||!this.canShutdown())return;
    this.busy=this.shuttingDown=true;
    this.q("#complete-error").textContent="";
    this.renderCompletion();
    try{
      await this.ha.callService("ps5_connect","power",{action:"shutdown",entry_id:this.cfg.entry});
    }catch{
      this.q("#complete-error").textContent="No se pudo confirmar el apagado. Comprueba la consola antes de repetirlo.";
      return;
    }finally{
      this.busy=this.shuttingDown=false;
      this.renderCompletion();
    }
    if(dialog.open&&this.isConnected)this.openFinishedPanel();
  }
  async createDashboard(){
    // Only the final save or an explicit retry can create a Lovelace dashboard.
    const {dashboard,entry,player,library,setup,art,start_button}=this.cfg;
    if(!dashboard||!this.ha.user?.is_admin||this.setupStep!=="summary"||this.creatingDashboard)return;
    const {path:url_path,title,module}=dashboard;
    const status=this.q("#dashboard-status"),retry=this.q("#retry-dashboard"),link=this.q("#dashboard-link");
    this.creatingDashboard=true;
    retry.hidden=link.hidden=true;
    status.textContent="Preparando el tablero de PS5 Connect…";
    try{
      const call=(type,data={})=>this.ha.callWS({type,...data});
      const dashboards=await call("lovelace/dashboards/list");
      const existing=dashboards.find(item=>item.url_path===url_path);
      let saved=false;
      if(existing){
        let config;
        try{config=await call("lovelace/config",{url_path});}
        catch(error){
          // Resume an interrupted first save only for an empty dashboard we just created.
          if(error?.code!=="config_not_found"||!existing.id||existing.id!==this.pendingDashboard)throw error;
        }
        if(config!==undefined){
          saved=config.views?.some(view=>view.cards?.some(card=>
            card.type==="custom:ps5-connect-panel"&&card.entry===entry));
          if(!saved){
            status.textContent="Otro tablero ya usa esa dirección. Se conservó su contenido.";
            return;
          }
        }
      }
      const resources=await call("lovelace/resources");
      const resource=resources.find(item=>item.url.split("?")[0]===module.split("?")[0]);
      if(!resource){
        await call("lovelace/resources/create",{res_type:"module",url:module});
      }else if(resource.id&&resource.url!==module){
        await call("lovelace/resources/update",{resource_id:resource.id,url:module});
      }
      if(!existing){
        const created=await call("lovelace/dashboards/create",{
          url_path,title,icon:"mdi:sony-playstation",show_in_sidebar:true,require_admin:false});
        this.pendingDashboard=created.id;
      }
      if(!saved){
        const card={type:"custom:ps5-connect-panel",entry,player,library,setup,art,start_button};
        const config={views:[{type:"panel",title,path:"biblioteca",cards:[card]}]};
        await call("lovelace/config/save",{url_path,config});
      }
      this.pendingDashboard=null;
      status.textContent="Tablero de PS5 Connect disponible.";
      link.href="/"+url_path;
      link.hidden=false;
      return true;
    }catch{
      status.textContent="Configuración guardada. No se pudo preparar el tablero de Home Assistant.";
      retry.hidden=false;
    }finally{this.creatingDashboard=false;}
  }
  async prepareSetupUser(){
    this.validateSetup();
    if(this.q("#prepare-user").disabled)return;
    const uid=this.setupChoice.uid;
    this.setupPreparing=true;this.validateSetup();
    this.q("#prepare-user-status").textContent="Comprobando el perfil…";
    try{
      const answer=await this.ha.callService("ps5_connect","prepare_user",
        {entry_id:this.cfg.entry,uid},undefined,true,true);
      const user=this.serviceResult(answer)?.user;
      if(user?.uid!==uid||!user.activated||!user.account_id_b64)
        throw new Error("El perfil no quedó verificado");
      this.setupUsers=this.setupUsers.map(item=>item.uid===uid?user:item);
      this.setupStored={...(this.setupStored||{}),uid};
      const status=this.q("#prepare-user-status");
      status.textContent="Perfil verificado. Comprobando Uso a distancia…";
      this.renderSetup();
      if(this.setupChoice?.uid!==uid)return;
      const target="user_"+uid;
      if(this.remotePlayReady&&this.remotePlayProfile===target){
        status.textContent="Perfil verificado. Uso a distancia ya está emparejado.";
        this.showSetupStep(this.suggestedSetupStep());
        return;
      }
      if((this.remotePlayProfiles||[]).includes(target)){
        status.textContent="Hay un emparejamiento local anterior para este perfil. Revísalo antes de continuar.";
        this.q("#rp-status").textContent="Quita el emparejamiento anterior si ya no corresponde a este perfil y vuelve a registrarlo.";
        this.showSetupStep("rp");
        return;
      }
      status.textContent="Solicitando PIN de Uso a distancia…";
      if(!await this.generateSetupPin(status)){
        this.q("#rp-status").textContent=status.textContent;
        this.showSetupStep("rp");
        return;
      }
      status.textContent="Registrando Uso a distancia…";
      if(!await this.pairRemotePlay(status)){
        this.q("#rp-status").textContent=status.textContent;
        this.showSetupStep("rp");
      }
    }catch{
      this.q("#prepare-user-status").textContent="No se pudo validar este perfil. Actualiza los datos y comprueba su estado en la consola.";
    }finally{this.setupPreparing=false;this.validateSetup();}
  }
  validateRemotePlay(){
    const route=this.equipmentStored?.has_jailbreak;
    const uid=this.setupChoice?.uid;
    const user=(this.setupUsers||[]).find(item=>item.uid===uid);
    const verified=route===true&&this.setupStored?.uid===uid&&
      Number.isInteger(user?.slot)&&user?.activated===true&&!!user?.account_id_b64;
    const profile=this.q("#rp-profile").value.trim();
    const account=this.q("#rp-account").value.trim();
    let validAccount=false;
    try{validAccount=/^[A-Za-z0-9+/]{11}=$/.test(account)&&atob(account).length===8;}catch{}
    const manual=route===false&&/^[A-Za-z0-9._-]{1,32}$/.test(profile)&&validAccount;
    const target=route===true?"user_"+uid:profile;
    const current=this.remotePlayReady===true&&this.remotePlayProfile===target&&
      (route!==true||verified);
    this.q("#pair-remote-play").hidden=current;
    this.q("#rp-pin").hidden=current;
    this.q('label[for="rp-pin"]').hidden=current;
    this.q("#rp-generate-pin").hidden=current||route!==true;
    this.q("#rp-code").disabled=!!this.rpChecking||!!this.rpPairing;
    this.q("#continue-remote-play").hidden=!current;
    const selected=this.q("#rp-existing");
    selected.disabled=!!this.rpChecking||!!this.rpPairing;
    this.q("#continue-remote-play").disabled=!current||selected.disabled||
      selected.value!==this.remotePlayProfile||!this.ha?.user?.is_admin;
    const test=this.q("#verify-remote-play");
    test.hidden=!current;
    test.disabled=this.q("#continue-remote-play").disabled;
    test.classList.toggle("loading",!!this.rpTestingSession);
    this.q("#remove-remote-play").disabled=!!this.rpChecking||!!this.rpPairing;
    this.q("#pair-remote-play").disabled=!this.ha?.user?.is_admin||
      this.remotePlayAvailable!==true||(!verified&&!manual)||
      !/^[0-9]{8}$/.test(this.q("#rp-pin").value.trim())||current||
      !!this.rpPairing||!!this.rpChecking;
    this.q("#pair-remote-play").classList.toggle("loading",!!this.rpPairing);
    this.q("#rp-existing-wrap").hidden=!(this.remotePlayProfiles||[]).length;
    this.q("#rp-generate-pin").disabled=route!==true||!verified||!this.online||
      this.remotePlayAvailable!==true||!!this.rpGenerating;
    this.q("#rp-generate-pin").classList.toggle("loading",!!this.rpGenerating);
    this.q("#rp-help").textContent=current?
      "Perfil emparejado. Puedes probar la sesión si quieres comprobar el código de acceso.":
      route===false?
      "Introduce un nombre local, el ID de cuenta en base64 y el PIN que muestra la consola. Todos los campos son visibles.":
      route===true?"Elige y verifica un perfil; el ID de cuenta se obtiene de la consola. Introduce el PIN de ocho dígitos.":
      "Guarda el equipamiento para configurar Uso a distancia.";
  }
  async verifyExistingRemotePlay(profile,status){
    if(!this.ha?.user?.is_admin||!profile||this.rpChecking)return false;
    this.rpChecking=true;this.rpTestingSession=true;this.validateRemotePlay();
    status.textContent="Comprobando la sesión de Uso a distancia sin pulsar botones…";
    const languages={es:"spa",en:"eng",de:"deu",fr:"fra",it:"ita",nl:"nld"};
    const language=languages[(this.ha?.language||"en").split("-")[0]]||"eng";
    try{
      const data={entry_id:this.cfg.entry,profile,language};
      if(this.rpPasscode)data.passcode=this.rpPasscode;
      const answer=await this.ha.callService("ps5_connect","verify_remote_play",
        data,undefined,true,true);
      const result=this.serviceResult(answer);
      if(result?.verified!==true||result.profile!==profile||
        this.remotePlayProfile!==profile||
        (this.equipmentStored?.has_jailbreak===false&&
          this.q("#rp-profile").value.trim()!==profile))
        throw new Error("La sesión no quedó verificada");
      this.remotePlaySessionVerified=true;
      status.textContent="Sesión de Uso a distancia verificada.";
      this.renderSetupSteps();this.renderSetupDiagnostics();
      return true;
    }catch(error){
      this.remotePlaySessionVerified=false;
      const message=error?.message||"";
      status.textContent=message.startsWith("Uso a distancia: ")?message:
        "No se pudo comprobar la sesión. El perfil sigue emparejado. Revisa la consola y vuelve a verificar.";
      this.renderSetupSteps();this.renderSetupDiagnostics();
      return false;
    }finally{this.rpChecking=false;this.rpTestingSession=false;this.validateRemotePlay();}
  }
  async continueRemotePlay(){
    this.validateRemotePlay();
    const button=this.q("#continue-remote-play"),status=this.q("#rp-status");
    if(!this.remotePlayComplete()||button.disabled)return;
    const profile=this.remotePlayProfile;
    this.rpChecking=true;this.validateRemotePlay();button.classList.add("loading");
    status.textContent="Comprobando el emparejamiento guardado…";
    try{
      const answer=await this.ha.callService("ps5_connect","setup_status",
        {entry_id:this.cfg.entry},undefined,true,true);
      const saved=this.serviceResult(answer);
      if(!saved?.remote_play_ready||saved.remote_play_profile!==profile||
        saved.has_jailbreak!==this.equipmentStored.has_jailbreak||
        (saved.has_jailbreak&&saved.uid!==this.setupStored.uid)||
        !this.remotePlayComplete()||this.remotePlayProfile!==profile){
        status.textContent="El emparejamiento ya no coincide. Pulsa Actualizar datos y revisa el perfil.";
        return;
      }
      status.textContent="Emparejamiento confirmado.";
      this.showSetupStep(this.suggestedSetupStep());
    }catch{
      status.textContent="No se pudo comprobar el emparejamiento guardado. Vuelve a intentarlo.";
    }finally{
      this.rpChecking=false;button.classList.remove("loading");this.validateRemotePlay();
    }
  }
  renderRemotePlayProfiles(){
    const select=this.q("#rp-existing"),previous=select.value;
    const profiles=this.remotePlayProfiles||[];
    select.replaceChildren(...profiles.map(name=>this.setupOption(name,name)));
    select.value=profiles.includes(this.remotePlayProfile)?this.remotePlayProfile:
      profiles.includes(previous)?previous:profiles[0]||"";
    this.q("#rp-existing-wrap").hidden=!profiles.length;
  }
  renderSetupPasscode(){
    const map={"1":["←","Izquierda"],"2":["↑","Arriba"],"3":["→","Derecha"],
      "4":["↓","Abajo"],"5":["R1","R1"],"6":["R2","R2"],
      "7":["L1","L1"],"8":["L2","L2"],"9":["△","Triángulo"],"0":["□","Cuadrado"]};
    for(const selector of ["#rp-code-display","#rp-code-display-profile"]){
      const display=this.q(selector);display.replaceChildren();
      if(!this.rpPasscode){display.append(this.node("small",this.remotePlayReady?
        "Se usará el código guardado, si existe.":"Sin código de acceso"));continue;}
      for(const digit of this.rpPasscode){
        const item=this.node("span","");item.setAttribute("aria-label",map[digit][1]+" ("+digit+")");
        item.append(this.node("strong",map[digit][0]),this.node("small",digit));display.append(item);
      }
    }
  }
  async showSetupPasscode(){
    const dialog=this.q("#pad-dialog");
    dialog.replaceChildren(this.node("p","Cargando mando…","muted"));
    if(!dialog.open)dialog.showModal();
    try{
      await import("/ps5-connect-static/dualsense-pad.mjs?v=0.1.2");
      if(!dialog.open)return;
      const note=this.node("p",this.remotePlayComplete()?
        "Elige los cuatro botones. Pulsa Probar sesión para que la PS5 valide el código si lo solicita.":
        "Elige los cuatro botones. El código se guardará al emparejar el perfil.","pad-explainer");
      const pad=document.createElement("ps5-connect-pad");pad.mode="code";
      pad.value=this.rpPasscode||"";
      pad.addEventListener("ps5-pad-close",()=>dialog.close());
      const actions=this.node("div","","actions");
      actions.append(this.button("Cancelar",()=>dialog.close()),
        this.button("Guardar código de acceso",()=>{
          if(pad.value&&pad.value.length!==4){note.textContent="Elige cuatro botones o limpia el código.";return;}
          if(this.rpPasscode!==pad.value){
            this.remotePlaySessionVerified=false;
            this.q("#rp-status").textContent=pad.value&&this.remotePlayComplete()?
              "Pulsa Probar sesión para comprobar el código modificado. Se guardará si la PS5 lo solicita y lo acepta.":"";
          }
          this.rpPasscode=pad.value;
          this.renderSetupPasscode();this.validateRemotePlay();this.renderSetupSteps();dialog.close();
        },"primary"));
      dialog.replaceChildren(note,pad,actions);
    }catch{
      dialog.replaceChildren(this.node("p","No se pudo cargar el mando visual.","muted"),
        this.button("Cerrar",()=>dialog.close()));
    }
  }
  async generateSetupPin(output){
    this.validateRemotePlay();
    const button=this.q("#rp-generate-pin"),status=output||this.q("#rp-status");
    if(button.disabled){
      status.textContent="No se puede solicitar el PIN. Comprueba la conexión con la consola y la app local, o usa el emparejamiento manual.";
      return false;
    }
    const generation=this.avaGeneration||0;
    const generationIsCurrent=()=>generation===(this.avaGeneration||0)&&this.avaOnline===true;
    this.generatedSetupPinGeneration=undefined;
    this.q("#rp-pin").value="";
    this.rpGenerating=true;this.validateRemotePlay();
    status.textContent="Solicitando PIN a la consola…";
    try{
      const answer=await this.ha.callService("ps5_connect","generate_pin",
        {entry_id:this.cfg.entry,check_account:true},undefined,true,true);
      if(!generationIsCurrent())throw new Error("Console service disconnected during PIN generation");
      let result=this.serviceResult(answer);
      for(let attempt=0;attempt<10&&!/^[0-9]{8}$/.test(result?.pin||"");attempt++){
        if(["failed","timeout"].includes(result?.state))
          throw new Error("La consola rechazó o expiró el PIN");
        status.textContent="Esperando el PIN de la consola…";
        await new Promise(resolve=>setTimeout(resolve,1500));
        if(!generationIsCurrent())throw new Error("Console service disconnected while waiting for PIN");
        const poll=await this.ha.callService("ps5_connect","pin_status",
          {entry_id:this.cfg.entry,check_account:true},undefined,true,true);
        if(!generationIsCurrent())throw new Error("Console service disconnected while reading PIN");
        result=this.serviceResult(poll);
        if(result?.available===false||result?.state==="unavailable")
          throw new Error("Console service is offline");
      }
      if(!/^[0-9]{8}$/.test(result?.pin||""))throw new Error("PIN no disponible");
      if(!generationIsCurrent())throw new Error("Console service disconnected before PIN could be used");
      if(result.account_matches===false){
        this.q("#rp-pin").value="";
        status.textContent="La consola indica otra cuenta para este PIN. Abre el perfil elegido en la PS5 y genera un PIN nuevo.";
        return false;
      }
      this.q("#rp-pin").value=result.pin;
      this.generatedSetupPinGeneration=generation;
      status.textContent=output?"PIN recibido. Registrando Uso a distancia…":
        "PIN recibido. Comprueba el código de acceso y empareja Uso a distancia.";
      return true;
    }catch{
      status.textContent="No se pudo recibir el PIN automáticamente. Introdúcelo en el emparejamiento manual.";
      return false;
    }
    finally{this.rpGenerating=false;this.validateRemotePlay();}
  }
  async pairRemotePlay(output){
    this.validateRemotePlay();
    const button=this.q("#pair-remote-play"),status=output||this.q("#rp-status");
    if(button.disabled){
      status.textContent="No se puede registrar Uso a distancia. Revisa el PIN y el estado de la app local.";
      return false;
    }
    if(this.generatedSetupPinGeneration!==undefined&&
      this.generatedSetupPinGeneration!==(this.avaGeneration||0)){
      this.q("#rp-pin").value="";
      this.generatedSetupPinGeneration=undefined;
      status.textContent="La conexión con la consola se perdió. Genera un PIN nuevo antes de emparejar.";
      return false;
    }
    const manual=this.equipmentStored?.has_jailbreak===false;
    const data={entry_id:this.cfg.entry,pin:this.q("#rp-pin").value.trim(),
      passcode:this.rpPasscode||""};
    if(manual){data.profile=this.q("#rp-profile").value.trim();
      data.account_id_b64=this.q("#rp-account").value.trim();}
    this.rpPairing=true;this.validateRemotePlay();
    status.textContent="Registrando Uso a distancia…";
    try{
      const answer=await this.ha.callService("ps5_connect","pair_remote_play",
        data,undefined,true,true);
      const result=this.serviceResult(answer);
      if(result?.paired!==true||!result.profile||
        result.profile!==(manual?data.profile:"user_"+this.setupStored?.uid))
        throw new Error("Registro no verificado");
      this.remotePlayProfile=result.profile;this.remotePlayReady=true;
      this.remotePlaySessionVerified=false;
      this.q("#rp-pin").value="";
      if(manual){this.libraryScanComplete=false;this.libraryScanAttempted=false;
        this.libraryScanState="idle";this.libraryScanProgress=null;}
      this.remotePlayProfiles=[...new Set([...(this.remotePlayProfiles||[]),result.profile])];
      this.renderRemotePlayProfiles();
      status.textContent="Uso a distancia emparejado con "+result.profile+".";
      this.showSetupStep(this.suggestedSetupStep());
      return true;
    }catch{
      status.textContent="No se pudo verificar Uso a distancia. Revisa el PIN, el código de acceso y la app local.";
      return false;
    }
    finally{this.rpPairing=false;this.validateRemotePlay();this.renderSetupDiagnostics();}
  }
  confirmRemoveRemotePlay(){
    const profile=this.q("#rp-existing").value;
    if(!this.ha?.user?.is_admin||!(this.remotePlayProfiles||[]).includes(profile))return;
    this.rpRemoveTarget=profile;
    this.q("#remove-rp-description").textContent=
      "Se quitará el emparejamiento local de «"+profile+"».";
    this.q("#remove-rp-status").textContent="";
    this.q("#remove-rp-dialog").showModal();
  }
  async checkControllerUSB(manual=false,allowTemporaryCleanup=false){
    const kind=this.equipmentStored?.controller_type;
    if(!this.setupActive||this.setupStep!=="controller"||this.q("#controller-usb").hidden||
       !this.ha?.user?.is_admin||this.usbChecking||document.hidden||(!manual&&this.usbAttempted))return;
    const button=this.q("#retry-usb"),status=this.q("#usb-status");
    this.usbChecking=true;
    if(manual)button.disabled=true;
    let message,detected=false;
    try{
      const answer=await this.ha.callService("ps5_connect","controller_usb_status",
        {entry_id:this.cfg.entry},undefined,true,true);
      if(kind!==this.equipmentStored?.controller_type||this.setupStep!=="controller")return;
      const result=this.serviceResult(answer);
      if(!result?.available||!Array.isArray(result.models))throw new Error("USB unavailable");
      const matches=result.models.filter(model=>model===kind);
      const model=kind==="dualsense"?"DualSense":"DualShock 4";
      detected=matches.length===1;
      if(detected&&kind==="dualshock4"){
        this.usbAttempted=true;
        button.disabled=true;
        status.textContent=this.equipmentStored?.has_jailbreak===true?
          "Leyendo el mando por USB y buscando su registro Bluetooth en la PS5…":
          "Leyendo los datos del DualShock 4 por USB…";
        const prepared=this.serviceResult(await this.ha.callService("ps5_connect","prepare_controller_usb",
          {entry_id:this.cfg.entry,allow_temporary_cleanup:allowTemporaryCleanup},undefined,true,true));
        if(!prepared?.prepared||!prepared.profile?.name||prepared.profile.type!==kind)throw new Error();
        if(this.equipmentStored?.has_jailbreak===true&&!prepared.profile.has_record)
          throw new Error("USB: La PS5 no devolvió el registro Bluetooth del mando.");
        if(this.equipmentStored?.controller_type!==kind)return;
        this.usbController=prepared.profile.name;
        this.controllerProfiles=[...(this.controllerProfiles||[]).filter(row=>row.name!==this.usbController),
          prepared.profile];
        this.usbAttempted=false;
        this.q("#authorize-usb-loader").hidden=true;
        this.renderControllerProfiles();
        if(this.setupActive&&this.setupStep==="controller")
          this.showSetupStep("bluetooth");
        return;
      }
      this.usbAttempted=false;
      message=matches.length>1?"Hay varios mandos del mismo modelo. Deja solo uno conectado.":
        detected?model+" detectado por USB.":
        result.models.length?"El mando conectado es de otro modelo. Revisa la elección en Equipamiento.":
        "Esperando el "+model+"…";
    }catch(error){
      detected=false;
      if(error?.message?.includes("USB_TEMPORARY_LOADER_APPROVAL_REQUIRED")){
        this.q("#authorize-usb-loader").hidden=false;
        message="La PS5 necesita elfldr para leer la identidad Bluetooth. Puedes autorizar que Payload Manager cargue una copia temporal y la elimine al terminar.";
      }else{
        this.q("#authorize-usb-loader").hidden=true;
        message=error?.message?.startsWith("USB: ")?error.message.slice(5):
          this.usbAttempted?"No se pudo guardar el mando. Comprueba la app PS5 Connect y reintenta la lectura.":
          "No se puede consultar el USB de Home Assistant. Revisa la conexión y vuelve a intentarlo.";
      }
    }finally{
      this.usbChecking=false;
      if(button.disabled)button.disabled=false;
    }
    if(kind!==this.equipmentStored?.controller_type||this.setupStep!=="controller")return;
    if(status.textContent!==message)status.textContent=message;
    if(button.hidden!==detected){
      button.hidden=detected;
      this.q("#usb-instructions").hidden=detected;
    }
  }
  renderSetupController(){
    const select=this.q("#setup-controller"),previous=select.value||this.controllerName||"";
    const kind=this.equipmentStored?.controller_type;
    const rows=(this.controllerProfiles||[]).filter(row=>row.has_record&&["ps5ctl","bridge"].includes(row.format)&&
      (kind==="existing"||row.type===kind));
    const usbIdentity=(this.controllerProfiles||[]).find(row=>row.name===this.usbController&&
      row.type==="dualshock4"&&row.format==="ps5ctl"&&row.has_record===false);
    select.replaceChildren();
    const empty=document.createElement("option");empty.value="";
    empty.textContent="Elige una identidad";
    select.append(empty);
    for(const row of rows){
      const option=document.createElement("option");option.value=row.name;
      option.textContent=row.name+" · "+(row.type==="dualsense"?"DualSense":"DualShock 4");
      select.append(option);
    }
    if(usbIdentity){
      const option=document.createElement("option");option.value=usbIdentity.name;option.disabled=true;
      option.textContent=usbIdentity.name+" · USB · registro de enlace pendiente";
      select.append(option);
    }
    select.value=rows.some(row=>row.name===previous)?previous:rows.length===1?rows[0].name:"";
    this.q("#open-verify-controller").disabled=!this.ha?.user?.is_admin||
      !this.bluetoothAvailable||!select.value||!!this.controllerVerifying;
    this.q("#setup-controller-status").textContent=this.controllerVerified&&
      this.controllerName===select.value?"Identidad verificada: "+this.controllerName:"";
    const lab=this.q("#lab-controller"),previousLab=lab.value;
    const names=new Set((this.controllerProfiles||[]).map(row=>row.name));
    const candidates=(this.labControllerProfiles||[]).filter(row=>
      !names.has(row.name)&&(kind==="existing"||row.type===kind));
    lab.replaceChildren();
    const placeholder=document.createElement("option");placeholder.value="";
    placeholder.textContent="Elige una identidad para importar";lab.append(placeholder);
    for(const row of candidates){
      const option=document.createElement("option");option.value=row.name;
      option.textContent=row.name+" · "+(row.type==="dualsense"?"DualSense":"DualShock 4");
      lab.append(option);
    }
    lab.value=candidates.some(row=>row.name===previousLab)?previousLab:"";
    this.q("#lab-import").hidden=!candidates.length;
    this.q("#import-lab-controller").disabled=!lab.value||!!this.labImporting;
    const done=this.usbPrepared(),bluetoothStage=this.setupStep==="bluetooth";
    const reviewing=done&&this.setupStep==="controller";
    const usb=!done&&!rows.length&&kind==="dualshock4";
    this.q("#controller-heading").textContent=reviewing?"Mando guardado":
      bluetoothStage?"Verificar identidad Bluetooth":usb?"Conectar mando por USB":"Mando Bluetooth";
    this.q("#usb-completed").hidden=!reviewing;
    this.q("#controller-saved").hidden=reviewing||(!rows.length&&!bluetoothStage&&usb);
    this.q("#controller-usb").hidden=!usb;
    const emptyNote=this.q("#controller-empty-status");
    emptyNote.hidden=rows.length>0||!bluetoothStage;
    emptyNote.textContent=this.controllerProfilesAvailable===false?
      "No se pudieron cargar las identidades. Pulsa Actualizar datos y vuelve a intentarlo.":
      usbIdentity?"USB identificó «"+usbIdentity.name+"». La clave de enlace está en el registro Bluetooth de la PS5 y se lee con el loader del jailbreak activo; si no usas jailbreak, importa una identidad Bluetooth completa.":
      "No hay una identidad Bluetooth guardada para este mando. Regístrala en PS5 Connect o impórtala aquí y vuelve a cargar los datos; el alta no se completará hasta verificarla.";
    if(usb){
      const model=kind==="dualsense"?"DualSense":"DualShock 4";
      this.q("#usb-instructions").textContent="Conecta tu "+model+
        ", ya emparejado con la PS5, al equipo donde corre Home Assistant con un cable USB de datos. Mantén el cable conectado hasta que el alta termine de leer su identidad Bluetooth.";
      if(this.usbKind!==kind){
        this.usbAttempted=false;
        this.q("#authorize-usb-loader").hidden=true;
        this.q("#usb-status").textContent="Buscando el "+model+"…";
        this.q("#retry-usb").hidden=false;
        this.q("#usb-instructions").hidden=false;
      }
      this.usbKind=kind;
      void this.checkControllerUSB();
    }
  }
  async importLabController(){
    const name=this.q("#lab-controller").value;
    if(!name||!this.ha?.user?.is_admin||this.labImporting)return;
    const status=this.q("#lab-import-status");
    this.labImporting=true;this.renderSetupController();
    status.textContent="Copiando y verificando la identidad anterior…";
    try{
      const response=await this.ha.callService("ps5_connect","import_lab_controller",
        {entry_id:this.cfg.entry,name},undefined,true,true);
      const result=this.serviceResult(response);
      if(result?.imported!==true||result.name!==name)throw new Error("Importación no verificada");
      await this.loadSetup(true);
      if(!this.setupLoaded)throw new Error("No se pudo actualizar el asistente");
      this.q("#setup-controller").value=name;
      this.renderSetupController();
      status.textContent="Identidad importada. Apaga el mando físico y verifica Bluetooth.";
      this.showSetupStep("bluetooth");
    }catch{status.textContent="No se pudo importar la identidad. Comprueba el registro anterior y que el nombre no esté en uso.";}
    finally{this.labImporting=false;this.renderSetupController();}
  }
  confirmVerifyController(){
    const name=this.q("#setup-controller").value;
    if(!name||!this.ha?.user?.is_admin||this.q("#open-verify-controller").disabled)return;
    this.q("#verify-controller-description").textContent=
      "Se comprobará la identidad «"+name+"» con la consola y se restaurará el adaptador al terminar.";
    this.q("#verify-controller-status").textContent="";
    this.q("#verify-controller-dialog").showModal();
  }
  async verifySetupController(){
    const name=this.q("#setup-controller").value;
    const button=this.q("#confirm-verify-controller"),status=this.q("#verify-controller-status");
    if(!name||button.disabled||!this.ha?.user?.is_admin)return;
    button.disabled=true;button.classList.add("loading");
    this.q("#cancel-verify-controller").disabled=true;
    this.controllerVerifying=true;status.textContent="Verificando autenticación y cifrado Bluetooth…";
    try{
      const response=await this.ha.callService("ps5_connect","verify_bluetooth",
        {entry_id:this.cfg.entry,name,confirmed:true},undefined,true,true);
      const result=this.serviceResult(response);
      if(result?.verified!==true||result.name!==name)throw new Error("Verificación incompleta");
      this.controllerName=name;this.controllerVerified=true;this.bluetoothStartAvailable=true;
      this.q("#verify-controller-dialog").close();
      this.renderSetupController();this.renderSetupDiagnostics();
      this.showSetupStep("switch");
    }catch{status.textContent="No se pudo verificar el mando. Comprueba que el mando físico esté apagado, la consola encendida y el adaptador disponible.";}
    finally{this.controllerVerifying=false;button.disabled=false;button.classList.remove("loading");
      this.q("#cancel-verify-controller").disabled=false;this.renderSetupController();}
  }
  renderControllerProfiles(){
    const select=this.q("#controller-profile"),previous=select.value;
    const rows=this.controllerProfiles||[];
    select.replaceChildren();
    const empty=document.createElement("option");empty.value="";
    empty.textContent=rows.length?"Elige una identidad":
      this.controllerProfilesAvailable?"Sin identidades guardadas":"App local no disponible";
    select.append(empty);
    for(const row of rows){
      const option=document.createElement("option");option.value=row.name;
      option.textContent=row.name+" · "+(row.type==="dualsense"?"DualSense":"DualShock 4")+
        (row.has_record?" · registro presente":" · registro pendiente");
      select.append(option);
    }
    select.value=rows.some(row=>row.name===previous)?previous:"";
    this.q("#open-remove-controller").disabled=!select.value||!this.controllerProfilesAvailable;
    this.renderSetupController();
  }
  confirmRemoveController(){
    const name=this.q("#controller-profile").value;
    if(!this.ha?.user?.is_admin||!(this.controllerProfiles||[]).some(row=>row.name===name))return;
    this.controllerRemoveTarget=name;
    this.q("#remove-controller-description").textContent="Se quitará la identidad local «"+name+"».";
    this.q("#remove-controller-status").textContent="";
    this.q("#remove-controller-dialog").showModal();
  }
  async removeController(){
    const name=this.controllerRemoveTarget,button=this.q("#confirm-remove-controller");
    const status=this.q("#remove-controller-status");
    if(!this.ha?.user?.is_admin||!(this.controllerProfiles||[]).some(row=>row.name===name)||button.disabled)return;
    button.disabled=true;button.classList.add("loading");
    this.q("#cancel-remove-controller").disabled=true;
    status.textContent="Archivando y verificando la identidad…";
    try{
      const answer=await this.ha.callService("ps5_connect","archive_controller",
        {entry_id:this.cfg.entry,name,confirmed:true},undefined,true,true);
      const result=this.serviceResult(answer);
      if(result?.removed!==true||result.name!==name||typeof result.backup_id!=="string")
        throw new Error("La copia no quedó verificada");
      this.controllerProfiles=this.controllerProfiles.filter(row=>row.name!==name);
      if(this.usbController===name){
        this.usbController="";this.usbAttempted=true;
        this.q("#usb-status").textContent="Mando archivado. Pulsa Reintentar para volver a leerlo.";
      }
      if(this.controllerName===name){this.controllerName="";this.controllerVerified=false;
        this.bluetoothStartAvailable=false;}
      this.renderControllerProfiles();this.renderSetupDiagnostics();
      this.renderSetupSteps();
      this.q("#remove-controller-dialog").close();
      this.q("#controller-profile-status").textContent="Identidad quitada. Archivo privado: "+result.backup_id;
    }catch{status.textContent="No se pudo comprobar el archivo. Actualiza los datos antes de reintentar.";}
    finally{button.disabled=false;button.classList.remove("loading");
      this.q("#cancel-remove-controller").disabled=false;}
  }
  async removeRemotePlay(){
    const profile=this.rpRemoveTarget;
    const button=this.q("#confirm-remove-rp"),status=this.q("#remove-rp-status");
    if(!this.ha?.user?.is_admin||!(this.remotePlayProfiles||[]).includes(profile)||button.disabled)return;
    button.disabled=true;button.classList.add("loading");
    this.q("#cancel-remove-rp").disabled=true;
    status.textContent="Guardando y comprobando la copia…";
    try{
      const answer=await this.ha.callService("ps5_connect","remove_remote_play",
        {entry_id:this.cfg.entry,profile,confirmed:true},undefined,true,true);
      const result=this.serviceResult(answer);
      if(result?.removed!==true||result.profile!==profile||typeof result.backup_id!=="string")
        throw new Error("El borrado no quedó verificado");
      this.remotePlayProfiles=this.remotePlayProfiles.filter(name=>name!==profile);
      if(this.remotePlayProfile===profile){this.remotePlayReady=false;this.remotePlayProfile="";
        this.remotePlaySessionVerified=false;}
      this.renderRemotePlayProfiles();
      this.q("#remove-rp-dialog").close();
      this.q("#rp-status").textContent="Emparejamiento quitado. Copia privada: "+result.backup_id+
        ". Ya puedes registrar otro perfil.";
      this.validateRemotePlay();this.renderSetupDiagnostics();this.renderSetupSteps();
    }catch{status.textContent="No se pudo comprobar la copia y quitar el perfil. Revisa el estado antes de reintentar.";}
    finally{button.disabled=false;button.classList.remove("loading");
      this.q("#cancel-remove-rp").disabled=false;}
  }
  renderSetupDiagnostics(){
    if(panelVersion)this.q("#setup-diagnostics-title").textContent="Diagnóstico · Panel "+panelVersion;
    const noJailbreak=this.equipmentStored?.has_jailbreak===false;
    this.q("#diag-console").textContent=!this.hostConnection?"Pendiente":
      this.hostConnection!=="ready"?"App local sin conexión":
      this.consoleState==="on"?"Encendida":
      this.consoleState==="rest"?"En reposo":"Sin respuesta DDP";
    this.q("#diag-connection").textContent=noJailbreak?"No aplica":
      this.online?"En línea":"Sin conexión";
    const versions=this.ha?.states[this.cfg?.library]?.attributes||{};
    this.q("#diag-version").textContent=noJailbreak?"No aplica":
      !versions.console_version?"Pendiente":versions.update_available===true?
      versions.console_version+" · disponible "+versions.latest_version:
      versions.console_version+(versions.latest_version?" · al día":" · sin consultar");
    this.q("#diag-host").textContent=this.hostConnection==="ready"?"Vinculada":
      this.hostConnection==="different_console"?"Otra consola":"Sin conexión";
    const hostReady=this.hostConnection==="ready";
    this.q("#open-reset-setup").disabled=!hostReady;
    this.q("#open-restore-setup").disabled=!hostReady;
    this.q("#diag-profiles").textContent=noJailbreak?"No aplica":
      this.setupLoaded?String(this.setupUsers?.length||0):"Pendiente";
    this.q("#diag-remote-play").textContent=this.remotePlayAvailable!==true?"App local no disponible":
      this.remotePlayReady?(this.remotePlaySessionVerified?"Sesión verificada · ":
        "Emparejamiento guardado · sesión pendiente · ")+this.remotePlayProfile:"Sin emparejar";
    this.q("#diag-catalog").textContent=noJailbreak?
      this.libraryScanComplete?"Escaneo completo":this.libraryScanState==="running"?
        "Escaneando":this.libraryScanState==="error"?"Escaneo fallido":"Pendiente":
      this.catalogLoading?"Cargando":this.catalogLoaded?
      (this.setupTitles?.length||0)+" · "+(this.setupCatalogComplete?"completo":"parcial"):"Pendiente";
    this.q("#diag-switches").textContent=Number.isInteger(this.setupSwitchCount)?String(this.setupSwitchCount):"Pendiente";
    const identityCount=(this.controllerProfiles||[]).length;
    this.q("#diag-bluetooth").textContent=this.controllerComplete()&&
      this.equipmentStored?.controller_type!=="none"?"Verificado · "+this.controllerName:
      this.bluetoothAvailable?"Disponible · sin verificar":
      this.controllerProfilesAvailable?(identityCount===1?"1 identidad":
        identityCount+" identidades")+" · verificación pendiente":"App local no disponible";
    this.q("#diag-power").textContent=this.powerTestVerified?"Encendido desde apagado comprobado":
      this.restWakeVerified?"Reposo comprobado · apagado pendiente":
      this.bluetoothStartAvailable?"Bluetooth listo":
      this.restWakeAvailable?"Desde reposo":"Desde apagado pendiente";
    const saved=this.setupStored, choice=this.setupChoice||{};
    const count=Number(Number.isInteger(saved?.uid))+Number(!!saved?.title_id)+Number(saved?.switch_configured===true);
    const changed=count>0&&(saved.uid!==choice.uid||saved.title_id!==choice.title_id||
      (saved.switch_entity_id||"")!==(choice.switch_entity_id||""));
    this.q("#diag-selection").textContent=!this.setupLoaded?"Pendiente":
      noJailbreak?(saved?.switch_configured?"Enchufe guardado":"Enchufe pendiente"):
      !count?"Sin guardar":changed?"Cambios sin guardar":count+" de 3 guardadas";
  }
  showSetupAvaOffline(){
    this.setupUsers=[];this.setupLoaded=true;
    this.renderSetup();
    this.setupStep=this.suggestedSetupStep();this.renderSetupSteps();
    this.q("#setup-notice").textContent=
      "Los perfiles y aplicaciones estarán disponibles cuando la consola esté conectada.";
  }
  async loadSetup(force=false,offlineRecovery=false){
    if(!this.ha?.user?.is_admin||this.setupLoading||(this.setupLoaded&&!force))return;
    let generation=this.avaGeneration||0;
    let statusLoaded=false;
    this.setupLoading=true;
    this.setupLoaded=false;
    this.catalogRequestId=(this.catalogRequestId||0)+1;
    this.catalogLoading=false;this.catalogLoaded=false;
    this.setupCatalogComplete=false;this.setupTitles=[];
    this.q("#refresh-setup").disabled=true;
    this.q("#setup-notice").textContent="";
    this.validateSetup();
    try{
      const data={entry_id:this.cfg.entry};
      const stored=await this.ha.callService("ps5_connect","setup_status",data,undefined,true,true);
      statusLoaded=true;
      const disconnectedDuringRequest=generation!==(this.avaGeneration||0)&&
        this.avaOnline===false;
      if(generation!==(this.avaGeneration||0)&&!disconnectedDuringRequest){
        this.setupRefreshPending=true;
        return;
      }
      if(disconnectedDuringRequest)this.setupRefreshPending=false;
      const selection=this.serviceResult(stored);
      this.externalSwitchIds=Array.isArray(selection?.external_switch_ids)?
        selection.external_switch_ids.filter(id=>typeof id==="string"&&id.startsWith("switch.")):null;
      this.hostConnection=selection?.host_connection||"unavailable";
      const avaOnline=!disconnectedDuringRequest&&selection?.ava_online===true;
      if(this.avaOnline!==avaOnline)this.avaGeneration=(this.avaGeneration||0)+1;
      this.avaOnline=avaOnline;
      generation=this.avaGeneration||0;
      this.remotePlayAvailable=selection?.remote_play_available===true;
      this.restWakeAvailable=selection?.rest_wake_available===true;
      this.consoleState=selection?.console_state||"unknown";
      this.bluetoothAvailable=selection?.bluetooth_available===true;
      this.powerAvailable=selection?.power_available===true;
      this.remotePlayReady=selection?.remote_play_ready===true;
      this.remotePlayProfile=selection?.remote_play_profile||"";
      this.remotePlaySessionVerified=this.remotePlayReady&&
        selection?.remote_play_verified===true;
      this.remotePlayProfiles=Array.isArray(selection?.remote_play_profiles)?
        selection.remote_play_profiles.filter(name=>typeof name==="string"):[];
      this.controllerProfilesAvailable=selection?.controller_profiles_available===true;
      this.controllerProfiles=Array.isArray(selection?.controller_profiles)?
        selection.controller_profiles.filter(row=>row&&typeof row.name==="string"&&
          ["dualsense","dualshock4"].includes(row.type)):[];
      this.labControllerProfiles=Array.isArray(selection?.lab_controller_profiles)?
        selection.lab_controller_profiles.filter(row=>row&&typeof row.name==="string"&&
          ["dualsense","dualshock4"].includes(row.type)):[];
      this.usbController=selection?.usb_controller||"";
      this.controllerName=selection?.controller_name||"";
      this.controllerVerified=selection?.controller_verified===true;
      this.updateStartStatus(selection);
      this.titleNameSaved=selection?.title_name_saved===true;
      this.renderControllerProfiles();
      this.jailbreakReady=selection?.has_jailbreak===true?selection?.ava_paired===true:true;
      this.renderRemotePlayProfiles();
      if(this.remotePlayProfile&&!this.q("#rp-profile").value)
        this.q("#rp-profile").value=this.remotePlayProfile;
      if(typeof selection?.has_jailbreak==="boolean"&&typeof selection?.controller_type==="string"){
        this.equipmentStored={has_jailbreak:selection.has_jailbreak,
          controller_type:selection.controller_type};
        this.renderEquipment();
      }else if(!this.equipmentStored){
        this.equipmentStored={};this.renderEquipment();
      }
      if(selection?.has_jailbreak===false){
        this.setupStored={uid:null,title_id:null,
          switch_entity_id:typeof selection.switch_entity_id==="string"?selection.switch_entity_id:"",
          switch_configured:selection.switch_configured===true};
        this.setupChoice={...this.setupStored};
        this.setupUsers=[];
        this.libraryScanAvailable=selection?.library_scan_available===true;
        this.libraryScanComplete=false;this.libraryScanAttempted=false;
        this.libraryScanState="idle";this.libraryScanProgress=null;
        if(this.remotePlayReady&&this.libraryScanAvailable){
          try{
            const [titles,status]=await Promise.all([
              this.ha.callService("ps5_connect","list_games",data,undefined,true,true),
              this.ha.callService("ps5_connect","slow_scan_status",data,undefined,true,true)]);
            const catalog=this.serviceResult(titles),progress=this.serviceResult(status);
            this.libraryScanComplete=catalog?.incomplete===false;
            this.libraryScanState=progress?.state||"idle";
            this.libraryScanProgress=progress;
            this.libraryScanAttempted=this.libraryScanState==="error";
            if(this.libraryScanState==="running")void this.pollLibraryScan();
          }catch{this.libraryScanState="error";this.libraryScanAttempted=true;
            this.libraryScanProgress={error:"No se pudo leer el escaneo local."};}
        }
        this.setupLoaded=true;this.renderSetup();
        this.setupStep=this.suggestedSetupStep();this.renderSetupSteps();
        this.q("#setup-notice").textContent=this.remotePlayReady||this.setupStep!=="rp"?"":
          this.remotePlayAvailable?
            "Introduce los datos del perfil y el PIN para registrar Uso a distancia.":
            "Inicia la app PS5 Connect para registrar Uso a distancia.";
        return;
      }
      if(typeof selection?.has_jailbreak!=="boolean"||selection.ava_paired===false){
        this.setupLoaded=false;
        this.setupStep="equipment";this.renderSetupSteps();
        this.q("#setup-notice").textContent=
          selection?.has_jailbreak===true?
            "Completa el emparejamiento de la consola después de liberar la consola para cargar perfiles y aplicaciones.":"";
        return;
      }
      this.setupStored={uid:Number.isInteger(selection?.uid)?selection.uid:null,
        title_id:typeof selection?.title_id==="string"?selection.title_id:null,
        switch_entity_id:typeof selection?.switch_entity_id==="string"?selection.switch_entity_id:"",
        switch_configured:selection?.switch_configured===true};
      this.setupChoice={...this.setupStored};
      if(!this.avaOnline){
        this.showSetupAvaOffline();
        return;
      }
      const users=await this.ha.callService("ps5_connect","users",data,undefined,true,true);
      if(generation!==(this.avaGeneration||0)){
        if(this.avaOnline===false&&this.equipmentStored?.has_jailbreak===true&&this.setupStored){
          this.setupRefreshPending=false;
          this.setupChoice={...this.setupStored};
          this.showSetupAvaOffline();
        }else this.setupRefreshPending=true;
        return;
      }
      const profileData=this.serviceResult(users);
      if(profileData?.available===false){
        if(this.avaOnline!==false)this.avaGeneration=(this.avaGeneration||0)+1;
        this.avaOnline=false;
        this.setupRefreshPending=true;
        this.showSetupAvaOffline();
        return;
      }
      if(!Array.isArray(profileData?.users))throw new Error("Perfiles incompletos");
      this.setupUsers=profileData.users;
      this.setupLoaded=true;
      this.renderSetup();
      this.setupStep=this.suggestedSetupStep();this.renderSetupSteps();
      this.q("#setup-notice").textContent="";
    }catch(error){
      if(generation!==(this.avaGeneration||0)){
        if(this.avaOnline===false&&this.setupActive){
          this.setupRefreshPending=false;
          if(statusLoaded&&this.equipmentStored?.has_jailbreak===true&&this.setupStored){
            this.setupChoice={...this.setupStored};
            this.showSetupAvaOffline();
          }else if(!statusLoaded&&!offlineRecovery){
            this.setupStatusRetryPending=true;
          }else{
            this.setupStep="equipment";this.renderSetupSteps();
            this.q("#setup-notice").textContent=
              "No se pudieron recuperar los ajustes guardados mientras la consola está desconectada. Pulsa Actualizar datos para reintentarlo.";
          }
        }else this.setupRefreshPending=true;
        return;
      }
      this.hostConnection="unavailable";
      this.remotePlaySessionVerified=false;
      this.setupLoaded=false;this.setupCatalogComplete=false;
      this.q("#setup-notice").textContent=this.serviceError(error,
        "No se pudo cargar la configuración. Comprueba la conexión y pulsa Actualizar datos.");
    }finally{
      this.setupLoading=false;this.q("#refresh-setup").disabled=false;this.validateSetup();
      if(this.setupStatusRetryPending&&this.setupActive&&this.avaOnline===false){
        this.setupStatusRetryPending=false;
        queueMicrotask(()=>void this.loadSetup(true,true));
      }else if(this.setupRefreshPending&&this.setupActive&&this.avaOnline===true){
        this.setupRefreshPending=false;
        queueMicrotask(()=>void this.loadSetup(true));
      }
    }
  }
  renderLibraryScan(){
    const progress=this.libraryScanProgress||{};
    const status=this.q("#library-scan-progress"),retry=this.q("#retry-library-scan");
    const category=progress.category==="media"?"multimedia":"juegos";
    status.textContent=!this.libraryScanAvailable?"La app local no tiene el escáner de títulos disponible.":
      this.libraryScanComplete?"Biblioteca revisada. Puedes continuar.":
      this.libraryScanState==="running"?"Revisando "+category+" · "+
        (progress.done||0)+(progress.total?" de "+progress.total:"")+" títulos":
      this.libraryScanState==="error"?(progress.error||"El escaneo no terminó. Reinténtalo."):
      "Preparando el escaneo de títulos…";
    retry.disabled=!this.libraryScanAvailable||!this.remotePlayComplete()||
      this.libraryScanState==="running";
  }
  async startLibraryScan(retry=false){
    if(!this.libraryScanAvailable||!this.remotePlayComplete()||
      this.libraryScanState==="running"||this.libraryScanAttempted&&!retry)return;
    this.libraryScanAttempted=true;this.libraryScanState="running";
    this.libraryScanProgress={category:"game",done:0,total:0};
    this.renderLibraryScan();this.renderSetupDiagnostics();
    const languages={es:"spa",en:"eng",de:"deu",fr:"fra",it:"ita",nl:"nld"};
    const language=languages[(this.ha?.language||"en").split("-")[0]]||"eng";
    try{
      const response=await this.ha.callService("ps5_connect","start_slow_scan",
        {entry_id:this.cfg.entry,language},undefined,true,true);
      if(this.serviceResult(response)?.started!==true)throw new Error("El escaneo no inició");
      void this.pollLibraryScan();
    }catch{
      this.libraryScanState="error";
      this.libraryScanProgress={error:"No se pudo iniciar el escaneo. Comprueba que la consola esté encendida y Uso a distancia esté disponible."};
      this.renderLibraryScan();this.renderSetupDiagnostics();
    }
  }
  async pollLibraryScan(){
    if(this.libraryScanPolling)return;
    this.libraryScanPolling=true;
    try{
      for(;;){
        const response=await this.ha.callService("ps5_connect","slow_scan_status",
          {entry_id:this.cfg.entry},undefined,true,true);
        const progress=this.serviceResult(response);
        if(!["idle","running","complete","error"].includes(progress?.state))
          throw new Error("Estado de escaneo inválido");
        this.libraryScanState=progress.state;this.libraryScanProgress=progress;
        this.renderLibraryScan();this.renderSetupDiagnostics();
        if(progress.state!=="running")break;
        await new Promise(resolve=>setTimeout(resolve,2500));
      }
      if(this.libraryScanState==="complete"){
        const response=await this.ha.callService("ps5_connect","list_games",
          {entry_id:this.cfg.entry},undefined,true,true);
        const catalog=this.serviceResult(response);
        if(catalog?.incomplete!==false)throw new Error("Biblioteca incompleta");
        this.libraryScanComplete=true;this.renderLibraryScan();this.renderSetupDiagnostics();
        if(this.setupStep==="library")this.showSetupStep(this.suggestedSetupStep());
      }else if(this.libraryScanState==="idle"){
        this.libraryScanState="error";
        this.libraryScanProgress={error:"El escaneo se interrumpió. Pulsa Reintentar escaneo."};
        this.renderLibraryScan();this.renderSetupDiagnostics();
      }
    }catch{
      this.libraryScanState="error";
      this.libraryScanProgress={error:"No se pudo comprobar el escaneo. Pulsa Reintentar escaneo."};
      this.renderLibraryScan();this.renderSetupDiagnostics();
    }finally{this.libraryScanPolling=false;}
  }
  async loadCatalog(force=false){
    if(!this.ha?.user?.is_admin||this.equipmentStored?.has_jailbreak!==true||
      !this.setupLoaded||this.catalogLoading||(this.catalogLoaded&&!force))return;
    if(this.avaOnline!==true){
      this.q("#save-title-status").textContent=
        "Las aplicaciones estarán disponibles cuando la consola esté conectada.";
      return;
    }
    const requestId=++this.catalogRequestId;
    this.catalogLoading=true;this.setupCatalogComplete=false;
    this.q("#save-title-status").textContent="Leyendo aplicaciones instaladas…";
    this.validateSetup();
    try{
      const answer=await this.ha.callService("ps5_connect","list_games",
        {entry_id:this.cfg.entry},undefined,true,true);
      if(requestId!==this.catalogRequestId)return;
      const catalog=this.serviceResult(answer);
      if(catalog?.available===false){
        if(this.avaOnline!==false)this.avaGeneration=(this.avaGeneration||0)+1;
        this.avaOnline=false;
        this.setupRefreshPending=true;
        this.setupTitles=[];this.catalogLoaded=false;this.setupCatalogComplete=false;
        this.q("#save-title-status").textContent=
          "Las aplicaciones estarán disponibles cuando la consola esté conectada.";
        this.renderSetup();this.renderSetupSteps();
        return;
      }
      if(!Array.isArray(catalog?.titles))throw new Error("Catálogo incompleto");
      this.setupCatalogComplete=catalog.incomplete===false&&catalog.registered_unavailable===false;
      this.setupTitles=catalog.titles.filter(item=>!item.system&&item.title_id!=="PSUP00001")
        .sort((a,b)=>appRank(a.title_name)-appRank(b.title_name)||
          (a.title_name||a.title_id).localeCompare(b.title_name||b.title_id,"es"));
      this.catalogLoaded=true;
      this.renderSetup();
      this.q("#save-title-status").textContent=this.setupCatalogComplete?"":
        "La lista de aplicaciones está incompleta. Actualiza los datos para reintentar.";
      if(this.setupStep==="application"&&this.applicationComplete())
        this.showSetupStep(this.suggestedSetupStep());
      else this.renderSetupSteps();
    }catch{
      if(requestId===this.catalogRequestId){
        this.catalogLoaded=false;this.setupCatalogComplete=false;
        this.q("#save-title-status").textContent=
          "No se pudo leer el catálogo. Pulsa Actualizar datos para reintentar.";
      }
    }finally{
      if(requestId===this.catalogRequestId){this.catalogLoading=false;this.validateSetup();}
    }
  }
  async saveTitle(){
    this.validateSetup();
    const button=this.q("#save-title");
    if(button.disabled)return;
    const title_id=this.setupChoice.title_id;
    this.setupTitleSaving=true;this.validateSetup();
    this.q("#save-title-status").textContent="Validando la aplicación con la consola…";
    try{
      const answer=await this.ha.callService("ps5_connect","save_title",
        {entry_id:this.cfg.entry,title_id},undefined,true,true);
      const saved=this.serviceResult(answer);
      if(saved?.title_id!==title_id)throw new Error("La aplicación guardada no coincide");
      this.setupStored={...(this.setupStored||{}),title_id};
      this.titleNameSaved=true;
      this.q("#save-title-status").textContent="Aplicación guardada.";
      this.showSetupStep(this.suggestedSetupStep());
    }catch{
      this.q("#save-title-status").textContent="No se pudo validar la aplicación. Actualiza el catálogo y vuelve a elegirla.";
    }finally{this.setupTitleSaving=false;this.validateSetup();}
  }
  async resetSetup(){
    const button=this.q("#confirm-reset-setup"),status=this.q("#reset-setup-status");
    if(button.disabled||!this.ha?.user?.is_admin)return;
    button.disabled=true;button.classList.add("loading");
    this.q("#cancel-reset-setup").disabled=true;
    status.textContent="Guardando y comprobando los respaldos…";
    try{
      const answer=await this.ha.callService("ps5_connect","reset_setup",
        {entry_id:this.cfg.entry,confirmed:true},undefined,true,true);
      const result=this.serviceResult(answer);
      if(result?.reset!==true||typeof result.backup_id!=="string")
        throw new Error("El reinicio no se pudo verificar");
      this.q("#reset-setup-dialog").close();
      this.rpPasscode="";this.q("#rp-pin").value="";
      this.equipmentStored={};this.setupStored={};this.setupChoice={};
      this.setupUsers=[];this.setupTitles=[];this.setupLoaded=false;
      this.remotePlayProfiles=[];this.remotePlayProfile="";this.remotePlayReady=false;
      this.remotePlaySessionVerified=false;
      this.renderRemotePlayProfiles();
      this.controllerProfiles=[];this.renderControllerProfiles();
      this.jailbreakReady=false;
      this.setupStep="equipment";
      this.renderEquipment();this.renderSetup();
      await this.loadSetup(true);
      this.q("#reset-setup-result").textContent=
        (result.reloaded===false?"Configuración reiniciada, pero la integración no se recargó. Recárgala desde Home Assistant. ":"Configuración reiniciada. ")+
        "Respaldo para restauración: "+result.backup_id+
        (result.remote_play_backup_id?" · Uso a distancia: "+result.remote_play_backup_id:"");
      this.q("#restore-backup-id").value=result.backup_id;
    }catch{
      status.textContent="No se pudo completar el respaldo y reinicio. La configuración podría seguir activa; compruébala antes de reintentar.";
    }finally{
      button.disabled=false;button.classList.remove("loading");
      this.q("#cancel-reset-setup").disabled=false;
    }
  }
  confirmRestoreSetup(){
    const backup_id=this.q("#restore-backup-id").value.trim();
    if(!this.ha?.user?.is_admin)return;
    if(!/^ps5_connect\.setup_backup\.[A-Za-z0-9_-]+\.[0-9a-f]{16}$/.test(backup_id)){
      this.q("#restore-setup-result").textContent="Introduce un ID de respaldo válido.";return;
    }
    this.restoreBackupId=backup_id;
    this.q("#restore-setup-description").textContent=
      "Se restaurará el respaldo «"+backup_id+"» y se reemplazará la configuración actual.";
    this.q("#restore-setup-status").textContent="";
    this.q("#restore-setup-dialog").showModal();
  }
  async restoreSetup(){
    const backup_id=this.restoreBackupId;
    const button=this.q("#confirm-restore-setup"),status=this.q("#restore-setup-status");
    if(!this.ha?.user?.is_admin||!backup_id||button.disabled)return;
    button.disabled=true;button.classList.add("loading");
    this.q("#cancel-restore-setup").disabled=true;
    status.textContent="Comprobando y restaurando el respaldo…";
    try{
      const answer=await this.ha.callService("ps5_connect","restore_setup",
        {entry_id:this.cfg.entry,backup_id,confirmed:true},undefined,true,true);
      const result=this.serviceResult(answer);
      if(result?.restored!==true)throw new Error("Restauración sin verificar");
      this.q("#restore-setup-dialog").close();
      this.rpPasscode="";this.q("#rp-pin").value="";
      this.equipmentStored={};this.setupStored={};this.setupChoice={};
      this.setupUsers=[];this.setupTitles=[];this.setupLoaded=false;
      this.remotePlayProfiles=[];this.remotePlayProfile="";this.remotePlayReady=false;
      this.remotePlaySessionVerified=false;
      this.jailbreakReady=undefined;
      this.setupStep="equipment";
      await this.loadSetup(true);
      const previous=result.previous_backup_id;
      this.q("#restore-setup-result").textContent=(result.reloaded===false?
        "Respaldo restaurado, pero la integración no se recargó. Recárgala desde Home Assistant.":
        "Respaldo restaurado. Comprueba los datos antes de continuar.")+
        (typeof previous==="string"?" Respaldo del estado anterior: "+previous:
          " No se recibió el ID del respaldo anterior; consulta los registros antes de otra restauración.");
      if(typeof previous==="string")this.q("#restore-backup-id").value=previous;
    }catch{status.textContent="No se pudo verificar la restauración. Comprueba el estado antes de repetirla.";}
    finally{button.disabled=false;button.classList.remove("loading");
      this.q("#cancel-restore-setup").disabled=false;}
  }
  connectedCallback(){
    if(!this.usbTimer)this.usbTimer=setInterval(()=>this.checkControllerUSB(),3000);
    if(!this.profileTimer)this.profileTimer=setInterval(()=>this.tickPin(),1000);
    if(!this.powerTimer)this.powerTimer=setInterval(()=>{
      if(!document.hidden&&(this.setupActive?this.setupStep==="summary":this.panelReady))
        void this.loadPanelPowerStatus();
    },5000);
  }
  disconnectedCallback(){
    this.titleObserver?.disconnect();
    clearInterval(this.usbTimer);this.usbTimer=null;
    clearInterval(this.profileTimer);this.profileTimer=null;
    clearInterval(this.powerTimer);this.powerTimer=null;
    void this.closeLivePad();
    this.history=[];
    this.historyKey=null;
    this.last=null;
    this.gridKey=null;
  }
  node(tag, text, cls="") {
    const e = document.createElement(tag); e.className=cls; e.textContent=text; return e;
  }
  button(text, fn, cls="") {
    const b=this.node("button",text,cls); b.onclick=fn; return b;
  }
  cover(id,name) {
    const img=this.node("img",""); img.alt=""; img.loading="eager";img.decoding="async";
    img.onerror=()=>img.replaceWith(this.node("span",(name||this.games?.get(id)||id).slice(0,2).toUpperCase(),"fallback"));
    coverUrl((this.cfg.art||"/local/ps5")+"/"+id+".png")
      .then(url=>{img.src=url}).catch(()=>img.onerror());
    return img;
  }
  set hass(ha) {
    this.ha=ha;
    if (!this.cfg || !ha) return;
    if (this.menu) { this.menu.hass=ha; this.menu.narrow=this.mobile; }
    const p=ha.states[this.cfg.player], s=ha.states[this.cfg.library], r=ha.states[this.cfg.recent];
    const ready=ha.states[this.cfg.setup]?.state==="ready";
    const reportedAvaOnline=s?.attributes?.ava_online===true;
    const avaChanged=this.avaOnline!==reportedAvaOnline;
    const avaRecovered=this.avaOnline===false&&reportedAvaOnline;
    if(avaChanged){
      this.avaGeneration=(this.avaGeneration||0)+1;
      if(this.setupLoaded||this.setupLoading)this.setupRefreshPending=true;
      if(!reportedAvaOnline&&this.avaOnline===true){
        this.avaOnline=false;
        this.setupRefreshPending=false;
        this.catalogRequestId=(this.catalogRequestId||0)+1;
        this.catalogLoading=false;this.catalogLoaded=false;
        this.setupCatalogComplete=false;this.setupTitles=[];this.setupUsers=[];
        this.profiles=null;this.profilesLoaded=false;this.pin=null;this.pinLoaded=false;
        this.q("#users").replaceChildren();this.renderPin();
        if(this.setupActive&&this.equipmentStored?.has_jailbreak===true){
          if(this.setupStored){
            this.setupChoice={...this.setupStored};
            this.showSetupAvaOffline();
          }else{
            this.setupStep="equipment";this.renderSetupSteps();
            this.q("#setup-notice").textContent=
              "La conexión con la consola se perdió. Se recuperarán los ajustes guardados sin leer perfiles mientras siga sin conexión.";
          }
        }else if(this.equipmentStored?.has_jailbreak===true){
          this.setupLoaded=false;
          this.setupStatusRetryPending=true;
        }
        if(this.generatedSetupPinGeneration!==undefined&&
          this.generatedSetupPinGeneration!==this.avaGeneration){
          this.q("#rp-pin").value="";
          this.generatedSetupPinGeneration=undefined;
        }
      }
    }
    this.avaOnline=reportedAvaOnline;
    this.online=!!p && !["unknown","unavailable","off"].includes(p.state);
    this.syncAccess(ready,ha.user?.is_admin===true);
    if(this.setupActive)this.renderSetupSwitches();
    if(this.setupActive&&avaRecovered){
      if(this.setupLoading)this.setupRefreshPending=true;
      else{this.setupRefreshPending=false;void this.loadSetup(true);}
    }
    const startState=this.cfg.start_button?ha.states[this.cfg.start_button]:null;
    if(ready&&!this.setupActive&&ha.user?.is_admin)void this.loadPanelPowerStatus();
    const signature=[p,s,r,startState,ha.user?.is_admin,ready];
    if(this.last && !avaChanged && signature.every((e,i)=>this.last[i]===e))return;
    this.last=signature;
    if(this.setupActive)this.validateSetup();
    if(!ready)return;
    this.profileOnline=this.online && this.avaOnline &&
      !!s?.attributes?.profiles_available && !!ha.user?.is_admin;
    if(!this.profileOnline && this.wasProfileOnline){
      this.profiles=null;this.profilesLoaded=false;this.pin=null;this.pinLoaded=false;
      this.q("#users").replaceChildren();this.renderPin();
    }
    this.wasProfileOnline=this.profileOnline;
    this.q("#accounts").hidden=!this.profileOnline;
    if(this.profileOnline&&!this.setupActive&& !this.profilesLoaded && !this.profilesLoading)void this.loadUsers();
    if(this.profileOnline&&!this.setupActive&& !this.pinLoaded && !this.pinPolling)void this.loadPinStatus();
    const console_version=s?.attributes?.console_version;
    const status=this.q("#status");
    status.className=this.online?"":"off";
    status.textContent=this.online?("En línea"+(console_version?" · v"+console_version:"")):"Sin conexión";
    status.disabled=true;
    this.renderRelease(s?.attributes||{});
    this.games=new Map();
    for(const label of p?.attributes.source_list||[]){
      const m=label.match(/^(.*) \[([A-Z]{4}\d{5})\]$/);
      if(m)this.games.set(m[2],m[1]);
    }
    this.ids=this.online?[...new Set((p.attributes.media_title||"").match(/\b[A-Z]{4}\d{5}\b/g)||[])]:[];
    this.updateHistory(r?.state);
    if (this.pendingTitle && (!this.online || !this.games.has(this.pendingTitle))) {
      this.q('dialog[aria-label="PS5 Connect"]').close();
      this.pendingTitle=null;
    }
    this.renderPower();
    const live=this.q(".live"); live.replaceChildren();
    if(!this.ids.length)live.append(this.node("p",this.online?"No hay aplicaciones abiertas.":"La consola no está conectada. Las acciones de juegos no están disponibles.","muted"));
    for(const id of this.ids){
      const a=this.node("article",""), info=this.node("div",""), controls=this.node("div","","actions");
      info.append(this.node("small",id),this.node("h3",this.games.get(id)||id));
      const state=p.attributes.execution_states?.[id];
      const toggle=state==="stopped"?["resume","Reanudar"]:state==="active"?["suspend","Suspender"]:["choose","Opciones"];
      for(const [key,name] of [toggle,["stop","Cerrar"]]){
        const b=this.button(name,()=>key==="choose"?this.chooseState(id):this.confirmGame(id,key,name),key==="stop"?"danger":"");
        b.disabled=!this.allowed(id); controls.append(b);
      }
      info.append(controls);a.append(this.cover(id),info);live.append(a);
    }
    const gridKey=JSON.stringify([this.online,p?.attributes.source_list,this.ids,this.history,s?.attributes.incomplete,s?.attributes.registered_unavailable,s?.attributes.cover_revision,s?.attributes.launchable_title_ids]);
    if (this.gridKey!==gridKey) {this.gridKey=gridKey;this.grid();}
  }
  updateHistory(recent){
    const entry=this.cfg.entry, owner=JSON.stringify([entry,this.ha.user?.id]);
    if(this.historyOwner!==owner){
      this.historyOwner=owner;
      this.historyKey=null;
      this.history=legacyTitles(entry);
    }
    const active=[...this.ids,...(recent||"").split(",")].filter(id=>this.games.has(id));
    this.history=[...new Set([...active,...this.history])].slice(0,20);
    const key=JSON.stringify([owner,active]);
    if(this.historyKey===key||!entry)return;
    this.historyKey=key;
    const titles=[...new Set([...active,...legacyTitles(entry)])].slice(0,20);
    this.ha.callService("ps5_connect","recent_games",{entry_id:entry,titles},
      undefined,true,true).then(response=>{
        if(this.historyKey!==key)return;
        const saved=this.serviceResult(response)?.titles;
        if(!Array.isArray(saved))throw new Error("Recent games unavailable");
        forgetLegacy(entry);
        this.history=saved;
        if(this.recent && this.isConnected)this.grid();
      }).catch(()=>{if(this.historyKey===key)this.historyKey=null;});
  }
  renderRelease(attributes){
    const update=this.online&&attributes.update_available===true&&
      /^\d+\.\d+\.\d+$/.test(attributes.latest_version||"");
    const result=this.releaseUpdateResult;
    const installed=(attributes.console_version||"").replace(/^[vV]/,"");
    if(result?.success&&installed===result.version)this.releaseUpdateResult=null;
    const outcome=this.releaseUpdateResult;
    const button=this.q("#update-console-elf");
    this.q("#release").hidden=!update&&!outcome;
    button.hidden=!update||outcome?.success===true;
    button.disabled=!this.ha?.user?.is_admin||this.releaseUpdateInProgress;
    if(this.releaseUpdateInProgress)return;
    if(outcome?.success){
      this.q("#release-title").textContent="Consola actualizada · v"+outcome.version;
      this.q("#release-detail").textContent="Versión instalada: v"+outcome.version;
    }else if(outcome?.error){
      this.q("#release-title").textContent="No se pudo actualizar";
      this.q("#release-detail").textContent=outcome.error;
      button.textContent="Reintentar";
    }else if(update){
      button.textContent="Actualizar";
      this.q("#release-title").textContent="Actualización disponible · v"+attributes.latest_version;
      this.q("#release-detail").textContent="Versión instalada: v"+(installed||"desconocida");
    }
  }
  async updateConsoleElf(){
    const button=this.q("#update-console-elf");
    if(button.disabled||!this.ha?.user?.is_admin||this.releaseUpdateInProgress)return;
    this.releaseUpdateInProgress=true;
    button.disabled=true;button.classList.add("loading");button.textContent="Actualizando…";
    this.q("#release").hidden=false;
    this.q("#release-title").textContent="Actualizando consola…";
    this.q("#release-detail").textContent="Enviando la actualización a la consola.";
    try{
      const answer=await this.ha.callService("ps5_connect","update_console_elf",
        {entry_id:this.cfg.entry,confirmed:true},undefined,true,true);
      const result=this.serviceResult(answer);
      if(result?.updated!==true||!/^\d+\.\d+\.\d+$/.test(result.version||""))
        throw new Error("La consola no confirmó la versión actualizada.");
      this.releaseUpdateResult={success:true,version:result.version};
      this.q("#release-title").textContent="Consola actualizada · v"+result.version;
      this.q("#release-detail").textContent="Versión instalada: v"+result.version;
      button.hidden=true;
    }catch(error){
      const detail=this.serviceError(error,"Comprueba la conexión y vuelve a intentarlo.");
      this.releaseUpdateResult={error:detail};
      this.q("#release-title").textContent="No se pudo actualizar";
      this.q("#release-detail").textContent=detail;
      button.hidden=false;button.textContent="Reintentar";
    }finally{
      this.releaseUpdateInProgress=false;button.disabled=!this.ha?.user?.is_admin;
      button.classList.remove("loading");
    }
  }
  async loadPanelPowerStatus(force=false){
    if(!this.ha?.user?.is_admin||this.powerStatusLoading||this.busy||
      !force&&Date.now()-(this.powerStatusCheckedAt||0)<15000)return;
    this.powerStatusLoading=true;this.powerStatusCheckedAt=Date.now();
    try{
      await this.readConsoleState();
    }catch{
      this.hostConnection="unavailable";
      this.restWakeAvailable=false;this.bluetoothStartAvailable=false;this.consoleState="unknown";
    }finally{
      this.powerStatusLoading=false;this.renderPower();
      if(this.setupActive)this.renderSetupDiagnostics();
    }
  }
  updateStartStatus(status){
    this.bluetoothStartAvailable=status?.bluetooth_start_available===true;
    const kind=status?.controller_type;
    const profiles=status?.controller_profiles||[];
    this.savedUsbOnly=kind==="dualshock4"&&!!status.usb_controller&&profiles.some(row=>
      row.name===status.usb_controller&&row.type===kind&&row.has_record===false);
    this.hasVerificationCandidate=profiles.some(row=>row.has_record===true&&
      (kind==="existing"||row.type===kind)&&["ps5ctl","bridge"].includes(row.format));
    this.adapterUnavailable=status?.bluetooth_available===false;
  }
  startUnavailableReason(){
    if(this.hostConnection&&this.hostConnection!=="ready")
      return "No se pudo comprobar el encendido. Revisa la conexión con la app PS5 Connect.";
    if(this.adapterUnavailable)return "El adaptador Bluetooth de Home Assistant no está disponible.";
    if(this.hasVerificationCandidate)return "Falta verificar el mando Bluetooth en Configuración.";
    if(this.savedUsbOnly||this.usbOnly())
      return "DualShock 4 guardado por USB. Falta su registro Bluetooth para encender la PS5 desde apagado.";
    return "El encendido desde apagado requiere un mando Bluetooth verificado.";
  }
  async readConsoleState(){
    const answer=await this.ha.callService("ps5_connect","setup_status",
      {entry_id:this.cfg.entry},undefined,true,true);
    const status=this.serviceResult(answer);
    this.hostConnection=status?.host_connection||"unavailable";
    if(this.hostConnection!=="ready")
      throw new Error("La app local no está vinculada a esta consola");
    this.restWakeAvailable=status?.rest_wake_available===true;
    this.updateStartStatus(status);
    this.consoleState=status?.console_state||"unknown";
    if(this.consoleState==="rest")this.powerTestVerified=false;
    return this.consoleState;
  }
  async waitForConsoleOn(){
    for(let attempt=0;attempt<12;attempt++){
      try{if(await this.readConsoleState()==="on")return true;}catch{}
      if(attempt<11)await new Promise(resolve=>setTimeout(resolve,1500));
    }
    return false;
  }
  renderPower(){
    if(!this.ha||!this.cfg)return;
    const ha=this.ha,power=this.q("#power"),s=ha.states[this.cfg.library];
    const startState=this.cfg.start_button?ha.states[this.cfg.start_button]:null;
    const legacy=!!startState&&startState.state!=="unavailable";
    const rest=this.restWakeAvailable===true&&this.consoleState==="rest";
    const bluetooth=this.bluetoothStartAvailable===true;
    if(!this.online){
      const noJailbreak=s?.attributes.source==="remote_play"||
        this.equipmentStored?.has_jailbreak===false;
      this.q("#status").textContent=this.consoleState==="on"?
        noJailbreak?"PS5 encendida":"PS5 encendida · sin conexión con la consola":
        this.consoleState==="rest"?"PS5 en reposo":
        noJailbreak?"PS5 sin respuesta":"sin conexión con la consola";
    }
    const hint=rest?"Encender desde reposo":this.consoleState==="on"?
      "La PS5 ya está encendida.":bluetooth?"Encendido Bluetooth disponible.":
      !this.hostConnection&&this.powerStatusLoading?"Comprobando el encendido…":
      this.startUnavailableReason()+(this.restWakeAvailable?" Puedes reactivarla desde reposo.":"");
    power.replaceChildren();
    if(ha.user?.is_admin){
      const start=this.button("Encender",()=>this.startConsole(),"primary");
      start.disabled=!(bluetooth||legacy||rest)||!!this.busy||this.consoleState==="on";
      if(!legacy)start.title=hint;
      power.append(start);
      if(!legacy)power.append(this.node("small",hint));
    }
    if(ha.user?.is_admin&&s?.attributes.console_power){
      power.append(this.node("small","Consola"));
      for(const [action,label] of [["standby","Suspender"],["reboot","Reiniciar"],["shutdown","Apagar"]]){
        const button=this.button(label,()=>this.confirmPower(action,label),action==="shutdown"?"danger":"");
        button.disabled=!this.online;
        power.append(button);
      }
    }
    this.renderSummaryPowerTest();
    if(this.q("#setup-complete").open)this.renderCompletion();
  }
  renderSummaryPowerTest(){
    if(!this.cfg||!this.ha||!this.q("#setup-start"))return;
    const pending=this.usbOnly();
    this.q("#setup-success-title").textContent=pending?"Configuración guardada":
      this.powerTestVerified===true?"Encendido comprobado":"Configuración lista";
    const oldButton=this.cfg.start_button&&this.ha.states[this.cfg.start_button];
    const legacy=!!oldButton&&oldButton.state!=="unavailable";
    const rest=this.restWakeAvailable===true&&this.consoleState==="rest";
    const bluetooth=this.bluetoothStartAvailable===true;
    const button=this.q("#setup-start");
    const unavailable=pending&&!legacy&&!bluetooth;
    this.q("#setup-test-instructions").hidden=unavailable;
    button.hidden=unavailable;
    button.disabled=!(bluetooth||legacy)||["on","rest"].includes(this.consoleState)||
      !!this.busy||this.setupStep!=="summary";
    this.q("#setup-power-help").textContent=unavailable?
      "El DualShock 4 se guardó por USB. Para probar el encendido desde apagado falta verificar Bluetooth.":
      this.powerTestVerified===true?
      "Última prueba desde apagado superada: la consola respondió como encendida.":
      this.consoleState==="on"?"Apaga completamente la consola antes de probar Encender.":
      rest?"La consola está en reposo. Apágala completamente antes de probar el encendido desde cero.":
      bluetooth?"Apaga la consola, espera a que termine y pulsa Encender para probar el mando Bluetooth configurado.":
      legacy?"Apaga la consola, espera a que termine y pulsa Encender para probar la secuencia configurada.":
      "La prueba desde apagado necesita un mando Bluetooth configurado u otro método de encendido.";
  }
  async showPad(mode){
    const dialog=this.q("#pad-dialog");
    dialog.replaceChildren(this.node("p","Cargando mando…","muted"));
    if(!dialog.open)dialog.showModal();
    try{
      await import("/ps5-connect-static/dualsense-pad.mjs?v=0.1.2");
      if(!dialog.open)return;
      const code=mode==="code";
      const note=this.node("p",code
        ?"El código permanece en esta pantalla y todavía no se guarda en Home Assistant."
        :"Vista previa: las pulsaciones están deshabilitadas hasta conectar el servicio Bluetooth.",
        "pad-explainer");
      const pad=document.createElement("ps5-connect-pad");
      pad.mode=code?"code":"live";
      if(code){
        pad.labels={codeHint:"Se escribe aquí; no se pulsan botones en la consola."};
        pad.addEventListener("ps5-code-change",event=>{
          note.textContent="Código local: "+event.detail.value.length+" de 4 botones. Todavía no se guarda en Home Assistant.";
        });
      }else{
        pad.labels={liveHint:"Cada pulsación cambia temporalmente la dirección Bluetooth del adaptador."};
        pad.state="disconnected";
        pad.setAttribute("disabled","");
        pad.addEventListener("ps5-button-press",event=>{
          event.stopPropagation();
          this.queueLiveButton(pad,note,event.detail.button);
        });
      }
      pad.addEventListener("ps5-pad-close",()=>dialog.close());
      if(code)dialog.replaceChildren(note,pad);
      else{
        note.textContent="Apaga el mando físico antes de preparar el mando visual.";
        const actions=this.node("div","","actions");
        const connect=this.button("Ya apagué el mando · Preparar",()=>this.openLivePad(pad,note,connect),"primary");
        connect.disabled=!this.ha?.user?.is_admin;
        if(connect.disabled)note.textContent="Solo una persona administradora puede conectar el mando.";
        actions.append(connect);
        dialog.replaceChildren(note,pad,actions);
      }
    }catch{
      dialog.replaceChildren(this.node("p","No se pudo cargar el mando visual.","muted"),
        this.button("Cerrar",()=>dialog.close()));
    }
  }
  async openLivePad(pad,note,button){
    if(button.disabled||!this.ha?.user?.is_admin)return;
    clearInterval(this.livePadTimer);this.livePadTimer=null;
    button.disabled=true;pad.state="connecting";
    note.textContent="Preparando el mando…";
    try{
      const answer=await this.ha.callService("ps5_connect","open_bluetooth_live",
        {entry_id:this.cfg.entry,confirmed:true},undefined,true,true);
      const result=this.serviceResult(answer);
      if(!/^[0-9a-f]{32}$/.test(result?.session_id||""))throw new Error("Sesión sin verificar");
      if(!this.q("#pad-dialog").open){
        this.livePadSession=result.session_id;
        await this.closeLivePad();
        return;
      }
      this.livePadSession=result.session_id;
      this.livePadQueue=[];
      this.livePadEnd=0;
      this.livePadIdleEnd=0;
      pad.setAttribute("remaining-seconds","0");
      pad.removeAttribute("disabled");pad.state="ready";
      note.textContent="Mando listo. Toca un botón para iniciar el ciclo Bluetooth.";
      button.hidden=true;
    }catch{
      pad.state="error";
      note.textContent="No se pudo preparar. Verifica la identidad Bluetooth, apaga el mando físico y vuelve a intentarlo.";
    }finally{button.disabled=false;}
  }
  queueLiveButton(pad,note,button){
    if(!this.livePadSession||pad.hasAttribute("disabled"))return;
    if((this.livePadQueue||[]).length>=32){
      note.textContent="Espera a que terminen las pulsaciones anteriores.";
      return;
    }
    this.livePadQueue.push(button);
    this.startLiveDrain(pad,note);
  }
  startLiveDrain(pad,note){
    if(this.livePadDrainPromise||!this.livePadSession||!this.livePadQueue?.length)return;
    this.livePadDrainPromise=this.drainLiveButtons(pad,note).finally(()=>{
      this.livePadDrainPromise=null;
      this.startLiveDrain(pad,note);
    });
  }
  async drainLiveButtons(pad,note){
    while(this.livePadSession&&this.livePadQueue?.length){
      const button=this.livePadQueue.shift(),session_id=this.livePadSession;
      pad.state="sending";
      try{
        const answer=await this.ha.callService("ps5_connect","press_bluetooth_live",
          {entry_id:this.cfg.entry,session_id,button},undefined,true,true);
        const result=this.serviceResult(answer);
        if(result?.sent!==true||result.button!==button||
          typeof result.cycle_started!=="boolean"||result.idle_seconds!==3||
          !Number.isFinite(result.idle_remaining_seconds)||result.idle_remaining_seconds<0||
          result.idle_remaining_seconds>3||
          !Number.isFinite(result.remaining_seconds)||result.remaining_seconds<0||
          result.remaining_seconds>20)throw new Error("Pulsación sin confirmar");
        if(this.livePadSession!==session_id)return;
        note.textContent="Pulsación enviada: "+(pad.labels?.buttons?.[button]||button)+".";
        const now=Date.now();
        if(result.cycle_started||!this.livePadEnd||now>=this.livePadEnd){
          this.livePadEnd=now+Math.min(20,Math.max(0,Number(result.remaining_seconds)))*1000;
        }
        this.livePadIdleEnd=now+result.idle_remaining_seconds*1000;
        this.startLivePadExpiry(pad,note);
        pad.state="ready";
      }catch{
        this.livePadQueue=[];
        pad.setAttribute("disabled","");pad.state="error";
        note.textContent="No se confirmó la pulsación. Cierra y vuelve a abrir el mando.";
        void this.closeLivePad();
        return;
      }
    }
  }
  startLivePadExpiry(pad,note){
    clearInterval(this.livePadTimer);
    this.livePadTimer=setInterval(()=>{
      const now=Date.now(),expires=Math.min(this.livePadEnd,this.livePadIdleEnd);
      const remaining=Math.max(0,(expires-now)/1000);
      pad.setAttribute("remaining-seconds",String(remaining));
      if(remaining<=0){
        clearInterval(this.livePadTimer);this.livePadTimer=null;
        this.livePadEnd=0;this.livePadIdleEnd=0;
        pad.setAttribute("remaining-seconds","0");
        if(this.livePadSession){
          pad.state="ready";
          note.textContent="Adaptador restaurado. Toca otro botón para iniciar un nuevo ciclo.";
        }
      }
    },100);
  }
  async closeLivePad(){
    clearInterval(this.livePadTimer);this.livePadTimer=null;
    this.livePadQueue=[];
    this.livePadEnd=0;this.livePadIdleEnd=0;
    const session_id=this.livePadSession;
    this.livePadSession=null;
    if(!session_id||!this.ha||!this.cfg)return;
    try{
      await this.ha.callService("ps5_connect","close_bluetooth_live",
        {entry_id:this.cfg.entry,session_id},undefined,true,true);
    }catch{
      this.q("#notice").textContent="No se pudo confirmar que el adaptador Bluetooth volvió al sistema.";
    }
  }
  serviceResult(value){
    return value?.response??value?.service_response??value?.result??value;
  }
  serviceError(error,fallback){
    const detail=typeof error?.message==="string"?error.message.trim():"";
    return detail?`${fallback} ${detail}`:fallback;
  }
  async loadPinStatus(){
    if(this.setupActive||!this.profileOnline||this.pinPolling)return;
    const generation=this.avaGeneration||0;
    this.pinPolling=true;
    try{
      const answer=await this.ha.callService("ps5_connect","pin_status",
        {entry_id:this.cfg.entry},undefined,true,true);
      if(generation!==(this.avaGeneration||0)||!this.profileOnline)return;
      const result=this.serviceResult(answer);
      this.setPin(result);this.pinLoaded=result?.available!==false;
      this.lastPinPoll=Date.now();
    }catch{}finally{
      this.pinPolling=false;
      if(generation!==(this.avaGeneration||0)&&this.profileOnline&&!this.setupActive&&
        !this.pinLoaded)void this.loadPinStatus();
    }
  }
  async loadUsers(force=false){
    if(this.setupActive||!this.profileOnline||this.profilesLoading)return;
    if(this.profilesLoaded&&!force)return;
    const generation=this.avaGeneration||0;
    this.profilesLoading=true;
    const target=this.q("#users");
    target.replaceChildren(this.node("p","Leyendo usuarios de la consola…","muted"));
    try{
      const answer=await this.ha.callService("ps5_connect","users",{entry_id:this.cfg.entry},undefined,true,true);
      if(generation!==(this.avaGeneration||0)||!this.profileOnline)return;
      const result=this.serviceResult(answer);
      if(result?.available===false){
        this.profilesLoaded=false;
        target.replaceChildren(this.node("p","Perfiles disponibles cuando la consola esté conectada.","muted"));
        return;
      }
      if(!Array.isArray(result?.users))throw new Error("Respuesta de usuarios incompleta");
      this.profiles=result.users;this.profilesLoaded=true;
      this.renderUsers();
    }catch(error){
      if(generation===(this.avaGeneration||0)&&this.profileOnline)
        target.replaceChildren(this.node("p","No se pudieron leer los usuarios. Pulsa Actualizar para repetir.","muted"));
    }finally{
      this.profilesLoading=false;
      if(generation!==(this.avaGeneration||0)&&this.profileOnline&&!this.setupActive&&
        !this.profilesLoaded)void this.loadUsers();
    }
  }
  renderUsers(){
    const target=this.q("#users"),rows=this.profiles||[];
    target.replaceChildren();
    if(!rows.length){target.append(this.node("p","La consola no informó usuarios.","muted"));return;}
    for(const user of rows){
      const card=this.node("div","","user"),image=user.avatar?this.node("img",""):this.node("div",(user.name||"?").slice(0,1).toUpperCase(),"fallback");
      if(user.avatar){image.src=user.avatar;image.alt="";}
      const info=this.node("div","");
      info.append(this.node("strong",user.name||user.uid_hex||"Usuario"),
        this.node("small","Usuario "+(user.uid_hex||user.uid)),
        this.node("small",user.slot==null?"Sin cuenta asociada":user.activated?"Cuenta activa":"Cuenta sin activar"),
        this.node("code","ID: "+(user.account_id_hex||"—")),
        this.node("code","Base64: "+(user.account_id_b64||"—")));
      if(!user.activated && !user.account_id_hex && Number.isInteger(user.slot)){
        info.append(this.button("Activar cuenta",()=>this.confirmActivate(user),"primary"));
      }
      card.append(image,info);target.append(card);
    }
  }
  confirmActivate(user){
    const d=this.modal("Cuenta · "+(user.name||user.uid_hex),"Activar cuenta",
      "La consola asignará un ID aleatorio de 64 bits a este usuario. Confirma solo si esta cuenta no tiene ID; cambiarlo puede afectar las partidas asociadas a otro ID.");
    const row=this.node("div","","actions");
    row.append(this.button("Cancelar",()=>d.close()),this.button("Activar",async()=>{
      d.close();if(this.busy||!this.profileOnline)return;
      this.busy=true;const msg=this.q("#notice");
      try{
        msg.textContent="Activando cuenta…";
        const answer=await this.ha.callService("ps5_connect","activate_account",
          {entry_id:this.cfg.entry,uid:user.uid},undefined,true,true);
        const result=this.serviceResult(answer);
        if(!result?.user?.account_id_hex)throw new Error("Activación sin verificar");
        msg.textContent="Cuenta activada: "+result.user.account_id_hex;
        await this.loadUsers(true);
      }catch{msg.textContent="No se pudo verificar la activación. Actualiza los usuarios antes de repetir.";}
      finally{this.busy=false;}
    },"primary"));d.append(row);
  }
  async generatePin(){
    if(this.busy||!this.profileOnline)return;
    const generation=this.avaGeneration||0;
    this.busy=true;const msg=this.q("#notice"),button=this.q("#generate-pin");button.disabled=true;
    try{
      msg.textContent="Solicitando PIN a la consola…";
      const answer=await this.ha.callService("ps5_connect","generate_pin",
        {entry_id:this.cfg.entry},undefined,true,true);
      if(generation!==(this.avaGeneration||0)||this.avaOnline!==true||!this.profileOnline)
        throw new Error("Console service disconnected during PIN generation");
      this.setPin(this.serviceResult(answer));
      msg.textContent="PIN de Remote Play generado.";
    }catch{msg.textContent="No se pudo confirmar el PIN. Comprueba la consola antes de repetir.";}
    finally{this.busy=false;button.disabled=false;}
  }
  setPin(status){
    if(!status||typeof status.state!=="string")return;
    this.pin=status;this.pinDeadline=Date.now()+Math.max(0,Number(status.seconds_left)||0)*1000;
    this.renderPin();
  }
  renderPin(){
    const target=this.q("#pin-status");target.replaceChildren();
    const state=this.pin?.state||"idle";
    if(this.pin?.pin && ["waiting","starting"].includes(state)){
      target.append(this.node("code",this.pin.pin),
        this.node("small",Math.max(0,Math.ceil((this.pinDeadline-Date.now())/1000))+" segundos restantes"));
    }else if(state==="paired")target.append(this.node("span","Dispositivo emparejado."));
    else if(state==="failed")target.append(this.node("span",this.pin.err||"No se pudo generar el PIN."));
    else if(state==="timeout")target.append(this.node("span","El PIN expiró."));
    else if(state==="unavailable")target.append(this.node("span","La consola no está conectada."));
    else target.append(this.node("span","Sin PIN activo."));
  }
  tickPin(){
    if(this.setupActive||!this.profileOnline||!this.pin)return;
    const generation=this.avaGeneration||0;
    this.renderPin();
    if(document.hidden||!["waiting","starting"].includes(this.pin.state))return;
    if(Date.now()-(this.lastPinPoll||0)<5000||this.pinPolling)return;
    this.lastPinPoll=Date.now();this.pinPolling=true;
    this.ha.callService("ps5_connect","pin_status",{entry_id:this.cfg.entry},undefined,true,true)
      .then(answer=>{
        if(generation===(this.avaGeneration||0)&&this.profileOnline&&!this.setupActive)
          this.setPin(this.serviceResult(answer));
      }).catch(()=>{}).finally(()=>{
        this.pinPolling=false;
        if(generation!==(this.avaGeneration||0)&&this.profileOnline&&!this.setupActive&&
          !this.pinLoaded)void this.loadPinStatus();
      });
  }
  allowed(id){
    if(!this.online||id.startsWith("NPXS")||id==="PSUP00001")return false;
    if(/^RP(?:GM|MD)\d{5}$/.test(id)){
      const library=this.ha?.states?.[this.cfg?.library]?.attributes;
      return library?.source==="remote_play"&&library?.incomplete===false&&
        Array.isArray(library.launchable_title_ids)&&library.launchable_title_ids.includes(id);
    }
    return true;
  }
  grid(){
    const grid=this.q("#games"); const items=document.createDocumentFragment();
    const normalize=s=>s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"");
    const term=normalize(this.q("input").value.trim());
    for(const id of this.recent?this.history:this.games.keys()){
      const name=this.games.get(id);if(!name||!normalize(name+" "+id).includes(term))continue;
      const tile=this.button("",()=>this.confirmGame(id,"launch","Iniciar"),"tile");
      tile.title=name+" · "+id+(this.online&&!this.allowed(id)&&/^RP(?:GM|MD)\d{5}$/.test(id)?
        " · lectura pendiente de confirmar":"");
      tile.disabled=!this.allowed(id)||this.ids.includes(id);
      tile.append(this.cover(id),this.node("strong",name),this.node("small",this.ids.includes(id)?"En ejecución":id));
      items.append(tile);
    }
    grid.replaceChildren(items);
    this.q("#count").textContent=grid.childElementCount+" de "+this.games.size+" títulos"+((this.last[1]?.attributes.incomplete||this.last[1]?.attributes.registered_unavailable)?" · lista por verificar":"");
    if(!grid.childElementCount)grid.append(this.node("p","Sin títulos para mostrar.","muted"));
  }
  modal(label,title,body){
    const d=this.q('dialog[aria-label="PS5 Connect"]');d.replaceChildren(this.node("div",label,"tag"),this.node("h2",title),this.node("p",body));
    if(!d.open)d.showModal();return d;
  }
  chooseState(id){
    this.pendingTitle=id;
    const d=this.modal("Estado sin confirmar",this.games.get(id)||id,"La consola no indica si esta aplicación está suspendida. Elige la acción que quieres solicitar.");
    const row=this.node("div","","actions");
    row.append(this.button("Cancelar",()=>d.close()),
      this.button("Suspender",()=>this.confirmGame(id,"suspend","Suspender")),
      this.button("Reanudar",()=>this.confirmGame(id,"resume","Reanudar")));
    d.append(row);
  }
  async startConsole(){
    if(this.busy||!this.ha.user?.is_admin)return false;
    this.busy=true;
    const msg=this.q("#notice");
    let requested=false;
    try{
      this.renderPower();
      msg.textContent="Comprobando el estado de la consola…";
      let statusAvailable=true;
      try{await this.readConsoleState();}
      catch{
        statusAvailable=false;this.hostConnection="unavailable";this.consoleState="unknown";
        this.restWakeAvailable=false;this.bluetoothStartAvailable=false;
      }
      if(this.consoleState==="on"){
        msg.textContent="La consola ya estaba encendida. Apágala antes de probar el encendido.";
        return "already_on";
      }
      const oldButton=this.cfg.start_button&&this.ha.states[this.cfg.start_button];
      const legacy=!!oldButton&&oldButton.state!=="unavailable";
      const rest=this.restWakeAvailable===true&&this.consoleState==="rest";
      const bluetooth=this.bluetoothStartAvailable===true;
      if(rest){
        msg.textContent="Reactivando desde reposo…";
        requested=true;
        const answer=await this.ha.callService("ps5_connect","wake_from_rest",
          {entry_id:this.cfg.entry},undefined,true,true);
        if(this.serviceResult(answer)?.on!==true)throw new Error("Encendido sin verificar");
        this.consoleState="on";
        this.restWakeVerified=true;
        this.powerTestVerified=false;
        msg.textContent="La consola salió de reposo. Esta prueba no verifica el encendido desde apagado.";
        return "rest_wake";
      }else if(bluetooth){
        msg.textContent="Encendiendo con el mando Bluetooth configurado…";
        const languages={es:"spa",en:"eng",de:"deu",fr:"fra",it:"ita",nl:"nld"};
        const language=languages[(this.ha?.language||"en").split("-")[0]]||"eng";
        requested=true;
        const answer=await this.ha.callService("ps5_connect","start_bluetooth",
          {entry_id:this.cfg.entry,language},undefined,true,true);
        const result=this.serviceResult(answer);
        if(result?.on===true&&result.source==="already_on"){
          this.consoleState="on";
          msg.textContent="La consola ya estaba encendida. Apágala antes de probar el encendido.";
          return "already_on";
        }
        if(result?.on!==true||result.source!=="bluetooth_wake")
          throw new Error("Encendido Bluetooth sin confirmar");
        this.consoleState="on";this.powerTestVerified=true;
        msg.textContent="La consola encendió y Uso a distancia confirmó la sesión"+
          (this.equipmentStored?.has_jailbreak?"; la consola respondió.":".");
        return true;
      }else if(legacy){
        msg.textContent="Iniciando secuencia de encendido…";
        await this.ha.callService("button","press",{entity_id:this.cfg.start_button});
        if(statusAvailable){
          msg.textContent="Solicitud enviada. Esperando la respuesta de la consola…";
          if(await this.waitForConsoleOn()){
            this.powerTestVerified=true;
            msg.textContent="La consola respondió como encendida.";
            return true;
          }
        }
        this.powerTestVerified=false;
        msg.textContent="Encender · solicitud enviada, pero la consola no confirmó el arranque.";
        return null;
      }
      msg.textContent=this.startUnavailableReason();
      return false;
    }catch{
      this.powerTestVerified=false;
      // A later startup step can fail after the console has already powered on.
      if(requested){
        try{
          if(await this.readConsoleState()==="on"){
            msg.textContent="La PS5 está encendida, pero no se pudo confirmar la secuencia completa.";
            return "on_after_error";
          }
        }catch{}
      }
      msg.textContent="No se pudo verificar el encendido. Comprueba la consola antes de repetir.";
      return false;
    }finally{
      this.busy=false;this.renderPower();
      if(this.setupActive)this.renderSetupDiagnostics();
    }
  }
  confirmPower(action,label){
    this.pendingTitle=null;
    const d=this.modal("Energía · PS5",label+" la consola",
      action==="standby"?"La consola entrará en modo de reposo y se interrumpirá la sesión actual.":"Se interrumpirán las aplicaciones y transferencias en curso. Guarda tu partida antes de continuar.");
    const row=this.node("div","","actions");
    row.append(this.button("Cancelar",()=>d.close()),this.button(label,async()=>{
      d.close();
      if(!this.online||this.busy||!this.ha.user?.is_admin)return;
      this.busy=true;
      const msg=this.q("#notice");
      try{
        msg.textContent="Enviando solicitud…";
        await this.ha.callService("ps5_connect","power",{action,entry_id:this.cfg.entry});
        msg.textContent=label+" · Solicitud enviada a la consola.";
      }catch{msg.textContent="No se pudo confirmar la orden. Comprueba la consola antes de repetirla."}
      finally{this.busy=false}
    },"primary"));
    d.append(row);
  }
  confirmGame(id,key,name){
    this.pendingTitle=id;
    const d=this.modal(name+" · "+id,this.games.get(id)||id,key==="launch"?"Abrir este título puede interrumpir la partida actual.":key==="stop"?"Se cerrará esta aplicación. Puedes perder el progreso sin guardar.":"Confirma la acción para esta aplicación.");
    const row=this.node("div","","actions");
    row.append(this.button("Cancelar",()=>d.close()),this.button(name,async()=>{
      d.close();
      if(this.busy||!this.games.has(id)||!this.allowed(id)||this.ids.includes(id)===(key==="launch"))return;
      this.busy=true;const msg=this.q("#notice");
      try{
        msg.textContent="Enviando solicitud…";
        await this.ha.callService("ps5_connect",key,{title_id:id,entry_id:this.cfg.entry});
        msg.textContent=name+" · "+id+" · Solicitud enviada.";
      }catch{msg.textContent="No se pudo confirmar la acción. Revisa el estado de la consola."}
      finally{this.busy=false}
    },"primary"));d.append(row);
  }
  getCardSize(){return 14}
}
// A new module URL alone cannot replace a custom element in an open HA app.
// Keep the unversioned tag available for older dashboard registrations.
const panelVersion = new URL(import.meta.url).searchParams.get("v");
const legacyTag = "ps5-connect-panel";
if (panelVersion && /^\d+\.\d+\.\d+$/.test(panelVersion)) {
  const tag = legacyTag + "-v" + panelVersion.replaceAll(".", "-");
  if (!customElements.get(tag)) customElements.define(tag, PS5ConnectPanel);
}
if (!customElements.get(legacyTag)) {
  customElements.define(legacyTag, class extends PS5ConnectPanel {});
}
