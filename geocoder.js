const {validPoint}=require('./pricing.js');
const BASE='https://photon.komoot.io';
function coordinatePoint(lat,lon){return {name:'Точка '+lat.toFixed(5)+', '+lon.toFixed(5),latitude:lat,longitude:lon};}
function parseFeatures(data){
  const features=Array.isArray(data?.features)?data.features:[];
  const result=[];
  for(const f of features){
    if(f?.geometry?.type!=='Point'||!Array.isArray(f.geometry.coordinates))continue;
    const [longitude,latitude]=f.geometry.coordinates||[];
    const p=f.properties||{};
    const street=[p.street,p.housenumber].filter(Boolean).join(' ');
    const name=[p.name,street,p.district,p.city||p.town||p.village,p.state,p.country].filter(x=>typeof x==='string'&&x.trim()).filter((x,i,a)=>a.indexOf(x)===i).join(', ').slice(0,400);
    const point={name,latitude,longitude};
    if(validPoint(point)&&!result.some(x=>x.latitude===latitude&&x.longitude===longitude&&x.name===name))result.push(point);
  }
  return result.slice(0,6);
}
let lastStart=0;
async function lookup(path,params,signal){
  if(Date.now()-lastStart<1000)throw Error('Повторите поиск через секунду');
  lastStart=Date.now();
  const controller=new AbortController();
  const abort=()=>controller.abort();
  if(signal?.aborted)throw Error('Поиск отменён');
  signal?.addEventListener('abort',abort);
  const timer=setTimeout(abort,8000);
  try{
    const query=Object.entries(params).map(([k,v])=>encodeURIComponent(k)+'='+encodeURIComponent(v)).join('&');
    const r=await fetch(BASE+path+'?'+query,{signal:controller.signal});
    if(!r.ok)throw Error('Сервис адресов временно недоступен ('+r.status+')');
    return parseFeatures(await r.json());
  }finally{clearTimeout(timer);signal?.removeEventListener('abort',abort);}
}
async function searchAddress(q,signal){return lookup('/api',{q:q.trim(),limit:6},signal);}
async function reverseAddress(point,signal){
  const results=await lookup('/reverse',{lat:point.latitude,lon:point.longitude,limit:1},signal);
  // Keep the exact chosen pickup coordinates, not the geocoder's nearby feature.
  return results.length?{...point,name:results[0].name}:point;
}
module.exports={parseFeatures,coordinatePoint,searchAddress,reverseAddress};
