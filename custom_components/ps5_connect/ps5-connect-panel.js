// Same-origin thumbnail cache. Keep decoded covers small enough for mobile browsers.
const COVER_TTL = 90 * 86400000;
const artwork = new Map();
const jobs = [];
let active = 0;
let database;
function coverDatabase() {
  if (!database) database = new Promise((resolve, reject) => {
    const request = indexedDB.open("ps5-connect-art-v1", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("covers");
    request.onsuccess = () => resolve(request.result);
    request.onerror = request.onblocked = () => reject(new Error("Storage unavailable"));
  });
  return database;
}
async function cachedCover(key, value) {
  const db = await coverDatabase();
  return new Promise((resolve, reject) => {
    const tx=db.transaction("covers",value?"readwrite":"readonly");
    const store=tx.objectStore("covers");
    const req=value?store.put(value,key):store.get(key);
    tx.oncomplete=()=>resolve(req.result);
    tx.onabort=tx.onerror=()=>reject(tx.error);
  });
}
async function thumbnail(key) {
  let cached;
  try { cached=await cachedCover(key); } catch {}
  if(cached?.expires>Date.now() && cached.blob instanceof Blob)return cached;
  try {
    const response=await fetch(key,{cache:"no-cache",signal:AbortSignal.timeout(20000)});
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
    const result={blob,expires:Date.now()+COVER_TTL};
    try {await cachedCover(key,result);} catch {}
    return result;
  } catch(error) {
    if(cached?.blob)return {...cached,expires:Date.now()+60000};
    throw error;
  }
}
function processCovers(){
  while(active<4 && jobs.length){
    const {key,resolve,reject}=jobs.shift();
    active++;
    thumbnail(key).then(({blob,expires})=>{
      const entry=artwork.get(key);
      entry.expires=expires;
      entry.url=URL.createObjectURL(blob);
      resolve(entry.url);
    }).catch(err=>{artwork.delete(key);reject(err)}).finally(()=>{active--;processCovers()});
  }
}
function coverUrl(key) {
  let item=artwork.get(key);
  if(item?.expires>Date.now())return item.promise;
  if(item?.url)URL.revokeObjectURL(item.url);
  item={expires:Infinity,promise:new Promise((resolve,reject)=>jobs.push({key,resolve,reject}))};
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
button,input{font:inherit;color:inherit;border-radius:12px;background:#1c2b45;border:1px solid #344662;padding:10px 16px}
button{cursor:pointer;font-weight:600;font-size:14px}button:hover{background:#31466a}button:disabled{opacity:.45;cursor:default}
button.loading:disabled{opacity:1;cursor:wait}
button.loading{position:relative;overflow:hidden;padding-bottom:13px}
button.loading::after{content:"";position:absolute;bottom:0;left:0;width:38%;height:4px;background:#357bd1;animation:update-progress 1.15s ease-in-out infinite alternate}
@keyframes update-progress{from{transform:translateX(-100%)}to{transform:translateX(270%)}}
button:focus-visible,input:focus-visible{outline:3px solid #81caff;outline-offset:3px}
.primary,button.selected{background:#a2d4ff;color:#071633;border-color:transparent}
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
@media(max-width:640px){#pad-dialog{padding:8px}#controller-ui .actions button{min-height:44px}}
</style>
<main>
<header><h1>PS5<span> Connect</span></h1><div class="row"><button id="status" type="button"></button></div></header>
<div id="power" class="actions"></div>
<div id="notice" role="status"></div>
<section id="accounts" class="section" hidden><div class="row"><h2>Usuarios</h2><button id="refresh-users" type="button">Actualizar</button></div><div id="users"></div>
<div id="pin"><div class="row"><h3>Remote Play</h3><button id="generate-pin" type="button">Generar PIN</button></div><div id="pin-status" role="status" class="muted">Sin PIN activo.</div></div></section>
<section id="controller-ui" class="section"><div class="row"><h2>Mando</h2><small>Vista previa</small></div>
<p class="muted">El código se escribe aquí sin pulsar botones en la consola. El mando en vivo estará disponible cuando se conecte el servicio Bluetooth.</p>
<div class="actions"><button id="show-code" type="button">Código del perfil</button><button id="show-controller" type="button">Ver mando Bluetooth</button></div></section>
<section class="section"><h2>En ejecución</h2><div class="live"></div></section>
<section class="section"><div class="row"><h2>Biblioteca</h2><small id="count"></small></div>
<nav><button id="all" class="selected">Todos</button><button id="recent">Recientes</button><input type="search" placeholder="Buscar por nombre o ID" aria-label="Buscar juegos"></nav>
<div id="games"></div></section></main><dialog aria-label="PS5 Connect"></dialog><dialog id="pad-dialog" aria-label="Mando PS5 Connect"></dialog>`;
    this.q = s => root.querySelector(s);
    this.q("input").oninput = () => this.grid();
    this.q("#refresh-users").onclick = () => this.loadUsers(true);
    this.q("#generate-pin").onclick = () => this.generatePin();
    this.q("#show-code").onclick = () => this.showPad("code");
    this.q("#show-controller").onclick = () => this.showPad("live");
    this.q("#pad-dialog").addEventListener("close", event => event.target.replaceChildren());
    for (const key of ["all","recent"]) this.q("#"+key).onclick = () => {
      this.recent = key === "recent";
      this.q("#all").classList.toggle("selected",!this.recent);
      this.q("#recent").classList.toggle("selected",this.recent);
      this.grid();
    };
  }
  connectedCallback(){
    if(!this.profileTimer)this.profileTimer=setInterval(()=>this.tickPin(),1000);
  }
  disconnectedCallback(){
    clearInterval(this.profileTimer);this.profileTimer=null;
  }
  node(tag, text, cls="") {
    const e = document.createElement(tag); e.className=cls; e.textContent=text; return e;
  }
  button(text, fn, cls="") {
    const b=this.node("button",text,cls); b.onclick=fn; return b;
  }
  cover(id) {
    const img=this.node("img",""); img.alt=""; img.loading="eager";img.decoding="async";
    img.onerror=()=>img.replaceWith(this.node("div",(this.games.get(id)||id).slice(0,2).toUpperCase(),"fallback"));
    coverUrl((this.cfg.art||"/local/ps5")+"/"+id+".png")
      .then(url=>{img.src=url}).catch(()=>img.onerror());
    return img;
  }
  set hass(ha) {
    this.ha=ha;
    if (!this.cfg || !ha) return;
    if (this.menu) { this.menu.hass=ha; this.menu.narrow=this.mobile; }
    const p=ha.states[this.cfg.player], s=ha.states[this.cfg.library], r=ha.states[this.cfg.recent];
    const startState=this.cfg.start_button?ha.states[this.cfg.start_button]:null;
    const signature=[p,s,r,startState,ha.user?.is_admin];
    if(this.last && signature.every((e,i)=>this.last[i]===e))return;
    this.last=signature;
    this.online=!!p && !["unknown","unavailable"].includes(p.state);
    this.profileOnline=this.online && !!s?.attributes?.profiles_available && !!ha.user?.is_admin;
    if(!this.profileOnline && this.wasProfileOnline){
      this.profiles=null;this.profilesLoaded=false;this.pin=null;this.pinLoaded=false;
      this.q("#users").replaceChildren();this.renderPin();
    }
    this.wasProfileOnline=this.profileOnline;
    this.q("#accounts").hidden=!this.profileOnline;
    if(this.profileOnline && !this.profilesLoaded && !this.profilesLoading)void this.loadUsers();
    if(this.profileOnline && !this.pinLoaded && !this.pinPolling)void this.loadPinStatus();
    const console_version=s?.attributes?.console_version;
    const status=this.q("#status");
    status.className=this.online?"":"off";
    status.textContent=this.online?("En línea"+(console_version?" · v"+console_version:"")):"Sin conexión";
    status.disabled=true;
    this.games=new Map();
    for(const label of p?.attributes.source_list||[]){
      const m=label.match(/^(.*) \[([A-Z]{4}\d{5})\]$/);
      if(m)this.games.set(m[2],m[1]);
    }
    this.ids=this.online?[...new Set((p.attributes.media_title||"").match(/\b[A-Z]{4}\d{5}\b/g)||[])]:[];
    let history = [];
    const key = "ps5_connect.recent." + this.cfg.entry;
    try {history = JSON.parse(localStorage.getItem(key)||"[]")} catch {}
    if (!Array.isArray(history)) history=[];
    this.history=[...new Set([...this.ids,...(r?.state||"").split(","),...history])]
      .filter(id=>this.games.has(id)).slice(0,20);
    if(this.online && this.history.length){
      try {localStorage.setItem(key, JSON.stringify(this.history))} catch {}
    }
    if (this.pendingTitle && (!this.online || !this.games.has(this.pendingTitle))) {
      this.q("dialog").close();
      this.pendingTitle=null;
    }
    const power=this.q("#power");
    power.replaceChildren();
    if(ha.user?.is_admin){
      const start=this.button("Encender",()=>this.startConsole(),"primary");
      start.disabled=!startState||startState.state==="unavailable"||this.busy;
      if(!this.cfg.start_button)start.title="El encendido estará disponible cuando se configure un método de inicio en PS5 Connect.";
      power.append(start);
    }
    if(ha.user?.is_admin && s?.attributes.console_power){
      power.append(this.node("small","Consola"));
      for(const [action,label] of [["standby","Suspender"],["reboot","Reiniciar"],["shutdown","Apagar"]]){
        const b=this.button(label,()=>this.confirmPower(action,label),action==="shutdown"?"danger":"");
        b.disabled=!this.online;
        power.append(b);
      }
    }
    const live=this.q(".live"); live.replaceChildren();
    if(!this.ids.length)live.append(this.node("p",this.online?"No hay aplicaciones abiertas.":"La PS5 no responde. Los controles están desactivados.","muted"));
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
    const gridKey=JSON.stringify([this.online,p?.attributes.source_list,this.ids,this.history,s?.attributes.incomplete,s?.attributes.registered_unavailable,s?.attributes.cover_revision]);
    if (this.gridKey!==gridKey) {this.gridKey=gridKey;this.grid();}
  }
  async showPad(mode){
    const dialog=this.q("#pad-dialog");
    dialog.replaceChildren(this.node("p","Cargando mando…","muted"));
    if(!dialog.open)dialog.showModal();
    try{
      await import("/ps5-connect-static/dualsense-pad.mjs?v=0.1.1");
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
        pad.labels={liveHint:"Vista previa. Los botones no envían pulsaciones a la consola.",
          states:{disconnected:"Servicio Bluetooth pendiente"}};
        pad.state="disconnected";
        pad.setAttribute("disabled","");
        pad.addEventListener("ps5-button-press",event=>event.stopPropagation());
      }
      pad.addEventListener("ps5-pad-close",()=>dialog.close());
      dialog.replaceChildren(note,pad);
    }catch{
      dialog.replaceChildren(this.node("p","No se pudo cargar el mando visual.","muted"),
        this.button("Cerrar",()=>dialog.close()));
    }
  }
  serviceResult(value){
    return value?.response??value?.service_response??value?.result??value;
  }
  async loadPinStatus(){
    if(!this.profileOnline||this.pinPolling)return;
    this.pinPolling=true;
    try{
      const answer=await this.ha.callService("ps5_connect","pin_status",
        {entry_id:this.cfg.entry},undefined,true,true);
      this.setPin(this.serviceResult(answer));this.pinLoaded=true;
      this.lastPinPoll=Date.now();
    }catch{}finally{this.pinPolling=false;}
  }
  async loadUsers(force=false){
    if(!this.profileOnline||this.profilesLoading)return;
    if(this.profilesLoaded&&!force)return;
    this.profilesLoading=true;
    const target=this.q("#users");
    target.replaceChildren(this.node("p","Leyendo usuarios de la consola…","muted"));
    try{
      const answer=await this.ha.callService("ps5_connect","users",{entry_id:this.cfg.entry},undefined,true,true);
      const result=this.serviceResult(answer);
      if(!Array.isArray(result?.users))throw new Error("Respuesta de usuarios incompleta");
      this.profiles=result.users;this.profilesLoaded=true;
      this.renderUsers();
    }catch(error){target.replaceChildren(this.node("p","No se pudieron leer los usuarios. Pulsa Actualizar para repetir.","muted"));}
    finally{this.profilesLoading=false;}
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
    this.busy=true;const msg=this.q("#notice"),button=this.q("#generate-pin");button.disabled=true;
    try{
      msg.textContent="Solicitando PIN a la consola…";
      const answer=await this.ha.callService("ps5_connect","generate_pin",
        {entry_id:this.cfg.entry},undefined,true,true);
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
    else target.append(this.node("span","Sin PIN activo."));
  }
  tickPin(){
    if(!this.profileOnline||!this.pin)return;
    this.renderPin();
    if(document.hidden||!["waiting","starting"].includes(this.pin.state))return;
    if(Date.now()-(this.lastPinPoll||0)<5000||this.pinPolling)return;
    this.lastPinPoll=Date.now();this.pinPolling=true;
    this.ha.callService("ps5_connect","pin_status",{entry_id:this.cfg.entry},undefined,true,true)
      .then(answer=>this.setPin(this.serviceResult(answer)))
      .catch(()=>{}).finally(()=>{this.pinPolling=false});
  }
  allowed(id){return this.online && !id.startsWith("NPXS") && id!=="PSUP00001"}
  grid(){
    const grid=this.q("#games"); const items=document.createDocumentFragment();
    const normalize=s=>s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"");
    const term=normalize(this.q("input").value.trim());
    for(const id of this.recent?this.history:this.games.keys()){
      const name=this.games.get(id);if(!name||!normalize(name+" "+id).includes(term))continue;
      const tile=this.button("",()=>this.confirmGame(id,"launch","Iniciar"),"tile");
      tile.title=name+" · "+id;tile.disabled=!this.allowed(id)||this.ids.includes(id);
      tile.append(this.cover(id),this.node("strong",name),this.node("small",this.ids.includes(id)?"En ejecución":id));
      items.append(tile);
    }
    grid.replaceChildren(items);
    this.q("#count").textContent=grid.childElementCount+" de "+this.games.size+" títulos"+((this.last[1]?.attributes.incomplete||this.last[1]?.attributes.registered_unavailable)?" · lista por verificar":"");
    if(!grid.childElementCount)grid.append(this.node("p","Sin títulos para mostrar.","muted"));
  }
  modal(label,title,body){
    const d=this.q("dialog");d.replaceChildren(this.node("div",label,"tag"),this.node("h2",title),this.node("p",body));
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
    if(this.busy||!this.cfg.start_button||!this.ha.user?.is_admin)return;
    this.busy=true;
    const msg=this.q("#notice");
    try{
      msg.textContent="Iniciando secuencia de encendido…";
      await this.ha.callService("button","press",{entity_id:this.cfg.start_button});
      msg.textContent="Encender · solicitud enviada. Comprueba el estado de la consola.";
    }catch{
      msg.textContent="No se pudo iniciar el encendido. Comprueba el estado de PS5 Connect antes de repetir.";
    }finally{this.busy=false;}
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
if(!customElements.get("ps5-connect-panel"))customElements.define("ps5-connect-panel",PS5ConnectPanel);
