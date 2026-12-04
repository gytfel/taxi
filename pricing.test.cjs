const {test}=require('node:test');const assert=require('node:assert/strict');const {quote,FX,PLACES,TARIFFS}=require('./pricing.js');
test('all valid combinations balance and convert',()=>{for(let a=0;a<PLACES.length;a++)for(let b=0;b<PLACES.length;b++)if(a!==b)for(let t=0;t<TARIFFS.length;t++)for(const c of Object.keys(FX)){const q=quote(a,b,t,c);assert.equal(q.driver+q.fee,q.rub);assert.ok(q.km>0);assert.ok(Math.abs(Number(q.crypto)*FX[c]-q.rub)<=.014);}});
test('reject invalid routes and currencies',()=>{for(const args of [[0,0,0,'USDT'],[0,99,0,'USDT'],[0,1,7,'USDT'],[0,1,0,'BTC']])assert.throws(()=>quote(...args));});
test('higher fare classes cost more',()=>{assert.ok(quote(0,2,2,'USDT').rub>quote(0,2,1,'USDT').rub);assert.ok(quote(0,2,1,'USDT').rub>quote(0,2,0,'USDT').rub);});
