# How it works

Deep mode: what the site's JavaScript is made of and what its start page did while we watched.

## Its JavaScript

Analysed 32 script(s) from https://polsia.com/login: 31 module(s), 71 endpoint(s), 0 route(s), bundled with tsc/vite.

Evidence ev_6c76065ae603e53dde699dc3700f228c0aed9b9a20dc25f12a9a5cacacd252b6.

```json
{
  "api_operations": [],
  "app_kind": "unknown",
  "bundlers": [
    "tsc",
    "vite"
  ],
  "edges": [
    {
      "from": "event:polsia.com/assets/CartesianChart-DogZvdm9.js#c.prototype:ce",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/CartesianChart-DogZvdm9.js#c.prototype.once@31"
    },
    {
      "from": "event:polsia.com/assets/CartesianChart-DogZvdm9.js#document:keydown",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/CartesianChart-DogZvdm9.js#t@1"
    },
    {
      "from": "event:polsia.com/assets/CartesianChart-DogZvdm9.js#e:abort",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/CartesianChart-DogZvdm9.js#t@1"
    },
    {
      "from": "event:polsia.com/assets/CartesianChart-DogZvdm9.js#e:change",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/CartesianChart-DogZvdm9.js#n@1"
    },
    {
      "from": "event:polsia.com/assets/CartesianChart-DogZvdm9.js#n:abort",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/CartesianChart-DogZvdm9.js#p@1"
    },
    {
      "from": "event:polsia.com/assets/CartesianChart-DogZvdm9.js#rw:recharts.syncEvent.brush",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/CartesianChart-DogZvdm9.js#r@1"
    },
    {
      "from": "event:polsia.com/assets/CartesianChart-DogZvdm9.js#rw:recharts.syncEvent.tooltip",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/CartesianChart-DogZvdm9.js#o@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#a.translator:*",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#a.translator.on(*)@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#document:visibilitychange",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#e@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#e:abort",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#s@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#e:initialized",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#n@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#i:abort",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#n@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#n.backendConnector:*",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#n.backendConnector.on(*)@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#this.translator:*",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#this.translator.on(*)@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#window:error",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#i@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#window:focus",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#e@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#window:load",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#a@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#window:offline",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#n@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#window:online",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#t@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#window:polsia-language-changed",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#e@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#window:unhandledrejection",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#i@1"
    },
    {
      "from": "event:polsia.com/assets/_client-BpPLv73l.js#window:visibilitychange",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/_client-BpPLv73l.js#t@1"
    },
    {
      "from": "event:polsia.com/assets/announcements-BasTJ2mY.js#window:focus",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/announcements-BasTJ2mY.js#t@1"
    },
    {
      "from": "event:polsia.com/assets/chunk-OE4NN4TA-w-fOrcZJ.js#r.window:popstate",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/chunk-OE4NN4TA-w-fOrcZJ.js#g@1"
    },
    {
      "from": "event:polsia.com/assets/consent-E6eETQdt.js#s:message",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/consent-E6eETQdt.js#o@1"
    },
    {
      "from": "event:polsia.com/assets/consent-E6eETQdt.js#window:focus",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/consent-E6eETQdt.js#o@1"
    },
    {
      "from": "event:polsia.com/assets/consent-E6eETQdt.js#window:polsia:consent-change",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/consent-E6eETQdt.js#i@1"
    },
    {
      "from": "event:polsia.com/assets/consent-E6eETQdt.js#window:polsia:consent-change",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/consent-E6eETQdt.js#n@1"
    },
    {
      "from": "event:polsia.com/assets/consent-E6eETQdt.js#window:polsia:consent-choice",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/consent-E6eETQdt.js#t@1"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#Dm.document:visibilitychange",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#Dm.document.addEventListener(visibilitychange)@11"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#Lm.document:click",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#Lm.document:keypress",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#Lm:popstate",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#Lm.addEventListener(popstate)@11"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#a:touchcancel",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#f@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#a:touchend",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#d@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#a:touchmove",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#u@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#a:touchstart",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#l@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#c:change",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#u@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#c:error",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#c.addEventListener(error)@10"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#c:error",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#c:load",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#c.addEventListener(load)@10"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#c:load",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e@10"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:click",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:keydown",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e@10"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:keydown",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#i@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:keydown",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#n@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:keydown",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#s@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:mousemove",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:mouseup",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#a@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:pointerdown",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e@10"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:pointerdown",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#n@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:pointerdown",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:pointerdown",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#s@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:pointerleave",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:pointermove",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e@10"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:visibilitychange",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#a@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:visibilitychange",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#d@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:visibilitychange",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e@10"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:visibilitychange",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#n@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:visibilitychange",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:visibilitychange",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#u@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#document:visibilitychange",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#y@9"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:applyFrameMetadata",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e.on(applyFrameMetadata)@11"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:beforeEnvelope",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e.on(beforeEnvelope)@11"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:blur",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:change",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#n@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:click",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#Kt@9"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:dragenter",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:dragleave",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#n@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:dragover",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:drop",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:flush",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e.on(flush)@11"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:message",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#c@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:preprocessEvent",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e.on(preprocessEvent)@11"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:spanStart",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e.on(spanStart)@11"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:transitioncancel",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#e:transitionend",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#i:change",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#s@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#i:error",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#i:load",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#i:message",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#i.onmessage@16"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#k.port1:message",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#D@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#n:DOMContentLoaded",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#n:abort",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#s@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#n:change",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#a@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#n:error",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#n.onerror@11"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#n:load",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#n.onload@11"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#n:resize",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#i@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#n:scroll",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#i@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#navigation:navigate",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e@10"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#navigation:navigateerror",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#navigation:navigatesuccess",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#o().useRef().current:scroll",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#n@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#o:error",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#o:load",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e@10"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#o:loadingdone",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#n@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#r:dataavailable",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r.ondataavailable@102"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#r:error",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r.addEventListener(error)@56"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#r:error",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r.onerror@16"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#r:load",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r.addEventListener(load)@56"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#r:load",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r.onload@16"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#r:message",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r.onmessage@16"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#r:resize",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#o@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#r:scroll",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#o@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#r:stop",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r.onstop@102"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#s:error",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#s:load",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#e@10"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#s:load",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#s.onload@150"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#t:abort",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#i@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#t:abort",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#t.addEventListener(abort)@16"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#t:change",
      "kind": "handled-by",
      "to": "fn:polsia.com/assets/index-BlGUDzBI.js#r@2"
    },
    {
      "from": "event:polsia.com/assets/index-BlGUDzBI.js#t:click",
      "kind":
```

## Ten seconds of it

Watched https://polsia.com/login for 10000ms: 0 request outline(s), 1 console entr(y/ies).

Evidence ev_c3e2c2c6b55718edd7d8ae7e0560b5cb6aa021d27634c452b51385d3c20920e4.

```json
{
  "accessibility": null,
  "console": {
    "count": 1,
    "entries": [
      {
        "level": "warning",
        "source": "javascript"
      }
    ],
    "has_text": false
  },
  "dom": {
    "attribute_names": [
      "alt",
      "aria-hidden",
      "aria-label",
      "as",
      "autocomplete",
      "charset",
      "class",
      "content",
      "crossorigin",
      "d",
      "data-discover",
      "fetchpriority",
      "fill",
      "focusable",
      "for",
      "height",
      "href",
      "id",
      "lang",
      "name",
      "placeholder",
      "property",
      "rel",
      "required",
      "sizes",
      "src",
      "target",
      "type",
      "value",
      "viewbox",
      "width",
      "xmlns"
    ],
    "elements_by_name": {
      "a": 12,
      "body": 1,
      "button": 6,
      "div": 14,
      "footer": 1,
      "form": 1,
      "h2": 1,
      "head": 1,
      "html": 1,
      "img": 1,
      "input": 1,
      "label": 1,
      "link": 42,
      "main": 1,
      "meta": 22,
      "nav": 1,
      "p": 4,
      "path": 4,
      "script": 11,
      "section": 1,
      "span": 2,
      "style": 1,
      "svg": 1,
      "title": 1
    },
    "text_nodes": 43,
    "total_nodes": 187,
    "truncated": false
  },
  "dropped_events": 0,
  "frame_origins": [
    "https://polsia.com"
  ],
  "network": {
    "request_count": 0,
    "requests": []
  },
  "origin": "https://polsia.com/login",
  "resources": [
    {
      "mime_type": "font/otf",
      "type": "Font",
      "url": "https://polsia.com/fonts/PPEditorialOld-Regular.otf"
    },
    {
      "mime_type": "image/webp",
      "type": "Image",
      "url": "https://polsia.com/landing/logonoir.webp"
    },
    {
      "mime_type": "font/otf",
      "type": "Font",
      "url": "https://polsia.com/fonts/PPEditorialNew-Regular.otf"
    },
    {
      "mime_type": "image/webp",
      "type": "Image",
      "url": "https://polsia.com/landing/home-office-polsia.webp"
    },
    {
      "mime_type": "font/otf",
      "type": "Font",
      "url": "https://polsia.com/fonts/Suisse%20Int'l%20Mono%20Regular.otf"
    }
  ],
  "scripts": [
    {
      "length": 580,
      "source_map_url": null,
      "url": "https://polsia.com/dashboard/untitled-l1v2k8"
    },
    {
      "length": 10805,
      "source_map_url": null,
      "url": "https://polsia.com/assets/jsx-runtime-BiWTeMCi.js"
    },
    {
      "length": 5552,
      "source_map_url": null,
      "url": "https://polsia.com/assets/bridge-DKYGBLnG.js"
    },
    {
      "length": 5522,
      "source_map_url": null,
      "url": "https://polsia.com/assets/consent-E6eETQdt.js"
    },
    {
      "length": 18352,
      "source_map_url": null,
      "url": "https://polsia.com/assets/YAxis-Cuy1puSD.js"
    },
    {
      "length": 71143,
      "source_map_url": null,
      "url": "https://polsia.com/assets/schemas-B1TqlNOh.js"
    },
    {
      "length": 1642,
      "source_map_url": null,
      "url": "https://polsia.com/assets/with-selector-B26eIXA3.js"
    },
    {
      "length": 560551,
      "source_map_url": null,
      "url": "https://polsia.com/assets/_client-BpPLv73l.js"
    },
    {
      "length": 2658,
      "source_map_url": null,
      "url": "https://polsia.com/assets/dist-BmzdJfoK.js"
    },
    {
      "length": 4274,
      "source_map_url": null,
      "url": "https://polsia.com/assets/react-dom-DzB5OiuP.js"
    },
    {
      "length": 1618,
      "source_map_url": null,
      "url": "https://polsia.com/assets/button-64n_nh6v.js"
    },
    {
      "length": 1114,
      "source_map_url": null,
      "url": "https://polsia.com/assets/input-BdBcwSgW.js"
    },
    {
      "length": 7412,
      "source_map_url": null,
      "url": "https://polsia.com/assets/usage-DfwX8jwW.js"
    },
    {
      "length": 4607,
      "source_map_url": null,
      "url": "https://polsia.com/assets/esm-Bsog0XE0.js"
    },
    {
      "length": 4453,
      "source_map_url": null,
      "url": "https://polsia.com/assets/terminal-log-C_uo8AeO.js"
    },
    {
      "length": 3511,
      "source_map_url": null,
      "url": "https://polsia.com/assets/ascii-art-DNxrQz9S.js"
    },
    {
      "length": 1065,
      "source_map_url": null,
      "url": "https://polsia.com/assets/BarChart-DLnR-XYD.js"
    },
    {
      "length": 4544,
      "source_map_url": null,
      "url": "https://polsia.com/assets/announcements-BasTJ2mY.js"
    },
    {
      "length": 10257,
      "source_map_url": null,
      "url": "https://polsia.com/assets/Line-BnLBzRJ4.js"
    },
    {
      "length": 12980,
      "source_map_url": null,
      "url": "https://polsia.com/assets/tabs-CPmB_TaF.js"
    },
    {
      "length": 1044,
      "source_map_url": null,
      "url": "https://polsia.com/assets/entryId-CmiUKMP3.js"
    },
    {
      "length": 7968,
      "source_map_url": null,
      "url": "https://polsia.com/assets/useSSE-CCb1PewM.js"
    },
    {
      "length": 38657,
      "source_map_url": null,
      "url": "https://polsia.com/assets/chunk-OE4NN4TA-w-fOrcZJ.js"
    },
    {
      "length": 161562,
      "source_map_url": null,
      "url": "https://polsia.com/assets/ui-Cdq4s0DH.js"
    },
    {
      "length": 337301,
      "source_map_url": null,
      "url": "https://polsia.com/assets/CartesianChart-DogZvdm9.js"
    },
    {
      "length": 8497,
      "source_map_url": null,
      "url": "https://polsia.com/assets/icons-IuTJrhTL.js"
    },
    {
      "length": 5806,
      "source_map_url": null,
      "url": "https://polsia.com/assets/getRadiusAndStrokeWidthFromDot-DywHpkJL.js"
    },
    {
      "length": 22655,
      "source_map_url": null,
      "url": "https://polsia.com/assets/view-BxOYfQ-m.js"
    },
    {
      "length": 172710,
      "source_map_url": null,
      "url": "https://polsia.com/assets/module-DlofRnPA.js"
    },
    {
      "length": 3167847,
      "source_map_url": null,
      "url": "https://polsia.com/assets/index-BlGUDzBI.js"
    },
    {
      "length": 2786,
      "source_map_url": null,
      "url": "https://e.polsia.com/array/phc_BvXSiVTo7z4s0xI9qIYnq51fejnZRBqjBdsgyDGOql8/config.js"
    },
    {
      "length": 11042,
      "source_map_url": "web-vitals.js.map",
      "url": "https://e.polsia.com/static/web-vitals.js?v=1.365.5"
    }
  ],
  "scripts_truncated": false,
  "secret_redactions": 0,
  "storage_keys": null,
  "watch_ms": 10000,
  "websockets": {
    "connections": [],
    "frames": []
  }
}
```
