// VietOCR: nhận cụm ảnh qua bộ nhớ chung, trả về mã chữ và độ chắc.
import * as ort from 'https://cdn.jsdelivr.net/npm/onnxruntime-web@1.31.1/dist/ort.wasm.min.mjs';
ort.env.wasm.wasmPaths='https://cdn.jsdelivr.net/npm/onnxruntime-web@1.31.1/dist/';ort.env.wasm.numThreads=self.crossOriginIsolated?Math.min(4,navigator.hardwareConcurrency||2):1;ort.env.logLevel='error';
let enc,dec,ctl,fl,it;
let port;onmessage=e=>{port=e.data;port.onmessage=go};
const go=async e=>{const m=e.data;
 if(m.s){try{ctl=new Int32Array(m.s,0,16);fl=new Float32Array(m.s,64);it=new Int32Array(m.s,64);const o={executionProviders:['wasm'],graphOptimizationLevel:'all'};
   const get=async n=>{const r=await fetch('data/'+n);if(!r.ok)throw Error(n);return new Uint8Array(await r.arrayBuffer())};const[a,b]=await Promise.all([get('vi_enc.onnx'),get('vi_dec.onnx')]);
   enc=await ort.InferenceSession.create(a,o);dec=await ort.InferenceSession.create(b,o);port.postMessage({ok:1})}catch(x){port.postMessage({err:String(x)})}return}
 const{n,w}=m;try{
  const r=await enc.run({img:new ort.Tensor('float32',fl.slice(0,n*3*32*w),[n,3,32,w])});let hid=r[enc.outputNames[0]];const en=r[enc.outputNames[1]];
  let tok=new BigInt64Array(n).fill(1n);const done=new Uint8Array(n),A=[],B=[];
  for(let s=0;s<110;s++){const z=await dec.run({tok:new ort.Tensor('int64',tok,[n]),hid0:hid,enc:en});const p=z[dec.outputNames[0]].data,V=p.length/n;hid=z[dec.outputNames[1]];tok=new BigInt64Array(n);
   for(let k=0;k<n;k++){let b=0,v=-1;for(let i=0;i<V;i++){const x=p[k*V+i];if(x>v){v=x;b=i}}tok[k]=BigInt(b);A.push(b);B.push(v);if(b==2)done[k]=1}
   if(done.every(x=>x))break}
  it.set(A,0);fl.set(B,A.length);ctl[1]=A.length/n;Atomics.store(ctl,0,1)}catch(x){console.error(x);Atomics.store(ctl,0,2)}
 Atomics.notify(ctl,0)};
