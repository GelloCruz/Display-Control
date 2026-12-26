"""The browser remote: one self-contained page served by remote_access."""
PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Display Remote">
<meta name="apple-mobile-web-app-status-bar-style" content="black">
<meta name="theme-color" content="#000000">
<link rel="apple-touch-icon" href="/icon.png"><link rel="icon" href="/icon.png">
<title>TanghalDeck Remote</title>
<style>
:root{color-scheme:dark;--bg:#000;--panel:#0d0d0d;--panel2:#1c1c1c;--field:#050505;--line:#303030;--text:#f2f2f2;--muted:#9e9e9e;--accent:#e5b84b;--accentText:#17130a;--danger:#ef7777;--good:#54c79a}
:root.light{color-scheme:light;--bg:#eceded;--panel:#fff;--panel2:#e2e3e5;--field:#fff;--line:#c6c8cc;--text:#1b1d22;--muted:#5a5e66;--accent:#e5b84b;--danger:#a81d1d;--good:#0f6a30}
:root.light #message,:root.light #note{color:#7a5a00}
*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0;background:var(--bg);color:var(--text);font:15px "Segoe UI",system-ui,sans-serif;padding:env(safe-area-inset-top) 0 env(safe-area-inset-bottom)}
input,textarea,select{width:100%;padding:12px;background:var(--field);color:var(--text);border:1px solid var(--line);border-radius:10px;font:inherit;min-height:44px}textarea{resize:vertical}button{min-height:44px;padding:10px 14px;background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:10px;font:600 14px inherit;cursor:pointer;touch-action:manipulation}button:active{transform:translateY(1px)}button.main{background:var(--accent);color:var(--accentText);border-color:var(--accent);font-weight:800}button:disabled{opacity:.4;cursor:not-allowed}.card{background:var(--panel);border:1px solid var(--line);border-radius:16px;margin:10px;padding:14px;box-shadow:0 10px 30px #0002}header{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}h1{font-size:21px;margin:0;letter-spacing:.2px}.muted{color:var(--muted)}.label{font-weight:750;margin:0 0 9px}.brand{display:flex;align-items:center;gap:10px}.brandmark{width:36px;height:36px;border-radius:11px;background:var(--accent);color:#17130a;display:grid;place-items:center;font-weight:900}#message{color:var(--accent);margin:0 14px;min-height:20px;font-size:13px}#login{max-width:440px;margin:10vh auto}.subhead{font-size:12px;color:var(--muted);letter-spacing:1.4px;text-transform:uppercase;font-weight:800}.tabs{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px;margin:10px}.tab{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;padding:10px 4px;min-height:66px;background:var(--panel)}.tab span:first-child{font-size:20px}.tab.active{background:var(--accent);color:var(--accentText);border-color:var(--accent)}.panel{margin:10px}.panelhead{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px}.panelhead h2{font-size:18px;margin:0}.grid2{display:grid;grid-template-columns:1fr 1fr;gap:8px}.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.wide{grid-column:1/-1}.controls{display:grid;grid-template-columns:1fr 1fr;gap:8px}#preview{position:relative;aspect-ratio:16/9;display:flex;align-items:center;justify-content:center;text-align:center;white-space:pre-wrap;overflow:hidden;padding:6%;font-weight:750;font-size:clamp(17px,4.5vw,32px);text-shadow:2px 2px 0 #000;background:#000;color:#fff}#status{font-size:13px;margin:8px 0}#picture{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;background:#000}#list{margin-top:8px;background:var(--field);padding:6px;border-radius:12px;max-height:50vh;overflow:auto}.folder{display:flex;align-items:center;background:var(--panel2);margin-top:5px;border-radius:8px}.folder b{flex:1;padding:12px 9px;cursor:pointer;overflow-wrap:anywhere}.folder button{background:none;border:0}.song{display:flex;justify-content:space-between;gap:8px;background:var(--panel);padding:12px 10px;margin-top:4px;font-weight:700;cursor:pointer;border-radius:8px}.song.on{background:var(--accent);color:#17130a}.inside{margin-left:12px}.slide{margin:6px 4px;padding:11px;background:var(--panel2);border:1px solid var(--line);border-radius:9px;white-space:pre-wrap;cursor:pointer;font-size:14px}.slide.on{border-color:var(--accent)}#actions{position:sticky;bottom:0;display:grid;grid-template-columns:repeat(3,1fr);gap:7px;background:var(--bg);padding:10px 10px calc(10px + env(safe-area-inset-bottom));border-top:1px solid var(--line)}.overlay{position:fixed;inset:0;background:#000b;display:flex;align-items:center;justify-content:center;padding:env(safe-area-inset-top) 8px env(safe-area-inset-bottom)}.overlay>div{background:var(--panel);width:100%;max-width:800px;height:94%;display:flex;flex-direction:column;border:1px solid var(--line);border-radius:16px;overflow:hidden}.bar{display:flex;justify-content:space-between;align-items:center;background:var(--panel2);padding:8px 8px 8px 14px}.bar button{background:none;border:0;font-size:20px;width:48px}.body{flex:1;display:flex;flex-direction:column;padding:10px;min-height:0;gap:7px}.tools{display:grid;grid-template-columns:1fr 1fr;gap:7px;background:var(--panel);padding:8px;border-radius:10px}#lyrics{flex:1;min-height:90px}#note{color:var(--accent);font-size:13px}.foot{display:flex;justify-content:flex-end;gap:8px;background:var(--panel);padding:10px}.result{padding:12px;background:var(--panel2);border:1px solid var(--line);border-radius:10px;margin:7px 0}.result button{margin-top:8px}.bigtime{font-size:clamp(38px,12vw,72px);font-weight:800;text-align:center;letter-spacing:2px;padding:20px 4px}.helper{font-size:12px;color:var(--muted);margin-top:7px}#fields{flex:1;overflow:auto;padding:10px}#fields label{display:block;margin:10px 0 3px}#fields input[type=range]{padding:0;accent-color:var(--accent)}#fields input[type=color]{height:44px;padding:4px}#fields input[type=checkbox]{width:auto;margin-right:8px}#fields h3{margin:18px 0 0;border-bottom:1px solid var(--line);font-size:15px}
.timerscreen{background:#000;border-radius:12px;min-height:200px;display:flex;align-items:center;justify-content:center;overflow:hidden}#timerFace{width:100%;display:block}
.timerbody{display:grid;grid-template-columns:minmax(0,1fr);gap:14px;margin-top:10px;align-items:start}.step{display:flex;gap:4px;margin-top:4px}.step button{padding:0;min-width:34px}.step input{min-width:0;text-align:center;padding:8px 2px}.presets{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0}.presets button{flex:1}
@media(min-width:900px){.timerbody{grid-template-columns:minmax(0,1fr) 420px}}
@media(max-width:520px){#timerPanel .grid3{grid-template-columns:1fr}}
#pptStage{display:grid;grid-template-columns:minmax(0,1fr);grid-template-areas:"cur" "next" "gal"}#pptStage .card{min-width:0}#pptStage .cur{grid-area:cur}#pptStage .next{grid-area:next}#pptStage .gal{grid-area:gal}#pptStage .gal .slides{max-height:60vh;overflow:auto;padding:4px}#pptStage[data-layout=all_slides] .gal .slides{max-height:75vh}
#pptLayoutList label{display:flex;gap:10px;align-items:flex-start;padding:9px 2px}#pptLayoutList input{width:auto;min-height:0;margin-top:3px}
@media(min-width:700px){
#pptStage[data-layout=presenter]{grid-template-columns:minmax(0,1fr) 340px;grid-template-areas:"cur next" "cur gal";grid-template-rows:auto 1fr;align-items:start}
#pptStage[data-layout=current_next]{grid-template-columns:repeat(2,minmax(0,1fr));grid-template-areas:"cur next";align-items:start}
#pptStage[data-layout=vertical]{grid-template-columns:repeat(2,minmax(0,1fr));grid-template-areas:"cur cur" "next gal";align-items:start}
#pptStage[data-layout=current_next] .gal,#pptStage[data-layout=all_slides] .cur,#pptStage[data-layout=all_slides] .next,#pptStage[data-layout=top_grid] .next{display:none}
#pptStage[data-layout=all_slides]{grid-template-areas:"gal"}
#pptStage[data-layout=top_grid]{grid-template-areas:"cur" "gal"}
#pptStage[data-layout=top_grid] .slides{grid-template-columns:repeat(5,minmax(0,1fr))}
}
@media(min-width:900px){#app{max-width:1180px;margin:auto}.tabs{grid-template-columns:repeat(4,160px);justify-content:start}.panel{max-width:100%}#lyricsPanel .lyrics-layout{display:grid;grid-template-columns:minmax(280px,360px) 1fr;gap:12px;align-items:start}#list{max-height:62vh}.controls{grid-template-columns:repeat(4,1fr)}}

.tabs{display:flex;position:sticky;top:0;z-index:5;background:var(--bg);margin:0;padding:8px 10px}.tab{flex:1}@media(min-width:900px){.tab{flex:0 0 160px}}
button.red{color:var(--danger)}button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.overlay{z-index:10}.overlay input,.overlay select{flex:none}
#message{position:fixed;left:50%;bottom:calc(84px + env(safe-area-inset-bottom));transform:translateX(-50%);z-index:30;margin:0;min-height:0;width:max-content;max-width:92vw;background:var(--panel2);color:var(--text);border:1px solid var(--accent);border-radius:10px;padding:10px 14px;pointer-events:none}#message:empty{display:none}
#login{text-align:center;margin:7vh auto;max-width:360px}#login .brand{justify-content:center;text-align:left}
#pin{text-align:center;font-size:30px;letter-spacing:12px;padding-left:24px;margin-top:14px}
#loginNote{color:var(--danger);min-height:22px;margin:8px 0}
#pad{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-bottom:12px}#pad button{font-size:22px;min-height:54px}
.who{display:flex;align-items:center;gap:10px;flex-wrap:wrap;justify-content:flex-end}#link{font-size:12px;color:var(--good)}#link.off{color:var(--danger)}
.denied{display:none!important}
.themeBtn svg,.eye svg{width:20px;height:20px;vertical-align:middle;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.themeBtn .moon,:root.light .themeBtn .sun{display:none}:root.light .themeBtn .moon{display:inline}
.pinwrap{position:relative}.pinwrap:has(input[hidden]){display:none}.pinwrap input{padding-right:52px}.pinwrap #pin{padding-left:60px}.pinwrap #pin+.eye{top:14px}
.eye{position:absolute;right:2px;top:0;bottom:0;background:none;border:0;width:46px;color:var(--muted)}.eye .off{display:none}.eye.on .off{display:inline}
#focusBox{position:fixed;inset:0;z-index:15;background:var(--bg);display:flex;flex-direction:column;gap:10px;padding:calc(10px + env(safe-area-inset-top)) 10px calc(10px + env(safe-area-inset-bottom))}
.focushead{display:flex;justify-content:space-between;align-items:center;gap:10px}
#focusWords{flex:1;min-height:0;overflow:auto;white-space:pre-wrap;text-align:center;font-size:22px;font-weight:750;padding:10px}
#focusNext{flex:2;font-size:36px}#focusPrev{flex:1;font-size:26px}
</style></head><body>
<div id="login" class="card"><div class="brand"><div class="brandmark">T</div><div><h1>TanghalDeck Remote</h1><div class="muted">Enter your 6-digit PIN</div></div></div>
<input id="pin" type="password" inputmode="numeric" pattern="[0-9]*" maxlength="6" autocomplete="off" aria-label="6-digit PIN">
<div id="loginNote" role="alert"></div>
<div id="pad"></div>
<p><label><input id="remember" type="checkbox" style="width:auto;min-height:0"> Keep me signed in on this device</label></p>
<button class="main" id="connect" style="width:100%">Sign in</button><button class="themeBtn" style="width:100%;margin-top:8px"><svg class="sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.5"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M19.1 4.9l-1.8 1.8M6.7 17.3l-1.8 1.8"/></svg><svg class="moon" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/></svg></button></div>
<div id="message" role="status"></div>
<div id="app" hidden>
<header class="card"><div class="brand"><div class="brandmark">T</div><div><h1>TanghalDeck Remote</h1><div class="muted" style="font-size:12px">Presentation control center</div></div></div><div class="who"><label class="muted" style="display:flex;align-items:center;gap:7px;font-size:13px">Output<select id="display" style="width:auto;max-width:180px"></select></label></div>
<div class="who" style="width:100%;justify-content:space-between"><span><b id="who"></b> <span id="link">● Connected</span></span><span><button class="themeBtn"><svg class="sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.5"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M19.1 4.9l-1.8 1.8M6.7 17.3l-1.8 1.8"/></svg><svg class="moon" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/></svg></button> <button id="changePin">Change Password</button> <button id="logout">Sign out</button></span></div></header>
<nav class="tabs" aria-label="Remote sections"><button class="tab active" data-tab="lyrics"><span>♫</span><span>Lyrics</span></button><button class="tab" data-tab="bible"><span>✝</span><span>Bible</span></button><button class="tab" data-tab="timer"><span>◷</span><span>Timer</span></button><button class="tab" data-tab="ppt"><span>▣</span><span>PowerPoint</span></button></nav>
<section id="lyricsPanel" class="panel"><div class="card"><div class="panelhead"><div><div class="subhead">Song library</div><h2>Lyrics control</h2></div><span><button id="trash">Recently deleted</button> <button id="folder">＋ Folder</button></span></div><input id="search" placeholder="Search songs or lyrics"><div id="list"></div></div>
<div class="card"><div class="subhead">On-screen control</div><br><div id="preview"><span id="words">Select a song to preview</span><img id="picture" alt="" hidden></div><div id="status" class="muted">Ready</div><div class="controls"><button id="prev">◀ Previous</button><button class="main" id="next">Next ▶</button><button class="main" id="present">Present song</button><button id="close" class="red">Close lyrics</button><button id="effects" class="wide">Background &amp; Effects</button><button id="focusOpen" class="wide">Focus mode</button></div></div>
<div id="actions"><button id="add">＋ New song</button><button id="edit">Edit</button><button id="remove" class="red">Delete</button></div></section>
<section id="biblePanel" class="panel" hidden><div class="card"><div class="panelhead"><div><div class="subhead">Scripture library</div><h2>Bible control</h2></div></div><div class="grid2"><input id="bibleQuery" placeholder="e.g. John 3:16 or love"><select id="bibleVersion"><option>All versions</option></select></div><button class="main" id="bibleSearch" style="width:100%;margin-top:8px">Search Bible</button><div id="bibleResults" style="margin-top:10px"></div></div><div class="card"><div class="subhead">Now presenting</div><h2 id="bibleLiveRef" style="margin:8px 0">Nothing presented</h2><div id="bibleLiveText" class="result muted" style="white-space:pre-wrap">No Bible passage is on screen.</div><img id="bibleLiveView" class="view" alt="Screen being presented" hidden><div id="bibleLiveInfo" class="muted"></div></div><div class="card"><div class="subhead">Selected passage</div><h2 id="bibleRef" style="margin:8px 0">No passage selected</h2><div id="bibleText" class="result muted">Search and select a verse to preview it here.</div><div class="controls"><button id="biblePrev">◀ Previous</button><button id="bibleNext">Next ▶</button><button class="main" id="biblePresent">Present passage</button><button id="bibleClose">Close Bible</button></div></div></section>
<section id="timerPanel" class="panel" hidden><div class="card"><div class="subhead">Countdown control</div><h2>Timer</h2><div class="timerbody"><div class="timerscreen"><img id="timerFace" alt="Timer preview" hidden><div id="timerDisplay" class="bigtime">00:00</div></div><div>
<div class="grid2"><button class="main" id="timerToggle">Start</button><button id="timerReset">Reset</button></div>
<div class="grid3" style="margin-top:12px"><div class="muted">Hours<div class="step"><button data-step="-1" data-for="timerHours" aria-label="Less hours">−</button><input id="timerHours" type="number" inputmode="numeric" min="0" max="99" value="0"><button data-step="1" data-for="timerHours" aria-label="More hours">＋</button></div></div><div class="muted">Minutes<div class="step"><button data-step="-1" data-for="timerMinutes" aria-label="Less minutes">−</button><input id="timerMinutes" type="number" inputmode="numeric" min="0" max="59" value="0"><button data-step="1" data-for="timerMinutes" aria-label="More minutes">＋</button></div></div><div class="muted">Seconds<div class="step"><button data-step="-1" data-for="timerSeconds" aria-label="Less seconds">−</button><input id="timerSeconds" type="number" inputmode="numeric" min="0" max="59" value="0"><button data-step="1" data-for="timerSeconds" aria-label="More seconds">＋</button></div></div></div>
<div class="presets"><button data-preset="60">1 min</button><button data-preset="300">5 min</button><button data-preset="600">10 min</button><button data-preset="1500">25 min</button><button data-preset="3600">1 hour</button></div>
<div class="grid2"><label class="muted">Timer style<select id="timerStyle"></select></label><label class="muted">Timer color<select id="timerColor"></select></label><label class="muted wide">When time is up<select id="timerOvertime"></select></label><label class="muted wide">Timer background<select id="timerBg"></select></label></div>
<div class="grid2" style="margin-top:8px"><button id="timerUpload">Browse…</button><button id="timerClear">Clear</button></div><input id="timerFile" type="file" accept="image/*,video/*,.mkv,.wmv,.apng" hidden>
<p><label><input id="timerSound" type="checkbox" style="width:auto;min-height:0"> Alarm sound (plays on the main PC)</label></p>
<div class="grid2"><button class="main" id="timerShow">Show timer on output</button><button id="timerHide">Close timer</button></div></div></div></div></section>
<section id="pptPanel" class="panel" hidden><div class="card"><div class="panelhead"><div><div class="subhead">Slide show control</div><h2>PowerPoint</h2></div><button id="pptCustomize">▦ Customize Layout</button></div><div id="pptStatus" class="result muted">No PowerPoint presentation is currently running.</div><div class="grid3"><button id="pptPrev">◀ Previous</button><button class="main" id="pptNext">Next ▶</button><button id="pptEnd">End show</button></div><div class="grid2" style="margin-top:10px"><input id="pptGoTo" type="number" min="1" placeholder="Slide number"><button id="pptGo">Go to slide</button></div><div class="helper">Start a PowerPoint presentation on the main TanghalDeck computer first. This remote can then navigate it.</div></div><div id="pptStage" data-layout="presenter" hidden><div class="card cur"><div class="subhead">Current slide</div><img id="pptCur" class="view" alt="Current slide"></div><div class="card next"><div class="subhead">Next slide</div><img id="pptNextImg" class="view" alt="Next slide"><div id="pptLast" class="muted" hidden>Last slide</div></div><div class="card gal"><div class="subhead">All slides – tap to jump</div><div id="pptGrid" class="slides"></div></div></div></section>
</div>
<div id="pptLayoutBox" class="overlay" hidden style="z-index:20"><div style="height:auto;max-height:94%;max-width:520px">
<div class="bar"><b>Customize Layout</b><button id="pptLayoutX" aria-label="Close">✕</button></div>
<div id="pptLayoutList" style="overflow:auto;padding:12px"></div>
<div class="foot"><button id="pptLayoutCancel">Cancel</button><button class="main" id="pptLayoutApply">Apply layout</button></div></div></div>
<div id="pinBox" class="overlay" hidden style="z-index:25"><div style="height:auto;max-width:360px;padding:18px;gap:10px">
<h2 style="margin:0;text-align:center" id="pinTitle">Choose your own PIN</h2><br>
<input id="curPin" type="password" inputmode="numeric" maxlength="6" autocomplete="off" placeholder="Current PIN" aria-label="Current PIN" hidden>
<input id="newPin" type="password" inputmode="numeric" maxlength="6" autocomplete="off" placeholder="New PIN" aria-label="New PIN">
<input id="newPin2" type="password" inputmode="numeric" maxlength="6" autocomplete="off" placeholder="Type it again" aria-label="Type the new PIN again">
<div id="pinNote" role="alert" style="color:var(--danger)"></div>
<button class="main" id="pinSave">Save my PIN</button><button id="pinKeep">Keep the PIN I was given</button></div></div>
<div id="trashBox" class="overlay" hidden><div>
<div class="bar"><b>Recently deleted</b><button id="trashX" aria-label="Close">✕</button></div>
<div id="trashList" style="overflow:auto;padding:10px"></div></div></div>
<div id="focusBox" hidden>
<div class="focushead"><span id="focusStatus" class="muted"></span><button id="focusX">Exit focus</button></div>
<div id="focusWords"></div>
<button id="focusNext" class="main">Next ▶</button><button id="focusPrev">◀ Previous</button></div>
<div id="editor" class="overlay" hidden><div>
<div class="bar"><b id="heading"></b><button id="x" aria-label="Close">✕</button></div>
<div class="body"><b>Folder</b><select id="where"></select><b>Song title</b><input id="title">
<b>Lyrics</b><div class="tools"><button id="upper">Uppercase Converter</button><button id="lower">Lowercase Converter</button>
<button class="main" id="auto">Auto Space Verse</button><button id="spaces">All Spaces</button></div>
<div id="note"></div><textarea id="lyrics" placeholder="Leave an empty line between slides"></textarea></div>
<div class="foot"><button class="main" id="save">Save Song</button><button id="cancel">Cancel</button></div></div></div>
<div id="look" class="overlay" hidden><div>
<div class="bar"><b id="looktitle"></b><button id="lookx" aria-label="Close">✕</button></div>
<div id="fields"></div><div id="looknote" style="color:#ffd400;padding:0 10px"></div>
<div class="foot" style="flex-wrap:wrap"><button id="applyall" style="width:100%">Apply to all songs</button><button id="usedefault">Use default</button><button id="setdefault">Set as default</button>
<button class="main" id="applysong">Apply to this song</button><button id="lookcancel">Cancel</button></div></div></div>
<script>
const $ = id => document.getElementById(id);
localStorage.removeItem("key"); sessionStorage.removeItem("key");     // the old shared access key
let token = localStorage.getItem("session") || sessionStorage.getItem("session") || "";
let me = {name: "", perms: []};
const can = p => me.perms.includes(p);
let data = {songs: [], folders: [], displays: [], live: {}}, shown = "", connected = false;
let selected = null, expanded = false, page = 0, editing = null, busy = 0, seen = "", queue = Promise.resolve();
const open = new Set();
let current = "";
let sayTimer;
const say = t => {                              // a short notice above the buttons, then it goes away
  $("message").textContent = t; clearTimeout(sayTimer);
  if (t) sayTimer = setTimeout(() => { $("message").textContent = ""; }, 4000);
};
const id = s => JSON.stringify([s.title, s.folder, s.lyrics]);
const pages = s => s.lyrics.trim().split(/\n\s*\n/).map(p => p.trim()).filter(p => p);
const song = () => data.songs.find(s => id(s) === selected);
const live = () => data.live[$("display").value];

async function request(path, options = {}) {
  const sent = token;
  const r = await fetch(path, {...options, headers: {"X-Session": sent}, signal: options.signal || AbortSignal.timeout?.(options.body instanceof File ? 600000 : 20000)});
  if (r.status === 401 && sent && sent === token) signedOut("You were signed out. Enter your PIN again.");
  return r;
}
async function call(path, body) {
  const r = await request(path, body ? {method: "POST", body: JSON.stringify(body)} : {});
  const j = await r.json();
  if (!r.ok) throw Object.assign(new Error(j.error), {status: r.status});
  return j;
}
function accept(j) {
  if (!token) return;
  me = j.me || me;
  const text = JSON.stringify(j);
  if (text !== shown) { shown = text; data = j; applyAccess(); draw(); }
}
const TABS = {lyrics: ["lyrics", "edit"], bible: ["bible"], timer: ["timer"], ppt: ["ppt"]};
let askingPin = false;                           // opened with the Change Password button
function showPinBox() {
  const want = !!(me.offer_pin || askingPin);
  $("pinKeep").textContent = me.offer_pin ? "Keep the PIN I was given" : "Cancel";
  if ($("pinBox").hidden === want) {
    $("pinBox").hidden = !want; hidePins(); $("curPin").value = $("newPin").value = $("newPin2").value = $("pinNote").textContent = "";
    $("curPin").hidden = !!me.offer_pin;          // first sign-in: they have only just typed it
    $("pinTitle").textContent = me.offer_pin ? "Choose your own PIN" : "Change Password";
  }
}
function applyAccess() {                         // the main PC enforces this; here we only hide what is not allowed
  $("who").textContent = me.name;
  showPinBox();
  const hide = (ids, allowed) => ids.forEach(n => $(n).classList.toggle("denied", !allowed));
  hide(["folder", "add", "edit", "remove", "effects", "actions"], can("edit"));
  hide(["present", "close", "focusOpen"], can("lyrics"));
  hide(["trash"], can("edit"));
  if (!can("lyrics")) $("focusBox").hidden = true;
  if (!can("edit")) $("trashBox").hidden = true;
  const tabs = [...document.querySelectorAll(".tab")];
  for (const tab of tabs) tab.classList.toggle("denied", !TABS[tab.dataset.tab].some(can));
  const usable = tabs.filter(t => !t.classList.contains("denied")).map(t => t.dataset.tab);
  setTab(usable.includes(activeTab) ? activeTab : usable[0] || "");
}
function signedOut(why) {
  token = ""; shown = ""; connected = false; askingPin = false; me = {name: "", perms: []};
  localStorage.removeItem("session"); sessionStorage.removeItem("session");
  for (const n of ["app", "editor", "look", "pptLayoutBox", "pinBox", "trashBox", "focusBox"]) $(n).hidden = true;
  $("login").hidden = false; hidePins(); $("pin").value = ""; $("loginNote").textContent = why || ""; say("");
}
function online(ok) {
  $("link").textContent = ok ? "● Connected" : "● Reconnecting…"; $("link").classList.toggle("off", !ok);
}
let loading = false;
async function load() {
  if (loading || !token) return;
  loading = true;
  try {
    accept(await call("/api/library"));
    if (token) { connected = true; $("login").hidden = true; $("app").hidden = false; online(true); }
  } catch (e) {
    if (!connected) $("loginNote").textContent = e.status ? e.message : "Cannot reach the main PC.";
    else if (!e.status) online(false);
  } finally { loading = false; }
}
let signingIn = false, lockTimer;
async function signIn() {
  const pin = $("pin").value;
  if (signingIn || lockTimer) return;
  if (!/^\d{6}$/.test(pin)) { $("loginNote").textContent = "Enter all 6 digits."; return; }
  signingIn = true; $("loginNote").textContent = "";
  try {
    const remember = $("remember").checked;
    const r = await fetch("/api/login", {method: "POST", body: JSON.stringify({pin, remember})});
    const j = await r.json();
    if (r.ok) {
      token = j.token; me = j.me;
      (remember ? localStorage : sessionStorage).setItem("session", token);
      await load();
    } else if (r.status === 429) lockout(j.retry);
    else $("loginNote").textContent = j.error;
  } catch (e) { $("loginNote").textContent = "Cannot reach the main PC."; }
  finally { signingIn = false; $("pin").value = ""; showPin($("pin"), false); }
}
function lockout(seconds) {
  const until = Date.now() + seconds * 1000;
  const tick = () => {
    const left = Math.ceil((until - Date.now()) / 1000);
    if (left <= 0) { clearInterval(lockTimer); lockTimer = 0; $("connect").disabled = false; $("loginNote").textContent = ""; return; }
    $("loginNote").textContent = `Too many wrong PINs. Try again in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}.`;
  };
  $("connect").disabled = true; lockTimer = setInterval(tick, 1000); tick();
}
function typePin(digits) {
  $("pin").value = digits.replace(/\D/g, "").slice(0, 6); $("loginNote").textContent = lockTimer ? $("loginNote").textContent : "";
  if ($("pin").value.length === 6) signIn();
}
function change(body, done) {                  // one at a time and in order, so no tap is lost
  busy++;
  const result = queue.then(() => send(body, done)).finally(() => { busy--; });
  queue = result;
  return result;
}
async function send(body, done) {
  try { accept(await call("/api/change", body)); say(done || ""); return true; }
  catch (e) {
    if (token) say(e.status ? e.message : "Cannot reach the main PC. Your change may not be saved.");
    if (e.status === 409) await load();
    return false;
  }
}
function el(tag, cls, text, click) {
  const n = document.createElement(tag); n.className = cls; n.textContent = text;
  if (click) n.onclick = click; return n;
}
function draw() {
  const choice = $("display").value;
  const screens = JSON.stringify(data.displays);
  if ($("display").dataset.screens !== screens) {
    $("display").dataset.screens = screens; $("display").textContent = "";
    for (const d of data.displays) {
      const o = el("option", "", d.name + (d.here ? " (control window)" : "")); o.value = d.idx; o.disabled = d.here;
      $("display").append(o);
    }
  }
  const usable = data.displays.filter(d => !d.here);
  $("display").value = usable.some(d => String(d.idx) === choice) ? choice : usable.length ? usable[0].idx : "";
  drawList(); drawPreview();
}
function drawList() {
  const q = $("search").value.trim().toLowerCase(), list = $("list");
  list.textContent = "";
  for (const name of [...data.folders, ""]) {
    const songs = data.songs.filter(s => s.folder === name &&
      (s.title + " " + s.lyrics + " " + s.folder).toLowerCase().includes(q));
    if (!songs.length && (q || !name)) continue;
    const isOpen = !name || q || open.has(name);
    if (name) {
      const row = el("div", "folder", "");
      row.append(el("b", "", (isOpen ? "▼  " : "▶  ") + name + "  (" + songs.length + ")", () => {
        if (open.has(name)) { open.delete(name); current = ""; } else { open.add(name); current = name; }
        drawList();
      }), el("button", "", "Rename", async () => {
        const n = (prompt("Folder name", name) || "").trim();
        if (n && n !== name && await change({op: "rename_folder", folder: name, name: n}, "Folder renamed.")) {
          if (open.delete(name)) open.add(n);
          if (current === name) current = n;
          drawList();
        }
      }), el("button", "red", "Delete", () => {
        if (confirm("Delete the folder " + name + "? Its songs are kept."))
          change({op: "delete_folder", folder: name}, "Folder deleted.");
      }));
      if (!can("edit")) row.querySelectorAll("button").forEach(b => b.remove());
      list.append(row);
    } else if (data.folders.length) list.append(el("div", "muted", "Not in a folder"));
    if (!isOpen) continue;
    for (const s of songs) {
      const on = id(s) === selected, inside = name ? " inside" : "";
      const row = el("div", "song" + (on ? " on" : "") + inside, "", () => {
        expanded = !(on && expanded); selected = id(s); if (!on) page = 0; drawList(); drawPreview();
      });
      row.append(el("span", "", s.title), el("span", "", on && expanded ? "▼" : "▶"));
      list.append(row);
      if (on && expanded) pages(s).forEach((text, i) => list.append(
        el("div", "slide" + (i === page ? " on" : "") + inside, text, () => {
          page = i; drawList(); drawPreview();
          if (live() && can("lyrics")) present();          // already on screen: jump to this slide, as on the PC
        })));
    }
  }
  if (!list.children.length) list.append(el("div", "muted", "No saved songs found"));
}
function drawPreview() {
  const now = live();
  if (now && !song()) {
    const onAir = data.songs.find(x => x.title === now.title);
    if (onAir) { selected = id(onAir); page = now.page; drawList(); }
  }
  const s = song(), list = s ? pages(s) : [];
  // while the selected song is on screen, follow the screen
  const state = now ? [$("display").value, now.title, now.page].join("|") : "";
  if (state !== seen) {
    seen = state;
    if (now && s && now.title === s.title && now.text === (list[now.page] || "") && page !== now.page) {
      page = now.page; drawList();
    }
  }
  page = Math.max(0, Math.min(page, list.length - 1));
  const onScreen = now && (!s || now.title === s.title);
  $("words").textContent = onScreen ? now.text : s ? list[page] || "" : "Select a song or add a new song";
  $("status").textContent = now ? "LIVE: " + now.title + " (" + (now.page + 1) + " of " + now.total + ")"
                                : !$("display").value ? "No second screen is available on the main PC."
                                : "Not on screen (the preview shows the words only)";
  if (!now) $("picture").hidden = true;
  $("present").disabled = !s || !$("display").value;
  $("close").disabled = !now;
  $("edit").disabled = $("remove").disabled = !s;
  $("prev").disabled = $("next").disabled = (!now && !s) || (!!now && !can("lyrics"));
}
function present() {
  const s = song();
  if (!s) return;
  instant(pages(s)[page]);
  change({op: "present", old: s, page: page, display: Number($("display").value)}).then(settle);
}
function step(delta) {
  if (live()) {
    const s = song(), list = s && live().title === s.title ? pages(s) : [];
    if (list.length) {
      page = Math.max(0, Math.min(list.length - 1, page + delta)); drawList(); instant(list[page]);
    }
    return change({op: "step", delta: delta, display: Number($("display").value)}).then(settle);
  }
  page += delta; drawPreview(); drawList();
}
function edit(s) {
  editing = s;
  $("heading").textContent = s ? "Edit Song" : "New Song";
  $("where").textContent = "";
  for (const name of ["", ...data.folders]) {
    const o = el("option", "", name || "(No folder)"); o.value = name; $("where").append(o);
  }
  $("where").value = s ? s.folder : current;
  $("title").value = s ? s.title : "";
  $("lyrics").value = s ? s.lyrics : "";
  $("note").textContent = "";
  $("editor").hidden = false;
}
// the same text tools as the PC's song editor
const clean = () => $("lyrics").value.replace(/\r\n?/g, "\n");
$("upper").onclick = () => { $("lyrics").value = clean().toUpperCase(); };
$("lower").onclick = () => { $("lyrics").value = clean().toLowerCase(); };
$("spaces").onclick = () => {
  const lines = clean().split("\n").map(l => l.trim()).filter(l => l);
  if (lines.length) $("lyrics").value = lines.join("\n\n");
  $("note").textContent = lines.length ? "Done! " + lines.length + " lines, one per slide." : "Enter some lyrics first.";
};
$("auto").onclick = () => {
  const heading = /^\s*\[?\s*(?:verse\s*\d*|chorus|pre[- ]?chorus|bridge|intro|outro|tag|refrain|interlude)\s*\]?\s*:?\s*$/i;
  const slides = [];
  for (const block of clean().split(/\n\s*\n/)) {
    const lines = block.split("\n").map(l => l.replace(/[ \t]+/g, " ").trim()).filter(l => l);
    if (!lines.length) continue;
    const head = heading.test(lines[0]) ? lines.shift() : "";
    if (!lines.length) slides.push(head);
    for (let i = 0; i < lines.length; i += 2) {
      const part = lines.slice(i, i + 2);
      if (head && !i) part.unshift(head);
      slides.push(part.join("\n"));
    }
  }
  if (slides.length) $("lyrics").value = slides.join("\n\n");
  $("note").textContent = slides.length ? "Done! " + slides.length + " slides." : "Enter some lyrics first.";
};
$("save").onclick = async () => {
  const s = {title: $("title").value.trim(), lyrics: clean().trim(), folder: $("where").value};
  if (!s.title || !s.lyrics) { $("note").textContent = "Enter a song title and lyrics."; return; }
  const before = [selected, expanded];
  selected = id(s); expanded = true; page = 0;
  if (s.folder) open.add(s.folder);
  if (await change({op: "save_song", old: editing, ...s}, "Saved on the main PC.")) { $("editor").hidden = true; draw(); }
  else { [selected, expanded] = before; $("note").textContent = $("message").textContent; }
};
$("cancel").onclick = $("x").onclick = () => { $("editor").hidden = true; };
$("add").onclick = () => edit(null);
$("edit").onclick = () => { if (song()) edit(song()); };
$("remove").onclick = () => {
  const s = song();
  if (s && confirm("Delete " + s.title + "?")) change({op: "delete_song", old: s}, "Song deleted.");
};
$("folder").onclick = async () => {
  const n = (prompt("Folder name (example: Sunday Service 12/27/2026)") || "").trim();
  if (n && await change({op: "new_folder", name: n}, "Folder created.")) { open.add(n); current = n; drawList(); }
};
$("present").onclick = present;
$("prev").onclick = () => step(-1);
$("next").onclick = () => step(1);
$("close").onclick = () => change({op: "close", display: Number($("display").value)});
function drawTrash() {
  const list = $("trashList"), items = data.deleted || [];
  list.textContent = items.length ? "" : "Nothing here.";
  for (const song of items) {
    const row = el("div", "result", song.title);
    row.append(el("div", "helper", "Deleted by " + song.by + " • " + song.when));
    const back = el("button", "", "Restore", async () => {
      back.disabled = true;
      await change({op: "restore_song", id: song.id}, "Song restored.");
      drawTrash();
    });
    row.append(back); list.append(row);
  }
}
$("trash").onclick = () => { drawTrash(); $("trashBox").hidden = false; };
$("trashX").onclick = () => { $("trashBox").hidden = true; };
function mirrorFocus() {
  $("focusWords").textContent = $("words").textContent;
  $("focusStatus").textContent = $("status").textContent;
}
for (const n of ["words", "status"]) new MutationObserver(mirrorFocus).observe($(n), {childList: true, characterData: true, subtree: true});
$("focusOpen").onclick = () => { mirrorFocus(); $("focusBox").hidden = false; };
$("focusX").onclick = () => { $("focusBox").hidden = true; };
$("focusNext").onclick = () => $("next").click();
$("focusPrev").onclick = () => $("prev").click();
$("display").onchange = drawPreview;
$("search").oninput = drawList;
$("connect").onclick = signIn;
$("pin").oninput = () => typePin($("pin").value);
$("pin").onkeydown = e => { if (e.key === "Enter") signIn(); };
for (const k of ["1", "2", "3", "4", "5", "6", "7", "8", "9", "Clear", "0", "⌫"]) {
  const b = el("button", "", k, () => typePin(k === "Clear" ? "" : k === "⌫" ? $("pin").value.slice(0, -1) : $("pin").value + k));
  b.type = "button"; if (k === "⌫") b.setAttribute("aria-label", "Delete digit"); $("pad").append(b);
}
async function choosePin(body, done) {
  $("pinSave").disabled = $("pinKeep").disabled = true;
  try {
    await call("/api/pin", body);
    me.offer_pin = false; askingPin = false; shown = ""; showPinBox(); say(done);
  } catch (e) { $("pinNote").textContent = e.status ? e.message : "Cannot reach the main PC."; }
  $("pinSave").disabled = $("pinKeep").disabled = false;
}
$("pinSave").onclick = () => {
  const pin = $("newPin").value, current = $("curPin").value, again = !$("curPin").hidden;
  if (again && !/^\d{6}$/.test(current)) $("pinNote").textContent = "Enter your current 6-digit PIN first.";
  else if (!/^\d{6}$/.test(pin)) $("pinNote").textContent = "Enter exactly 6 digits.";
  else if (pin !== $("newPin2").value) $("pinNote").textContent = "The two PINs do not match.";
  else choosePin(again ? {pin, current} : {pin}, "Your PIN was changed.");
};
$("pinKeep").onclick = () => {
  if (me.offer_pin) return choosePin({keep: true}, "PIN kept.");
  askingPin = false; showPinBox();
};
const EYE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-6.5 10-6.5S22 12 22 12s-3.5 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="3"/><path class="off" d="M4 4l16 16"/></svg>';
function showPin(input, show) {
  const eye = input.nextElementSibling;
  input.type = show ? "text" : "password";
  eye.classList.toggle("on", show);
  eye.title = show ? "Hide PIN" : "Show PIN"; eye.setAttribute("aria-label", eye.title);
}
function hidePins() { for (const n of ["pin", "curPin", "newPin", "newPin2"]) showPin($(n), false); }
for (const n of ["pin", "curPin", "newPin", "newPin2"]) {
  const input = $(n), wrap = el("div", "pinwrap"), eye = el("button", "eye", "");
  eye.type = "button"; eye.innerHTML = EYE;
  input.before(wrap); wrap.append(input, eye);
  eye.onclick = () => showPin(input, input.type === "password");
  input.inputMode = "numeric";
  if (n !== "pin") input.addEventListener("input", () => {          // digits only, 6 at most, typed or pasted
    const digits = input.value.replace(/\D/g, "").slice(0, 6);
    if (digits !== input.value) input.value = digits;
  });
}
hidePins();
$("changePin").onclick = () => { askingPin = true; showPinBox(); };
function setLight(light) {                       // remembered on this device only
  document.documentElement.classList.toggle("light", light);
  document.querySelector('meta[name="theme-color"]').content = light ? "#eceded" : "#000000";
  for (const b of document.querySelectorAll(".themeBtn")) { b.title = light ? "Dark mode" : "Light mode"; b.setAttribute("aria-label", b.title); }
  try { localStorage.setItem("theme", light ? "light" : "dark"); } catch (e) {}
}
for (const b of document.querySelectorAll(".themeBtn"))
  b.onclick = () => setLight(!document.documentElement.classList.contains("light"));
let savedTheme; try { savedTheme = localStorage.getItem("theme"); } catch (e) {}
setLight(savedTheme === "light");
$("logout").onclick = async () => {
  try { await call("/api/logout", {bye: true}); } catch (e) {}
  signedOut("Signed out.");
};
function instant(text) {
  holdUntil = Infinity; $("picture").hidden = true; $("words").textContent = text;
}
function settle() { holdUntil = Date.now() + (live() ? live().settle : 0) + 150; }
// while lyrics are live, show the real screen
let fetching = false, holdUntil = 0;
async function picture() {
  if (!connected || !live() || document.hidden || fetching || Date.now() < holdUntil) return;
  fetching = true;
  try {
    const r = await request("/api/frame?display=" + $("display").value);
    if (r.ok && live() && Date.now() >= holdUntil) {
      const old = $("picture").src;
      $("picture").src = URL.createObjectURL(await r.blob()); $("picture").hidden = false;
      if (old.startsWith("blob:")) URL.revokeObjectURL(old);
    }
  } catch (e) {} finally { fetching = false; }
}
setInterval(picture, 500);

// ---- Background & Effects ----
let look = null, lookSong = null;
function add(label, input) { $("fields").append(el("label", "", label), input); return input; }
function choice(name, label, values, names) {
  const s = el("select", "", "");
  values.forEach((v, i) => { const o = el("option", "", names ? names[i] : v); o.value = v; s.append(o); });
  s.value = look.values[name]; s.id = "f_" + name;
  return add(label, s);
}
function box(name, label, type, low, high) {
  const i = el("input", "", ""); i.type = type; i.id = "f_" + name;
  if (low !== undefined) { i.min = low; i.max = high; }
  i.value = look.values[name];
  return add(label, i);
}
function slider(name, label, low, high) {
  const i = box(name, label, "range", low, high), tag = i.previousSibling;
  i.oninput = () => { tag.textContent = label + ": " + i.value; }; i.oninput();
}
function fillEffects() {
  const s = $("f_effect"), mode = $("f_mode").value, q = $("effectsearch").value.trim().toLowerCase();
  const wanted = s.value || look.values.effect;
  s.textContent = "";
  for (const name of look.options.effects[mode]) if (name.toLowerCase().includes(q)) {
    const o = el("option", "", name); o.value = name; s.append(o);
  }
  s.value = wanted;
  if (s.selectedIndex < 0) s.value = look.options.effects[mode].includes(wanted) ? wanted : look.options.mode_defaults[mode];
  if (s.selectedIndex < 0) s.selectedIndex = 0;
}
function fileChoice(key, label, accept) {
  const o = look.options[key], s = el("select", "", ""); s.id = "f_" + key;
  const item = (v, t) => { const n = el("option", "", t); n.value = v; s.append(n); };
  item("", "(None)");
  if (o.current) item("keep", "Current: " + o.current);
  o.uploaded.forEach(n => item(n, n));
  s.value = look.values[key]; add(label, s);
  const pick = el("input", "", ""); pick.type = "file"; pick.accept = accept;
  pick.onchange = async () => {
    const file = pick.files[0]; if (!file) return;
    $("looknote").textContent = "Uploading " + file.name + "…"; $("applysong").disabled = $("setdefault").disabled = $("applyall").disabled = true;
    try {
      const r = await request("/api/upload?kind=" + key + "&name=" + encodeURIComponent(file.name), {method: "POST", body: file});
      const j = await r.json();
      if (!r.ok) throw new Error(j.error);
      item(j.name, j.name); s.value = j.name; $("looknote").textContent = "Uploaded. Now tap Apply or Set as default.";
    } catch (e) { $("looknote").textContent = "Upload failed: " + e.message; }
    $("applysong").disabled = $("setdefault").disabled = $("applyall").disabled = false;
  };
  $("fields").append(pick);
}
const ADJUST = [["brightness", "Brightness", 100, 0, 200], ["contrast", "Contrast", 100, 0, 200],
  ["saturation", "Saturation", 100, 0, 200], ["softness", "Softness / Blur", 0, 0, 100],
  ["effect_opacity", "Background opacity", 100, 0, 100], ["motion_speed", "Motion speed", 100, 25, 200]];
function buildForm() {
  $("fields").textContent = "";
  const v = look.values;
  choice("mode", "Presentation style", ["Praise", "Worship"], ["Praise – energetic", "Worship – atmospheric"]).onchange = fillEffects;
  box("background", "Background color", "color");
  const search = el("input", "", ""); search.id = "effectsearch"; search.oninput = fillEffects;
  add("Search effects (fire, gold, ocean…)", search);
  const effect = el("select", "", ""); effect.id = "f_effect"; add("Moving background effect", effect); fillEffects();
  effect.onchange = () => { $("f_bg_media").value = $("f_image").value = ""; };
  fileChoice("bg_media", "Or your own video / GIF (replaces the effect)", "video/*,image/gif,image/webp,.mkv,.wmv");
  fileChoice("image", "Custom background image", "image/*");
  box("text_color", "Lyrics text color", "color"); box("title_color", "Song title color", "color");
  box("font_size", "Font size (18 to 120)", "number", 18, 120);
  choice("font", "Font family", look.options.fonts.includes(v.font) ? look.options.fonts : [v.font, ...look.options.fonts]);
  $("fields").append(el("h3", "", "Background Visual Adjustments"));
  ADJUST.forEach(([n, l, , low, high]) => slider(n, l, low, high));
  $("fields").append(el("button", "", "Default Settings", () => ADJUST.forEach(([n, , d]) => {
    $("f_" + n).value = d; $("f_" + n).oninput(); })));
  $("fields").append(el("h3", "", "Lyrics Animation & Timing"));
  choice("lyrics_in_effect", "Entrance (In) effect", look.options.in_effects);
  choice("lyrics_out_effect", "Exit (Out) effect", look.options.out_effects);
  choice("lyrics_direction", "Movement direction", ["None", "Left", "Right", "Top", "Bottom"]);
  box("lyrics_in_duration", "Entrance duration (ms)", "number", 80, 10000);
  box("lyrics_out_duration", "Exit duration (ms)", "number", 80, 10000);
  box("lyrics_in_delay", "Delay before entrance (ms)", "number", 0, 10000);
  box("lyrics_out_delay", "Delay before exit (ms)", "number", 0, 10000);
  const auto = el("input", "", ""); auto.type = "checkbox"; auto.id = "f_auto_transition"; auto.checked = v.auto_transition;
  const line = el("label", "", "Auto Transition"); line.prepend(auto); $("fields").append(line);
  $("fields").append(el("button", "", "Default animation", () => {
    for (const [n, d] of [["lyrics_in_effect", "Fade In"], ["lyrics_out_effect", "Fade Out"], ["lyrics_direction", "Left"],
      ["lyrics_in_duration", 650], ["lyrics_out_duration", 350], ["lyrics_in_delay", 0], ["lyrics_out_delay", 0]]) $("f_" + n).value = d;
    auto.checked = false;
  }));
}
$("effects").onclick = async () => {
  lookSong = song() || (live() && data.songs.find(s => s.title === live().title)) || null; say("Loading settings…");
  try { look = await call("/api/change", {op: "style_info", old: lookSong}); }
  catch (e) { say(e.status ? e.message : "Cannot reach the main PC."); return; }
  say("");
  $("looktitle").textContent = lookSong ? "Background for: " + lookSong.title : "Default Background & Effects";
  $("looknote").textContent = "";
  $("applysong").hidden = $("usedefault").hidden = !lookSong;
  $("setdefault").textContent = lookSong ? "Set as default" : "Apply background & effects";
  buildForm(); $("look").hidden = false; $("fields").scrollTop = 0;
};
async function applyLook(target) {
  const values = {auto_transition: $("f_auto_transition").checked};
  for (const name of Object.keys(look.values))
    if (name !== "auto_transition") values[name] = $("f_" + name).value;
  if (await change({op: "style", old: lookSong, target: target, values: values}, "Settings saved on the main PC.")) $("look").hidden = true;
  else $("looknote").textContent = $("message").textContent;
}
$("applysong").onclick = () => applyLook("song");
$("applyall").onclick = () => {
  if (confirm("Use this background and these effects for ALL songs? Songs lose their own backgrounds.")) applyLook("all");
};
$("setdefault").onclick = () => applyLook("default");
$("usedefault").onclick = () => applyLook("clear");
$("lookx").onclick = $("lookcancel").onclick = () => { $("look").hidden = true; };

// ---- Remote workspace navigation ----
let activeTab = sessionStorage.getItem("tab") || "lyrics", biblePicked = null, remoteState = {};
function setTab(name) {
  activeTab = name;
  for (const tab of document.querySelectorAll(".tab")) tab.classList.toggle("active", tab.dataset.tab === name);
  for (const section of ["lyrics", "bible", "timer", "ppt"]) $(section + "Panel").hidden = section !== name;
  if (name) sessionStorage.setItem("tab", name);
}
document.querySelectorAll(".tab").forEach(tab => tab.onclick = () => setTab(tab.dataset.tab));
let stateRequest = null;
function refreshRemoteState() {                  // callers share the request already on its way
  return stateRequest || (stateRequest = readState().finally(() => { stateRequest = null; }));
}
async function readState() {
  if (!connected || document.hidden) return;
  try {
    remoteState = await call("/api/state");
    const t = remoteState.timer || {};
    drawTimer(t);
    const p = remoteState.ppt;
    $("pptStatus").textContent = p ? `${p.name || "PowerPoint"} · Slide ${p.slide} of ${p.count}` : "No PowerPoint presentation is currently running.";
    $("pptPrev").disabled = $("pptNext").disabled = $("pptEnd").disabled = !p;
    $("pptGo").disabled = !p;
    drawBibleLive();
    drawPptLayout();
  } catch (e) { /* library polling displays connection errors */ }
}
// The screen that has a Bible passage: the chosen output if it has one, else whichever does.
function bibleScreen() {
  const live = remoteState.bible || {}, chosen = $("display").value;
  return live[chosen] ? chosen : Object.keys(live)[0] || chosen;
}
function drawBibleLive() {
  const idx = bibleScreen(), v = (remoteState.bible || {})[idx];
  const screen = (remoteState.screens || []).find(s => String(s.idx) === idx);
  $("bibleLiveRef").textContent = v ? v.reference : "Nothing presented";
  $("bibleLiveText").textContent = v ? v.text : "No Bible passage is on screen.";
  $("bibleLiveInfo").textContent = v ? `${screen ? screen.name : "Screen " + idx} · ${v.index + 1} of ${v.total}` : "";
  $("biblePrev").disabled = $("bibleNext").disabled = $("bibleClose").disabled = !v;
}
$("display").addEventListener("change", drawBibleLive);

const pptLayouts = [
  ["presenter", "Presenter View — Current slide left, Next slide and All Slides right"],
  ["current_next", "Current + Next — Two large side-by-side previews"],
  ["all_slides", "Slide Overview — All Slides gallery fills the workspace"],
  ["vertical", "Vertical Presenter — Current slide above Next and All Slides"],
  ["top_grid", "Main + Slide Cards — Main slide on top, card grid below (5 per row)"]];
// Kept on this device; until one is chosen it follows the layout set on the main PC.
function pptLayout() {
  const known = name => pptLayouts.some(l => l[0] === name);
  const mine = localStorage.getItem("pptLayout");
  return known(mine) ? mine : known(remoteState.ppt_layout) ? remoteState.ppt_layout : "presenter";
}
function drawPptLayout() {
  $("pptStage").dataset.layout = pptLayout();
  $("pptStage").hidden = !remoteState.ppt;
}
$("pptCustomize").onclick = () => {
  $("pptLayoutList").textContent = "";
  for (const [value, text] of pptLayouts) {
    const label = el("label", "", ""), radio = document.createElement("input");
    radio.type = "radio"; radio.name = "pptLayout"; radio.value = value; radio.checked = value === pptLayout();
    label.append(radio, el("span", "", text)); $("pptLayoutList").append(label);
  }
  $("pptLayoutBox").hidden = false;
};
$("pptLayoutX").onclick = $("pptLayoutCancel").onclick = () => { $("pptLayoutBox").hidden = true; };
$("pptLayoutApply").onclick = () => {
  const picked = document.querySelector('input[name="pptLayout"]:checked');
  if (picked) localStorage.setItem("pptLayout", picked.value);
  $("pptLayoutBox").hidden = true; drawPptLayout();
};
async function remoteAction(body, success) {
  try { await change(body, success); await refreshRemoteState(); }
  catch (e) { say(e.message || "Remote command failed."); }
}
$("bibleSearch").onclick = async () => {
  const q = $("bibleQuery").value.trim(); if (!q) { say("Enter a Bible reference or search term."); return; }
  $("bibleResults").textContent = "Searching…";
  try {
    const found = await call("/api/change", {op:"bible_search", query:q, version:$ ("bibleVersion").value});
    const versions = $("bibleVersion"), selectedVersion = versions.value;
    versions.textContent = ""; found.versions.forEach(v => { const o=el("option","",v);o.value=v;versions.append(o); });
    versions.value = found.versions.includes(selectedVersion) ? selectedVersion : "All versions";
    const host = $("bibleResults"); host.textContent = "";
    if (!found.results.length) { host.textContent = "No verses found. Try a reference such as John 3:16."; return; }
    found.results.forEach((r) => {
      const card=el("div","result",""); const title=el("b","",`${r.reference} · ${r.version}`);
      const verse=el("div","",r.text); const pick=el("button","","Select verse");
      pick.onclick=()=>{biblePicked=r;$("bibleRef").textContent=`${r.reference} (${r.version})`;$ ("bibleText").textContent=r.text;document.querySelectorAll("#bibleResults .result").forEach(x=>x.style.borderColor="var(--line)");card.style.borderColor="var(--accent)";};
      card.append(title,verse,pick);host.append(card);
    });
    say(`${found.results.length} verse(s) found.`);
  } catch(e) { $("bibleResults").textContent=e.message; }
};
$("bibleQuery").onkeydown=e=>{if(e.key==="Enter")$("bibleSearch").click();};
$("biblePresent").onclick=()=>{if(!biblePicked){say("Select a Bible verse first.");return;}remoteAction({op:"bible",action:"present",display:Number($("display").value),version:biblePicked.version,reference:biblePicked.reference,text:biblePicked.text},"Bible passage presented.");};
$("biblePrev").onclick=()=>remoteAction({op:"bible",action:"previous",display:Number(bibleScreen())},"Previous Bible slide.");
$("bibleNext").onclick=()=>remoteAction({op:"bible",action:"next",display:Number(bibleScreen())},"Next Bible slide.");
$("bibleClose").onclick=()=>remoteAction({op:"bible",action:"close",display:Number(bibleScreen())},"Bible display closed.");
const timerIds = ["timerHours", "timerMinutes", "timerSeconds"];
let timerTotal = null, timerFiles = "";
function fillSelect(node, names, chosen) {
  if (document.activeElement === node) return;
  if (node.dataset.names !== JSON.stringify(names)) {
    node.dataset.names = JSON.stringify(names); node.textContent = "";
    for (const name of names) { const o = el("option", "", name || "No background selected"); o.value = name; node.append(o); }
  }
  node.value = chosen;
}
function drawTimer(t) {
  $("timerDisplay").textContent = t.text || "00:00";
  $("timerToggle").textContent = t.button || "Start";
  if (!t.styles) return;
  if (t.total !== timerTotal && !busy && !timerIds.includes(document.activeElement.id)) {
    timerTotal = t.total;
    [Math.floor(t.total / 3600), Math.floor(t.total % 3600 / 60), t.total % 60].forEach((n, i) => $(timerIds[i]).value = n);
  }
  fillSelect($("timerStyle"), t.styles, t.style);
  fillSelect($("timerColor"), t.colors, t.color);
  fillSelect($("timerOvertime"), t.effects, t.overtime);
  const files = ["", ...new Set([...(t.background ? [t.background] : []), ...t.files])];
  fillSelect($("timerBg"), files, t.background);
  $("timerSound").checked = t.sound;
}
const timerAct = (body, done) => remoteAction({op: "timer", ...body}, done);
const timerLook = (name, value) => timerAct({action: "look", key: name, value}, "Timer updated.");
function sendTime() {
  const [h, m, s] = timerIds.map((n, i) => Math.max(0, Math.min(i ? 59 : 99, parseInt($(n).value, 10) || 0)));
  if (h * 3600 + m * 60 + s > 0) timerAct({action: "set", seconds: h * 3600 + m * 60 + s}, "Timer set.");
}
timerIds.forEach(n => $(n).onchange = sendTime);
document.querySelectorAll("[data-step]").forEach(b => b.onclick = () => {
  const input = $(b.dataset.for), top = Number(input.max);
  input.value = ((parseInt(input.value, 10) || 0) + Number(b.dataset.step) + top + 1) % (top + 1);
  sendTime();
});
document.querySelectorAll("[data-preset]").forEach(b => b.onclick = () => timerAct({action: "set", seconds: Number(b.dataset.preset)}, "Timer set."));
$("timerToggle").onclick = () => timerAct({action: "toggle"}, "Timer updated.");
$("timerReset").onclick = () => timerAct({action: "reset"}, "Timer reset.");
$("timerStyle").onchange = e => timerLook("timer_style", e.target.value);
$("timerColor").onchange = e => timerLook("timer_color", e.target.value);
$("timerOvertime").onchange = e => timerLook("timer_overtime", e.target.value);
$("timerBg").onchange = e => timerLook("timer_bg_media", e.target.value);
$("timerClear").onclick = () => timerLook("timer_bg_media", "");
$("timerSound").onchange = e => timerLook("sound", e.target.checked);
$("timerUpload").onclick = () => $("timerFile").click();
$("timerFile").onchange = async () => {
  const file = $("timerFile").files[0]; if (!file) return;
  say("Uploading " + file.name + "…");
  try {
    const r = await request("/api/upload?kind=timer_bg&name=" + encodeURIComponent(file.name), {method: "POST", body: file});
    const j = await r.json();
    if (!r.ok) throw new Error(j.error);
    await timerLook("timer_bg_media", j.name);
  } catch (e) { say("Upload failed: " + e.message); }
  $("timerFile").value = "";
};
$("timerShow").onclick = () => remoteAction({op: "screen", action: "timer", display: Number($("display").value)}, "Timer shown on output.");
$("timerHide").onclick = () => {
  const on = (remoteState.screens || []).find(s => String(s.idx) === $("display").value);
  if (!on || on.showing !== "Timer") { say("The timer is not showing on the selected output."); return; }
  remoteAction({op: "screen", action: "close", display: on.idx}, "Timer closed.");
};
// while the Timer tab is open: digits and picture twice a second
async function timerTick() {
  if (connected && !document.hidden && !$("timerPanel").hidden) {
    try {
      const r = await request("/api/timer_face");
      $("timerFace").hidden = !r.ok; $("timerDisplay").hidden = r.ok;
      if (r.ok) {
        const old = $("timerFace").src;
        $("timerFace").src = URL.createObjectURL(await r.blob());
        if (old.startsWith("blob:")) URL.revokeObjectURL(old);
      }
    } catch (e) {}
  }
  setTimeout(timerTick, 500);
}
timerTick();
$("pptPrev").onclick=()=>remoteAction({op:"ppt",action:"previous"},"Previous slide.");
$("pptNext").onclick=()=>remoteAction({op:"ppt",action:"next"},"Next slide.");
$("pptEnd").onclick=()=>remoteAction({op:"ppt",action:"end"},"PowerPoint show ended.");
$("pptGo").onclick = () => {
  const n = Number($("pptGoTo").value), count = remoteState.ppt ? remoteState.ppt.count : 0;
  if (!Number.isInteger(n) || n < 1 || n > count) { say(`Enter a slide number from 1 to ${count}.`); return; }
  remoteAction({op:"ppt",action:"goto",slide:n}, "Slide " + n);
  $("pptGoTo").value = "";
};
$("pptGoTo").onkeydown = e => { if (e.key === "Enter") $("pptGo").click(); };
// clickers and keyboards: arrows, Page Up/Down and Space move lyrics or slides
document.addEventListener("keydown", e => {
  const delta = ["ArrowRight", "PageDown", " "].includes(e.key) ? 1 : ["ArrowLeft", "PageUp"].includes(e.key) ? -1 : 0;
  if (!delta || e.repeat || !connected || e.ctrlKey || e.metaKey || e.altKey || e.target.closest("input,textarea,select,button")
      || !$("editor").hidden || !$("pinBox").hidden || !$("look").hidden || !$("pptLayoutBox").hidden) return;
  const button = activeTab === "lyrics" ? $(delta > 0 ? "next" : "prev") : activeTab === "ppt" ? $(delta > 0 ? "pptNext" : "pptPrev") : null;
  if (button && !button.disabled) { e.preventDefault(); button.click(); }
});
setInterval(refreshRemoteState, 1000);

setInterval(() => { if (connected && !busy && !document.hidden) load(); }, 3000);   // follow the main PC
setInterval(() => {                          // tell the main PC this page is still open, even while editing
  if (connected && !document.hidden) call("/api/ping").catch(() => {});
}, 10000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && connected) { load(); refreshRemoteState(); } });
</script>
<script>
(() => {
  const css = document.createElement("style");
  css.textContent = ".view{width:100%;margin-top:8px;border-radius:8px;background:#000}.slides{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:8px;margin-top:8px}.slides button{padding:4px;min-width:0}.slides img{width:100%;display:block}.slides .on{outline:3px solid #ffd400}";
  document.head.append(css);
  const views = [];
  for (const [panel, label] of [["lyrics", "screen"]]) {
    const card = document.createElement("div"), button = document.createElement("button"),
          img = document.createElement("img"), note = document.createElement("div");
    card.className = "card"; button.textContent = "View " + label; img.className = "view"; img.hidden = true; note.className = "muted";
    card.append(button, img, note); $("effects").closest(".card").after(card);
    const v = {panel, img, note, on: false}; views.push(v);
    button.onclick = () => { v.on = !v.on; button.textContent = (v.on ? "Hide " : "View ") + label; if (!v.on) { img.hidden = true; note.textContent = ""; } };
  }
  const grid = $("pptGrid");
  let big = "";                 // which current/next pictures are already loaded
  const get = url => request(url);
  async function show(img, url) {
    const r = await get(url);
    if (!r.ok) return false;
    const old = img.src; img.src = URL.createObjectURL(await r.blob()); img.hidden = false;
    if (old) URL.revokeObjectURL(old);
    return true;
  }
  let deck = "";
  async function slides() {
    const ppt = remoteState.ppt;
    const id = ppt ? ppt.name + ppt.count : "";
    if (id !== deck) {
      deck = id; grid.textContent = "";
      for (let n = 1; ppt && n <= ppt.count; n++) {
        const b = document.createElement("button"), img = document.createElement("img");
        img.alt = "Slide " + n; b.append(img, String(n));
        b.onclick = () => remoteAction({op: "ppt", action: "goto", slide: n}, "Slide " + n);
        grid.append(b);
      }
    }
    if (!ppt) { big = ""; return; }
    const want = id + "|" + ppt.slide, last = ppt.slide >= ppt.count;
    if (want !== big) {
      if (last) $("pptNextImg").hidden = true;
      $("pptLast").hidden = !last;
      const cur = await show($("pptCur"), "/api/slide?big=1&n=" + ppt.slide);
      const next = last || await show($("pptNextImg"), "/api/slide?big=1&n=" + (ppt.slide + 1));
      if (cur && next) big = want;
      else {                                // sharp pictures not ready: show the small ones meanwhile
        if (!cur) await show($("pptCur"), "/api/slide?n=" + ppt.slide);
        if (!next) await show($("pptNextImg"), "/api/slide?n=" + (ppt.slide + 1));
      }
    }
    let loaded = 0;
    for (const [i, b] of [...grid.children].entries()) {
      b.classList.toggle("on", i + 1 === ppt.slide);
      const img = b.firstChild;
      if (!img.getAttribute("src") && loaded < 4) { loaded++; await show(img, "/api/slide?n=" + (i + 1)); }
    }
  }
  async function tick() {
    try {
      if (connected && !document.hidden) {
        for (const v of views) if (v.on && !$(v.panel + "Panel").hidden) {
          const ok = await show(v.img, "/api/frame?any=1&display=" + $("display").value);
          v.note.textContent = ok ? "" : "Nothing is being presented on the selected screen.";
          if (!ok) v.img.hidden = true;
        }
        if (!$("biblePanel").hidden) {
          const on = !!(remoteState.bible || {})[bibleScreen()];
          if (!on || !await show($("bibleLiveView"), "/api/frame?any=1&display=" + bibleScreen()))
            $("bibleLiveView").hidden = true;
        }
        if (!$("pptPanel").hidden) await slides();
      }
    } catch (e) {}
    setTimeout(tick, 1000);
  }
  tick();
})();
if (token) load();
</script></body></html>
"""
