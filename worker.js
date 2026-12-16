// Chạy Python (Pyodide) ngoài luồng giao diện. Tài liệu chỉ nằm trong bộ nhớ trình duyệt.
const PY='https://cdn.jsdelivr.net/pyodide/v0.29.3/full/',TC='https://cdn.jsdelivr.net/npm/tesseract.js-core@6.1.2/',
 MU='https://files.pythonhosted.org/packages/58/8c/d897dcd32a25b58186c968b15ce4324ca029e9d96460de12325314e390be/pymupdf-1.28.2-cp313-abi3-pyemscripten_2025_0_wasm32.whl',
 EX='https://cdn.jsdelivr.net/npm/@expo-google-fonts/',ti=(a,b)=>`${EX}tinos@0.4.2/${a}/Tinos_${a}.ttf`,ar=a=>`${EX}arimo@0.4.3/${a}/Arimo_${a}.ttf`,
 R4='400Regular',R7='700Bold',I4='400Regular_Italic',I7='700Bold_Italic',
 URLS={vocab:'data/vi_vocab.txt','font:times.ttf':ti(R4),'font:timesbd.ttf':ti(R7),'font:timesi.ttf':ti(I4),'font:timesbi.ttf':ti(I7),'font:arial.ttf':ar(R4),'font:arialbd.ttf':ar(R7),'font:ariali.ttf':ar(I4),'font:arialbi.ttf':ar(I7)};
let py,app,T=null,api=null,ow=null,ctl,fl,it32,cur=0;
const say=(p,m)=>postMessage({ev:'prog',id:cur,p,m});
self.progress=(p,m)=>say(p,m);
self.fetchInto=(k,path)=>{const x=new XMLHttpRequest;x.open('GET',URLS[k],false);x.responseType='arraybuffer';x.send();if(x.status!=200)throw Error('Không tải được '+k);py.FS.writeFile(path,new Uint8Array(x.response))};

let boot;const start=()=>boot||=(async()=>{const st=(p,m)=>postMessage({ev:'boot',p,m});
 st(.05,'Đang tải bộ máy xử lý PDF');importScripts(PY+'pyodide.js');py=await loadPyodide({indexURL:PY});
 st(.35,'Đang tải thư viện');await py.loadPackage(['numpy','pillow','lxml','opencv-python','typing-extensions'],{messageCallback(){}});
 st(.65,'Đang tải phần đọc PDF');await py.loadPackage([MU,...['et_xmlfile-2.0.0-py3-none-any','openpyxl-3.1.5-py2.py3-none-any','python_docx-1.2.0-py3-none-any','xlsxwriter-3.3.6-py3-none-any','python_pptx-1.0.2-py3-none-any'].map(n=>new URL('data/'+n+'.whl',location).href)],{messageCallback(){}});
 st(.85,'Đang khởi động');py.FS.mkdirTree('/app');
 await Promise.all(['webapp','tools','docread','docwrite','layout','viocr','vnfont'].map(async n=>{const r=await fetch('py/'+n+'.py');if(!r.ok)throw Error(n);py.FS.writeFile('/app/'+n+'.py',await r.text())}));
 py.runPython("import sys; sys.path.insert(0,'/app')");app=py.pyimport('webapp');st(1,'')})().catch(e=>{boot=null;throw e});

// ---- bộ đọc chữ: Tesseract chạy ngay tại đây, VietOCR chạy ở ocr.js
let rdy;const ocrReady=()=>rdy||=(async()=>{
 if(typeof SharedArrayBuffer=='undefined')throw Error('SAB');
 say(.02,'Đang tải bộ đọc chữ tiếng Việt, chỉ lần đầu');
 const a=(async()=>{importScripts(TC+'tesseract-core-simd-lstm.js');T=await TesseractCore({locateFile:f=>TC+f,print(){},printErr(){}});
  const d=await fetch('data/vie.traineddata');if(!d.ok)throw Error('vie');T.FS.writeFile('vie.traineddata',new Uint8Array(await d.arrayBuffer()));api=new T.TessBaseAPI;if(api.Init(null,'vie',1))throw Error('tess')})();
 const b=new Promise((ok,no)=>{ocrFail=no;const s=new SharedArrayBuffer(64+16*3*32*512*4);ctl=new Int32Array(s,0,16);fl=new Float32Array(s,64);it32=new Int32Array(s,64);const ch=new MessageChannel;ow=ch.port1;ow.onmessage=e=>e.data.err?no(Error(e.data.err)):ok();postMessage({ev:'ocr',port:ch.port2},[ch.port2]);ow.postMessage({s})});
 await Promise.all([a,b])})().catch(e=>{rdy=null;throw e});
self.vietocr=(d,n,w)=>{fl.set(d);Atomics.store(ctl,0,0);ow.postMessage({n,w});Atomics.wait(ctl,0,0);if(ctl[0]!=1)throw Error('VietOCR');const k=ctl[1]*n;return[it32.slice(0,k),fl.slice(k,2*k)]};
let P=null,img=0,cap=0;const g32=i=>T.HEAP32[(P>>2)+i];
function walk(lv,f){const it=api.GetIterator();if(!T.getPointer(it))return;it.Begin();do{const t=it.GetUTF8Text(lv);if(t&&it.BoundingBox(lv,P,P+4,P+8,P+12))f(it,t,[g32(0),g32(1),g32(2),g32(3)])}while(it.Next(lv))}
self.tessWords=(d,w,h,psm,wl)=>{P||=T._malloc(16);if(cap<d.length){img&&T._free(img);img=T._malloc(cap=d.length)}T.HEAPU8.set(d,img);const o=[];
 api.SetPageSegMode(psm);api.SetVariable('tessedit_char_whitelist',wl);api.SetImage(img,w,h,1,w);api.SetSourceResolution(300);api.Recognize(null);
 walk(3,(it,t,b)=>{const by=it.Baseline(3,P,P+4,P+8,P+12)?(g32(1)+g32(3))/2:b[3];o.push([t,it.Confidence(3),...b,by])});return JSON.stringify(o)};
self.tessSymbols=()=>{const o=[];walk(4,(it,t,b)=>o.push([t,...b]));return JSON.stringify(o)};

const bytes=x=>{const u=x instanceof Uint8Array?x:x.toJs();return u};
const CMD={
 async boot(){},
 async up({name,buf}){return JSON.parse(app.up(name,new Uint8Array(buf)))},
 async drop({id}){app.drop(id)},
 async page({id,p,w}){return bytes(app.page(id,p,w))},
 async pages({id}){return JSON.parse(app.pages(id))},
 async run({tool,files,o}){const oj=JSON.stringify(o),slow=app.needs_ocr(tool,files,oj);if(slow){try{await ocrReady()}catch(e){console.error(e);return{err:e.message=='SAB'?'Trình duyệt này chưa chạy được phần đọc chữ từ ảnh. Bạn mở bằng Chrome hoặc Edge bản mới nhé.':'Chưa tải được bộ đọc chữ. Bạn kiểm tra mạng rồi thử lại.'}}say(.05,'Đang đọc chữ từ hình, mỗi trang có thể mất tới 1 phút')}
  const r=JSON.parse(app.run(tool,files,oj,slow));for(const f of r.files||[]){f.data=py.FS.readFile(f.path);py.FS.unlink(f.path)}return r}};
let ocrFail=()=>{};let q=Promise.resolve();onmessage=e=>{if(e.data.c=='noocr')return ocrFail(Error('ocr'));const{id,c,a}=e.data;q=q.then(async()=>{try{await start();cur=id;const r=await CMD[c](a||{});const tr=r instanceof Uint8Array?[r.buffer]:(r&&r.files||[]).map(f=>f.data.buffer);postMessage({id,r},tr)}catch(x){console.error(x);postMessage({id,err:String(x.message||x).slice(-400),boot:!app})}})};
