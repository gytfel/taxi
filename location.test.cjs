const {test}=require('node:test');
const assert=require('node:assert/strict');
const {normalizeFix,acceptFix,mapRegion}=require('./location.js');
const raw=(latitude,longitude,accuracy,timestamp=1234)=>({coords:{latitude,longitude,accuracy},timestamp});
test('accept valid positions, including zero and negative coordinates',()=>{
  assert.deepEqual(normalizeFix(raw(0,-120,12)),{latitude:0,longitude:-120,accuracy:12,timestamp:1234});
});
test('reject invalid coordinates and timestamps',()=>{
  for(const f of [null,raw(91,0,10),raw(0,181,10),raw(NaN,0,10),raw(0,0,10,NaN),raw(0,0,10,0)])assert.equal(normalizeFix(f),null);
});
test('unknown or invalid accuracy does not become zero',()=>{
  assert.equal(normalizeFix(raw(50,8,null)).accuracy,null);
  assert.equal(normalizeFix(raw(50,8,-1)).accuracy,null);
});
test('older fixes cannot replace newer fixes',()=>{
  const a=normalizeFix(raw(50,8,10,2000)),b=normalizeFix(raw(49,7,10,1000));
  assert.equal(acceptFix(a,b),a);
  assert.equal(acceptFix(null,b),b);
  assert.equal(acceptFix(a,null),a);
});
test('camera zoom accounts for approximate location',()=>{
  assert.ok(mapRegion(normalizeFix(raw(50,8,10000))).latitudeDelta>mapRegion(normalizeFix(raw(50,8,5))).latitudeDelta);
  assert.equal(mapRegion(normalizeFix(raw(50,8,10000000))).latitudeDelta,1);
});
