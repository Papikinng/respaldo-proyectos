// Página web del equipo (celular o computadora): http://192.168.4.1
// La sirve el propio ESP32. Pide el estado cada segundo a /api/estado y manda órdenes a /api/cmd.
#pragma once

static const char PAGINA_WEB[] PROGMEM = R"HTML(<!DOCTYPE html>
<html lang="es"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0a0e14">
<title>Equipo de desinfección</title>
<style>
:root{--bg:#0a0e14;--card:#121923;--card2:#19222e;--line:#232f3e;--text:#e9eef5;--muted:#8a97a9;
--ac:#22d3ee;--ok:#34d399;--warn:#fbbf24;--bad:#f87171;--dark:#0a0e14}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:980px;margin:0 auto;padding:16px 16px calc(24px + env(safe-area-inset-bottom))}
header{display:flex;align-items:center;gap:12px;margin-bottom:14px}
.logo{width:44px;height:44px;border-radius:12px;background:#0f3a45;color:var(--ac);display:grid;place-items:center;font-weight:800}
h1{font-size:18px;margin:0}.sub{color:var(--muted);font-size:12px}
.con{margin-left:auto;font-size:12px;padding:6px 12px;border-radius:99px;border:1px solid var(--line);color:var(--muted);white-space:nowrap}
.con.on{color:var(--ok);border-color:#10382d}.con.off{color:var(--bad)}
.banner{border-radius:14px;padding:16px 18px;margin-bottom:14px;border:2px solid var(--line);background:var(--card2)}
.banner b{display:block;font-size:20px;letter-spacing:.3px}.banner span{display:block;color:inherit;opacity:.85;font-size:14px;margin-top:2px}
.b-ok{background:#10382d;border-color:var(--ok)}.b-ok b{color:var(--ok)}
.b-run{background:#0f3a45;border-color:var(--ac)}.b-run b{color:var(--ac)}
.b-warn{background:#3d2f0c;border-color:var(--warn)}.b-warn b{color:var(--warn)}
.b-bad{background:var(--bad);border-color:var(--bad);color:var(--dark)}
.grid{display:grid;grid-template-columns:3fr 2fr;gap:14px}
@media(max-width:720px){.grid{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;margin-bottom:14px}
.card h2{font-size:11px;letter-spacing:1px;color:var(--muted);margin:0 0 10px;text-transform:uppercase}
.cuenta{font-size:clamp(56px,16vw,88px);font-weight:800;text-align:center;font-variant-numeric:tabular-nums;color:var(--muted)}
.csub{text-align:center;color:var(--muted)}
.bar{height:10px;border-radius:5px;background:var(--card2);margin:14px 4px 4px;overflow:hidden}
.bar i{display:block;height:100%;width:0;background:var(--ac);transition:width .4s}
.fila{display:flex;justify-content:space-between;align-items:center;padding:8px 0}
.chip{min-width:120px;text-align:center;padding:6px 10px;border-radius:99px;background:var(--card2);color:var(--muted);font-weight:700;font-size:13px}
.temp{font-size:24px;font-weight:800;color:var(--ac)}
.btns{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
button{font:inherit;font-weight:700;border:0;border-radius:12px;padding:16px 8px;font-size:18px;background:var(--card2);color:var(--muted);cursor:pointer}
button:disabled{opacity:.45;cursor:default}
.ac:not(:disabled){background:var(--ac);color:var(--dark)}
.okb:not(:disabled){background:var(--ok);color:var(--dark)}
.badb:not(:disabled){background:var(--bad);color:var(--dark)}
.otro{display:flex;gap:10px;margin-top:12px;align-items:center}
.otro label{flex:1;color:var(--muted);font-size:14px}
.otro input{width:84px;font:inherit;font-size:18px;font-weight:700;text-align:center;padding:12px 6px;border-radius:12px;border:1px solid var(--line);background:var(--card2);color:var(--text)}
.otro button{padding:14px 18px;font-size:16px}
.dos{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.alarma{display:none;position:sticky;top:8px;z-index:5;background:var(--bad);color:var(--dark);border-radius:14px;padding:14px 16px;margin-bottom:14px;align-items:center;gap:12px;animation:lat 1s infinite}
.alarma.v{display:flex}.alarma b{flex:1;font-size:16px}
.alarma button{background:var(--dark);color:var(--text);font-size:15px;padding:12px 16px}
@keyframes lat{50%{filter:brightness(1.25)}}
.sonido{display:none;background:#3d2f0c;border:1px solid var(--warn);color:var(--warn);border-radius:12px;padding:12px 14px;margin-bottom:14px;align-items:center;gap:10px}
.sonido.v{display:flex}.sonido span{flex:1;font-size:14px}.sonido button{font-size:14px;padding:10px 14px;background:var(--warn);color:var(--dark)}
.msg{min-height:20px;color:var(--warn);font-size:13px;text-align:center}
</style></head><body><div class="wrap">
<header><div class="logo">UV</div><div><h1>Equipo de desinfección</h1><div class="sub">Control por WiFi · 192.168.4.1</div></div>
<div id="con" class="con">Conectando…</div></header>
<div id="sonido" class="sonido"><span>Toca para activar el sonido de las alarmas en este dispositivo.</span><button id="bSon">Activar sonido</button></div>
<div id="alarma" class="alarma"><b id="alTxt">ALARMA</b><button id="bMute">Silenciar</button></div>
<div id="banner" class="banner"><b id="bt">SIN CONEXIÓN CON EL EQUIPO</b><span id="bs">Conecta este dispositivo a la red WiFi «DESINFECCION-ESP32».</span></div>
<div class="grid">
 <div class="card"><h2>Ciclo de desinfección</h2><div id="cuenta" class="cuenta">--:--</div><div id="csub" class="csub">Sin ciclo activo</div><div class="bar"><i id="bar"></i></div></div>
 <div class="card"><h2>Estado del equipo</h2>
  <div class="fila">Puerta<span id="cPuerta" class="chip">--</span></div>
  <div class="fila">Focos<span id="cFocos" class="chip">--</span></div>
  <div class="fila">Mantenimiento<span id="cMant" class="chip">--</span></div>
  <div class="fila">Temperatura<span id="temp" class="temp">-- °C</span></div>
 </div>
</div>
<div class="card"><h2>Iniciar ciclo</h2>
 <div class="btns"><button class="ac" data-min="10">10 min</button><button class="ac" data-min="15">15 min</button><button class="ac" data-min="20">20 min</button></div>
 <div class="otro"><label for="min">Otra duración (1 a 120 min)</label><input id="min" type="number" inputmode="numeric" min="1" max="120" value="30"><button id="bOtro" class="ac">Iniciar</button></div>
</div>
<div class="card"><h2>Control del ciclo</h2><div class="dos"><button id="bCont" class="okb">▶ Continuar ciclo</button><button id="bStop" class="badb">■ Apagar ciclo</button></div></div>
<div id="msg" class="msg"></div>
</div>
<script>
const $=id=>document.getElementById(id);
let S=null,ultN=null,ok=false,fallos=0,ctx=null,sonidoListo=false,pitandoHasta=0,ultAlarma=0;
const ERR={DOOR:"Cierra la puerta primero.",BUSY:"Ya hay un ciclo en curso.",STATE:"No se puede en este momento.",ARG:"Duración no válida (1 a 120 min).",ALARM:"Hay una alarma activa: espera a que se normalice."};
// hora local del celular (segundos desde 1970): el ESP32 no tiene reloj y la usa para fechar los ciclos
function horaLocal(){const d=new Date();return Math.floor(d.getTime()/1000)-d.getTimezoneOffset()*60}
function mmss(s){s=Math.max(0,s|0);return String(s/60|0).padStart(2,"0")+":"+String(s%60).padStart(2,"0")}
function audio(){if(!ctx){const A=window.AudioContext||window.webkitAudioContext;if(!A)return null;ctx=new A()}if(ctx.state==="suspended")ctx.resume();return ctx}
function tono(f,ms,cuando){const c=audio();if(!c||c.state!=="running")return;const o=c.createOscillator(),g=c.createGain();o.type="square";o.frequency.value=f;
 const t=c.currentTime+(cuando||0)/1000;g.gain.setValueAtTime(0.0001,t);g.gain.exponentialRampToValueAtTime(0.25,t+0.01);g.gain.setValueAtTime(0.25,t+ms/1000-0.02);g.gain.exponentialRampToValueAtTime(0.0001,t+ms/1000);
 o.connect(g);g.connect(c.destination);o.start(t);o.stop(t+ms/1000+0.02)}
function pitidoPuerta(){for(let i=0;i<4;i++)tono(1000,300,i*500);pitandoHasta=Date.now()+2000;if(navigator.vibrate)navigator.vibrate([300,200,300,200,300,200,300])}
function pitidoAlarma(){tono(1400,250,0);tono(1000,250,350);if(navigator.vibrate)navigator.vibrate([250,100,250])}
setInterval(()=>{if(S&&ok&&S.a&&!S.s&&Date.now()>=pitandoHasta)pitidoAlarma()},1000);
function actSonido(){const c=audio();sonidoListo=!!c&&c.state==="running";$("sonido").classList.toggle("v",!sonidoListo)}
$("bSon").onclick=()=>{audio();tono(880,120,0);setTimeout(actSonido,300)};
document.addEventListener("click",()=>{if(!sonidoListo){audio();setTimeout(actSonido,300)}},{passive:true});
function chip(el,txt,bg,fg){el.textContent=txt;el.style.background=bg||"";el.style.color=fg||""}
function banner(c,t,s){$("banner").className="banner "+(c?"b-"+c:"");$("bt").textContent=t;$("bs").textContent=s}
function msg(t){$("msg").textContent=t||""}
function pintar(){
 const v=getComputedStyle(document.documentElement),C=k=>v.getPropertyValue("--"+k);
 const con=$("con");con.className="con "+(ok?"on":"off");con.textContent=ok?"● Conectado":"● Sin enlace · reintentando…";
 const e=ok&&S?S.e:-1,p=ok&&S?S.p:0,act=e>=1&&e<=4;
 if(!ok)banner("","SIN CONEXIÓN CON EL EQUIPO","Conecta este dispositivo a la red WiFi «DESINFECCION-ESP32» y abre 192.168.4.1.");
 else if(e===4)banner("bad",S.a===1?"SOBRECALENTAMIENTO · FOCOS APAGADOS":"FALLA DEL SENSOR · FOCOS APAGADOS","El ciclo está en pausa. Cuando se normalice podrás continuarlo.");
 else if(e===2||(e===0&&p))banner("bad","PUERTA ABIERTA · FOCOS APAGADOS",e===2?"El ciclo está en pausa. Cierra la puerta para poder continuar.":"Cierra la puerta para poder iniciar un ciclo.");
 else if(e===3)banner("warn","PUERTA CERRADA · CICLO EN PAUSA","Los focos siguen apagados. Elige Continuar ciclo o Apagar ciclo.");
 else if(e===1)banner("run","CICLO EN CURSO · FOCOS ENCENDIDOS","No abras la puerta: los focos se apagarán y el ciclo quedará en pausa.");
 else if(S&&S.a)banner("bad",S.a===1?"SOBRECALENTAMIENTO":"FALLA DEL SENSOR DE TEMPERATURA","No se puede iniciar un ciclo hasta que se normalice.");
 else banner("ok","LISTO PARA DESINFECTAR","Puerta cerrada. Elige la duración del ciclo.");
 if(act){const run=e===1;$("cuenta").textContent=mmss(S.r);$("cuenta").style.color=C(run?"ac":"warn");
  $("csub").textContent="Ciclo de "+S.m+" min · "+({1:"en curso",2:"en pausa (puerta abierta)",3:"en pausa (esperando decisión)",4:"en pausa (alarma)"})[e];
  $("bar").style.width=(S.d?Math.min(100,100*(1-S.r/S.d)):0)+"%";$("bar").style.background=C(run?"ac":"warn")}
 else{$("cuenta").textContent=ok?"00:00":"--:--";$("cuenta").style.color="";$("csub").textContent="Sin ciclo activo";$("bar").style.width="0"}
 if(ok){chip($("cPuerta"),p?"ABIERTA":"CERRADA",C(p?"bad":"ok"),C("dark"));
  chip($("cFocos"),e===1?"ENCENDIDOS":"APAGADOS",e===1?C("warn"):"",e===1?C("dark"):"");
  chip($("cMant"),S.mt?"VENCIDO":"AL DÍA",C(S.mt?"bad":"ok"),C("dark"));
  $("temp").textContent=S.a===2?"FALLA":S.t.toFixed(1)+" °C";$("temp").style.color=C(S.a?"bad":"ac")}
 else{["cPuerta","cFocos","cMant"].forEach(i=>chip($(i),"--"));$("temp").textContent="-- °C";$("temp").style.color=""}
 const listo=ok&&e===0&&!p&&!(S&&S.a);
 document.querySelectorAll("[data-min]").forEach(b=>b.disabled=!listo);$("bOtro").disabled=!listo;
 $("bCont").disabled=!(ok&&e===3&&!p);$("bStop").disabled=!(ok&&act);
 const al=ok&&S&&S.a;$("alarma").classList.toggle("v",!!al);
 if(al){$("alTxt").textContent=(S.a===1?"⚠ SOBRECALENTAMIENTO ("+S.t.toFixed(1)+" °C)":"⚠ FALLA DEL SENSOR DE TEMPERATURA")+(S.s?" · silenciada":"");$("bMute").disabled=!!S.s}
}
async function pedir(){
 try{const c=new AbortController(),t=setTimeout(()=>c.abort(),2500);
  const r=await fetch("/api/estado?t="+horaLocal(),{cache:"no-store",signal:c.signal});clearTimeout(t);
  const d=await r.json();
  if(ultN!==null&&d.n>ultN)pitidoPuerta();
  if(d.a&&!ultAlarma)pitandoHasta=0;
  ultN=d.n;ultAlarma=d.a;S=d;ok=true;fallos=0}
 catch(_){if(++fallos>=3){ok=false}}
 pintar();setTimeout(pedir,1000)}
async function orden(c){msg("");
 try{const r=await fetch("/api/cmd",{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded"},body:"c="+encodeURIComponent(c)});
  const d=await r.json();if(!d.ok){const k=(d.r||"").split(",")[1]||"";msg(ERR[k]||("Error: "+(d.r||"sin respuesta")))}}
 catch(_){msg("No se pudo enviar la orden. Revisa la conexión WiFi.")}}
document.querySelectorAll("[data-min]").forEach(b=>b.onclick=()=>orden("START:"+b.dataset.min));
$("bOtro").onclick=()=>{const m=parseInt($("min").value,10);if(!(m>=1&&m<=120)){msg(ERR.ARG);return}orden("START:"+m)};
$("bCont").onclick=()=>orden("CONTINUE");
$("bStop").onclick=()=>{if(confirm("Se apagarán los focos y se cancelará el ciclo actual. ¿Continuar?"))orden("STOP")};
$("bMute").onclick=()=>orden("MUTE");
actSonido();pedir();
</script></body></html>)HTML";
